# Keeps one live connection's provider bill in the shared AI usage ledger.
#
# When the agent claims a connection it gets one `interview_live_conversation` AI task (sharing
# the interview's hourly admission through PreparationAdmission, like other interview child tasks), one provider observation
# with its conservative verification reservation, and an unfinished usage report for that
# observation. Each heartbeat adds its usage deltas to the report's running totals, one entry per
# model (the realtime model and its input transcription; older workers may also report the retired
# turn decider, see DECIDER_MODEL), so task totals and cost reports see live costs while the interview runs. The hidden daily spend cap never stops a running live session and
# leaves these costs out of its total (AiUsage::DailySpend); the live budget (LiveAllowance), counted from these same costs, is its limit. Finishing closes the report: known only when the agent's final heartbeat
# was the last one applied, no agent took the connection over (`usage_gap`) and every entry has a
# price; otherwise it stays unknown on the ledger.
# Callers hold the user, interview and connection locks.
module Interviews
  module LiveConversationBill
    STAGE = "live_conversation".freeze
    PROVIDER = "openai".freeze
    REALTIME_MODEL = "gpt-realtime-2.1-mini".freeze
    # The live agent's input transcription: the cheaper batch model, the same one the turn-based
    # captions use (TranscriptionCaptureService::MODEL), listed here so this bill names its own models.
    TRANSCRIPTION_MODEL = "gpt-transcribe".freeze
    # The live agent's earlier transcription model. Still accepted (and priced by the agent that
    # reports it) so a worker running the earlier code, or a connection it still holds open during
    # a deploy, is not refused mid-interview.
    PREVIOUS_TRANSCRIPTION_MODEL = "gpt-live-transcribe".freeze
    # The retired turn decider (a small text model that judged each candidate turn). The live agent
    # is now model-led and no longer reports it, but a worker still running the earlier code during
    # a deploy may, and Rails must not refuse that worker's heartbeat. Remove it once no worker
    # older than the model-led agent can be running.
    DECIDER_MODEL = "gpt-6-luna".freeze
    MODELS = [ REALTIME_MODEL, TRANSCRIPTION_MODEL, PREVIOUS_TRANSCRIPTION_MODEL, DECIDER_MODEL ].freeze
    COUNTS = %w[input_tokens cached_input_tokens output_tokens audio_milliseconds cost_microdollars].freeze
    MAX_COUNT = 1_000_000_000

    # Opens the bill once per connection; a repeat claim keeps the first one.
    # @return [ServiceResult] a failure when the session's preparation admission is invalid or the
    #   live model has no registered reservation
    def self.open(connection, interview)
      return ServiceResult.new(success: true, value: connection.ai_task, errors: []) if connection.ai_task

      admission = PreparationAdmission.call(interview)
      return admission unless admission.success?
      observation_id = SecureRandom.uuid
      unless VerificationBudget.reserve(observation_id: observation_id, stage: STAGE, provider: PROVIDER, model: REALTIME_MODEL)
        return ServiceResult.new(success: false, value: nil, errors: [ "Live pricing unavailable" ])
      end

      task = interview.user.ai_tasks.create!(counts_toward_trial_budget: AiUsage::SiteDailySpend.counts_user?(interview.user),
        task_type: "interview_live_conversation", subject: interview, hourly_admission_task: admission.value,
        input: { live_connection_id: connection.id })
      AiTasks::RecordAttemptUsageService.call(ai_task: task, message: { "attempt_id" => observation_id, "attempt_finished" => false })
      connection.update!(ai_task: task, observation_id: observation_id)
      ServiceResult.new(success: true, value: task, errors: [])
    end

    # True when `usage` is a list of at most one delta per known model with bounded counts only.
    # `models` lets another LiveKit bill (Demo::GuideBill) check against its own model list.
    def self.valid_usage?(usage, models: MODELS)
      usage.is_a?(Array) && usage.length <= models.length && usage.all? do |entry|
        entry.is_a?(Hash) && models.include?(entry["model"]) && (entry.keys - [ "model", *COUNTS ]).empty? &&
          entry.except("model").values.all? { |value| value.is_a?(Integer) && value.between?(0, MAX_COUNT) }
      end && usage.map { |entry| entry["model"] }.uniq.length == usage.length
    end

    # True when `usage` names a model this bill does not know (the agent and Rails disagree on
    # the live models), so the heartbeat can be refused with its own code.
    def self.unknown_model?(usage, models: MODELS)
      usage.is_a?(Array) && usage.any? { |entry| entry.is_a?(Hash) && entry.key?("model") && !models.include?(entry["model"]) }
    end

    # Adds one heartbeat's deltas to the running totals. A delta without a price leaves that
    # model's cost unknown for the rest of the connection.
    def self.add(connection, usage)
      return if usage.empty?

      add_usage(connection.ai_task, connection.observation_id, usage, stage: STAGE)
    end

    # Adds validated heartbeat deltas to the running totals of `task`'s usage report `attempt_id`,
    # one entry per model under `stage`. Shared with Demo::GuideBill.
    def self.add_usage(task, attempt_id, usage, stage:)
      task.lock!
      report = task.ai_usage_attempts.find_by!(attempt_id: attempt_id)
      totals = AiUsage::AttemptEntries.as_hashes(report).index_by { |entry| entry["model"] }
      usage.each do |delta|
        previous = totals[delta["model"]]
        priced = delta.key?("cost_microdollars") && (previous.nil? || previous.key?("cost_microdollars"))
        entry = { "stage" => stage, "provider" => PROVIDER, "model" => delta["model"] }
        (COUNTS - [ "cost_microdollars" ]).each do |count|
          entry[count] = previous.to_h[count].to_i + delta[count].to_i if delta.key?(count) || previous&.key?(count)
        end
        entry["cost_microdollars"] = previous.to_h["cost_microdollars"].to_i + delta["cost_microdollars"] if priced
        totals[delta["model"]] = entry
      end
      AiUsage::AttemptEntries.replace(report, totals.values, ai_task: task)
    end

    # Closes the bill and its task. `known` says the agent reported all usage.
    def self.close(connection, known:)
      return unless connection.ai_task

      task = connection.ai_task.lock!
      report = task.ai_usage_attempts.find_by!(attempt_id: connection.observation_id)
      entries = AiUsage::AttemptEntries.as_hashes(report)
      known &&= !connection.usage_gap && entries.all? { |entry| entry.key?("cost_microdollars") }
      report.update!(finalized: true, incomplete: !known)
      VerificationBudget.reconcile(observation_id: connection.observation_id, cost: entries.sum { |entry| entry["cost_microdollars"] }) if known
      AiTasks::UpdateTaskService.call(task: task, attributes: { status: "completed", completed_at: Time.current }) unless task.finished?
    end
  end
end
