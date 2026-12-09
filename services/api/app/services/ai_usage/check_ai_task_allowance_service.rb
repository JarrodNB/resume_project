# Decides whether a user may start (or continue) AI work: the plan must allow AI, today's known
# spend must be under their hidden daily cap, then hourly starts and in-flight work are checked.
# Spend is one combined daily total across general AI and spoken interviews. A site-wide daily limit
# applies to trial users only. Demo accounts instead have one cap over their whole life and an
# all-demo daily budget (AiUsage::DemoDailySpend). Demo accounts get one plain message for every spend
# or plan refusal (DEMO_LIMIT_MESSAGE), never trial or subscription wording; the codes stay the same. Hourly and in-flight limits stay separate for general AI and interviews.
# No message ever contains a cap or spend amount; users must not be able to tune against them.
# Optional references have their own bounded in-flight pool so they never block answering.
# Development-only unmetered interview testing skips spend/start gates; concurrency still bounds work.
# A refusal for an ended plan carries `code: :plan_ended`, which mutations expose as `errorCode: PLAN_ENDED`; clients never match the message text.
# Index:
#   - refusal_code: the failure code to store when a refusal ends an operation
#   - call: succeeds when the user may start a task; fails with a user-facing reason otherwise
module AiUsage
  class CheckAiTaskAllowanceService < ApplicationService
    # Queued tasks older than this are treated as stuck, so they don't block the user forever.
    IN_FLIGHT_WINDOW = 15.minutes
    PLAN_ENDED_MESSAGE = "Your free trial has ended. Subscribe to keep using AI features."
    DAILY_LIMIT_MESSAGE = "You've reached today's usage limit. Try again tomorrow."
    SITE_LIMIT_MESSAGE = "AI features have reached today's limit for all of Careerdrafter. They'll be back after midnight UTC."
    DEMO_LIMIT_MESSAGE = "This demo has reached its AI limit for now."

    # Failure code to store on an operation whose allowance check was refused: a distinct code for an
    # ended plan (the web app shows a subscribe prompt), the general limit code for everything else.
    def self.refusal_code(result)
      result.code == :plan_ended ? "plan_ended" : "ai_usage_limit_reached"
    end

    # An already-owned logical HTTP task rechecks spend/concurrency without counting
    # itself as another hourly task or blocking its own retry as in-flight work.
    def initialize(user:, existing_task: nil, interview: false, reference_work: false)
      @user, @existing_task, @interview = user, existing_task, interview
      @reference_work = interview && reference_work
      @tasks = interview ? user.ai_tasks.spoken_interview : user.ai_tasks.general_ai
    end

    # Checks each limit in turn and fails with the first one that's reached.
    def call
      unless @interview && Interviews::LocalTesting.unmetered?
        plan = Billing::ResolvePlanService.call(user: @user).value
        return failure([ limit_message(PLAN_ENDED_MESSAGE) ], code: :plan_ended) unless plan.ai_access?
        return failure([ limit_message(DAILY_LIMIT_MESSAGE) ]) if DailySpend.known_microdollars(@user) >= plan.daily_spend_cap_microdollars
        return failure([ limit_message(SITE_LIMIT_MESSAGE) ]) if shared_budget_reached?(plan)
        return failure([ "You've started too many #{@interview ? 'interview sessions' : 'AI tasks'} in the last hour. Please try again later." ]) if !@existing_task && hourly_limit_reached?
      end
      return failure([ "You already have #{@interview ? (@reference_work ? 'career references' : 'interview operations') : 'AI tasks'} running. Wait for them to finish, then try again." ]) if in_flight_limit_reached?

      success
    end

    private

    # A demo account sees one plain message instead of trial, subscription or daily wording.
    def limit_message(message)
      @user.demo? ? DEMO_LIMIT_MESSAGE : message
    end

    # Demo accounts share the all-demo budget; other trial users share the site-wide trial budget.
    def shared_budget_reached?(plan)
      return DemoDailySpend.limit_reached? if @user.demo?

      plan.trial? && SiteDailySpend.limit_reached?
    end

    # Prepared interview children share their root's hourly admission only; all other
    # tasks keep their existing count, including failures and finished work.
    def hourly_limit_reached?
      limit = @interview ? DEFAULT_INTERVIEW_SESSIONS_PER_HOUR : DEFAULT_AI_TASKS_PER_HOUR
      @tasks.hourly_admissions.where(created_at: 1.hour.ago..).count >= limit
    end

    # Returns true when the user has as many recently queued tasks as allowed. Tasks waiting on
    # the user's answer (needs_user_input) aren't running, so they don't count.
    def in_flight_limit_reached?
      limit = @interview ? DEFAULT_MAX_IN_FLIGHT_INTERVIEW_OPERATIONS : DEFAULT_MAX_IN_FLIGHT_AI_TASKS
      # Spend and hourly admission still use all spoken-interview tasks. Only resource
      # admission splits optional retrieval from operations required to continue an interview.
      pool = if @interview
        @reference_work ? @tasks.where(task_type: "interview_references") : @tasks.where.not(task_type: "interview_references")
      else
        @tasks
      end
      if @reference_work
        # Reference deadlines are shorter than the generic stuck-task window. Count
        # only each owned prompt's latest live attempt; an earlier prompt's dead
        # worker must not consume capacity while awaiting redelivery or manual retry.
        live_attempts = InterviewCareerReferences.where(interview_session_id: @user.interview_sessions.select(:id))
          .where("deadline > ?", Time.current).select(:ai_task_id)
        pool = pool.where(id: live_attempts)
      end
      # A live interview's bill stays queued for the whole connection but runs no work of its own.
      tasks = pool.queued.where(created_at: IN_FLIGHT_WINDOW.ago..).where.not(task_type: AiTask::LIVE_BILL_TASK_TYPES)
      tasks = tasks.where.not(id: @existing_task.id) if @existing_task
      tasks.count >= limit
    end
  end
end
