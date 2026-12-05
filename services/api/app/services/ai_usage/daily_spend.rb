# One user's known AI spend today (UTC), used only to enforce their hidden daily spend cap.
# A demo account's cap covers its whole 24-hour life instead of a UTC day (so a demo running across
# midnight doesn't get a second allowance), so for a demo this counts everything since it was created.
# Adds general AI tasks, spoken interview tasks and background embedding receipts, because all of
# them are billed to the same cap. Unknown costs add nothing, so the total only counts known charges.
# Embedding receipts are counted here but never refused: no user is waiting on them.
# LiveKit conversation bills are left out (AiTask::LIVE_BILL_TASK_TYPES): the hidden live budget
# (Interviews::LiveAllowance) is live mode's only limit, and the demo guide's allowance
# (Demo::GuideAllowance) is the voice guide's, so neither uses up the cap for other AI work. Their costs
# stay on the tasks and the ledger for cost reports; live bills still count toward the site-wide trial
# budget (SiteDailySpend), and demo guide bills toward the all-demo daily budget (DemoDailySpend).
module AiUsage
  module DailySpend
    def self.known_microdollars(user)
      day_start = user.demo? ? user.created_at : Time.now.utc.beginning_of_day
      user.ai_tasks.where(created_at: day_start..).where.not(task_type: AiTask::LIVE_BILL_TASK_TYPES).sum(:cost_microdollars) +
        user.ai_embedding_requests.where(created_at: day_start..).sum(:cost_microdollars)
    end
  end
end
