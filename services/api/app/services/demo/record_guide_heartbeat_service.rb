# The guide agent's heartbeat, about every 30 seconds: counted seconds since the last heartbeat and
# provider usage deltas, in the live interview heartbeat's shape. Each sequence number is applied
# once; repeating the latest one replays its answer without changes and an older one is refused.
# The answer tells the agent to carry on, or to wrap up now: with `allowance` when the demo
# account's guide allowance or the all-demo daily budget is spent (this heartbeat's own cost already
# counts), or with `time_limit` after 15 counted minutes or the 25-minute wall-clock cap
# (Demo::GuideAllowance). Usage for a model the guide does not bill is refused with the code
# `unknown_usage_model` (and logged), because the agent and Rails disagree on the models.
module Demo
  class RecordGuideHeartbeatService < ApplicationService
    def initialize(connection:, sequence:, billed_seconds_delta:, usage:)
      @connection, @sequence, @billed_seconds_delta = connection, sequence, billed_seconds_delta
      @usage = usage.nil? ? [] : usage
    end

    # @return [ServiceResult<Hash>] `{ action: "continue" }` or `{ action: "wrap_up", reason: "allowance" | "time_limit" }`
    def call
      @usage = @usage.map { |entry| entry.respond_to?(:to_h) ? entry.to_h.stringify_keys : entry } if @usage.is_a?(Array)
      if GuideBill.unknown_model?(@usage)
        Rails.logger.error("Demo guide heartbeat refused: unknown_usage_model (guide connection #{@connection.id})")
        return failure("Heartbeat usage names a model the demo guide does not bill", code: :unknown_usage_model)
      end
      return GuideConnectionAccess.invalid_request("Invalid heartbeat") unless valid?

      GuideConnectionAccess.with_locked(@connection, claimed: true) do |user|
        next failure("Heartbeat sequence is stale") if @sequence < @connection.heartbeat_sequence

        if @sequence > @connection.heartbeat_sequence
          @connection.update!(heartbeat_sequence: @sequence, last_heartbeat_at: Time.current,
            billed_seconds: @connection.billed_seconds + @billed_seconds_delta)
          GuideBill.add(@connection, @usage)
        end
        success(answer(user))
      end
    end

    private

    def valid?
      @sequence.is_a?(Integer) && @sequence.between?(1, 1_000_000) && @billed_seconds_delta.is_a?(Integer) &&
        @billed_seconds_delta.between?(0, GuideAllowance::CONNECTION_SECONDS) && GuideBill.valid_usage?(@usage)
    end

    def answer(user)
      return { action: "wrap_up", reason: "allowance" } if GuideAllowance.spent?(user)
      return { action: "wrap_up", reason: "time_limit" } if
        GuideAllowance.seconds_left(@connection) <= 0 || GuideAllowance.wall_clock_passed?(@connection)

      { action: "continue" }
    end
  end
end
