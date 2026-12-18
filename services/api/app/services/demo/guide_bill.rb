# Keeps one demo guide connection's provider bill in the shared AI usage ledger, like the live
# interview bill (Interviews::LiveConversationBill) without its interview parts.
#
# When the agent claims a connection it gets one `demo_guide_conversation` AI task on the demo user
# and an unfinished usage report. Each heartbeat adds its usage deltas to the report's running
# totals, one entry per model (the guide's answer, transcription and speech models, each priced by
# the agent), so task totals, cost reports and the all-demo daily
# budget see the guide's cost while it talks. Finishing closes the report: known only when the agent
# itself finished naming the last applied heartbeat as its final one, no agent took the connection
# over (`usage_gap`) and every entry has a price; otherwise it stays unknown on the ledger. The
# conservative charge for unreported time stays off the ledger, on the connection
# (`unreported_seconds`, Demo::GuideAllowance), because it is an estimate, not a provider cost.
# Closing completes the task without a task outcome: a bill is not work the visitor asked for, so
# it gets no "finished" notification. Callers hold the user and connection locks.
module Demo
  module GuideBill
    STAGE = "demo_guide".freeze
    TASK_TYPE = "demo_guide_conversation".freeze
    # The guide's models (services/ai/demo_guide/settings.py): a text model answers the visitor, the live
    # interviews' batch model transcribes them and a speech model reads every line aloud.
    ANSWER_MODEL = "gpt-6-luna".freeze
    SPEECH_MODEL = "gpt-4o-mini-tts".freeze
    # The guide's earlier realtime speech model. Still accepted so a worker running the earlier code, or
    # a tour it still holds open during a deploy, is not refused mid-tour. Remove it once no such worker
    # can be running.
    PREVIOUS_REALTIME_MODEL = Interviews::LiveConversationBill::REALTIME_MODEL
    MODELS = [ ANSWER_MODEL, Interviews::LiveConversationBill::TRANSCRIPTION_MODEL, SPEECH_MODEL, PREVIOUS_REALTIME_MODEL ].freeze

    # Opens the bill once per connection; a repeat claim keeps the first one.
    # @return [AiTask] the connection's bill
    def self.open(connection)
      return connection.ai_task if connection.ai_task

      observation_id = SecureRandom.uuid
      task = connection.user.ai_tasks.create!(task_type: TASK_TYPE, subject: connection,
        counts_toward_trial_budget: AiUsage::SiteDailySpend.counts_user?(connection.user),
        input: { demo_guide_connection_id: connection.id })
      AiTasks::RecordAttemptUsageService.call(ai_task: task, message: { "attempt_id" => observation_id, "attempt_finished" => false })
      connection.update!(ai_task: task, observation_id: observation_id)
      task
    end

    # True when `usage` is a list of at most one delta per guide model with bounded counts only.
    def self.valid_usage?(usage)
      Interviews::LiveConversationBill.valid_usage?(usage, models: MODELS)
    end

    # True when `usage` names a model the guide does not bill (the agent and Rails disagree).
    def self.unknown_model?(usage)
      Interviews::LiveConversationBill.unknown_model?(usage, models: MODELS)
    end

    # Adds one heartbeat's deltas to the running totals.
    def self.add(connection, usage)
      return if usage.empty?

      Interviews::LiveConversationBill.add_usage(connection.ai_task, connection.observation_id, usage, stage: STAGE)
    end

    # Closes the bill and completes its task. `known` says the agent reported all usage.
    def self.close(connection, known:)
      return unless connection.ai_task

      task = connection.ai_task.lock!
      report = task.ai_usage_attempts.find_by!(attempt_id: connection.observation_id)
      entries = AiUsage::AttemptEntries.as_hashes(report)
      known &&= !connection.usage_gap && entries.all? { |entry| entry.key?("cost_microdollars") }
      report.update!(finalized: true, incomplete: !known) unless report.finalized?
      task.update!(status: "completed", completed_at: Time.current) unless task.finished?
    end
  end
end
