# Ends a demo guide connection and closes its bill. The guide agent calls it when it finishes
# (`completed` after the wrap-up stop, `visitor_left`, `idle`, `time_limit`, `allowance`, or `failed`);
# the visitor's End button calls it through `for_visitor` (`ended_by_visitor`), and
# Demo::RecoverGuideConnectionsService when the agent's heartbeat stopped (`disconnected`) or a
# joined room was never claimed (`failed`). Safe to repeat: an ended connection stays as it ended.
# The demo's visit record gets the end reason and the room's seconds once.
#
# The bill is known only when the agent itself finishes and names its final heartbeat
# (`final_sequence`) as the last one applied. Otherwise the agent's usage since its last applied
# heartbeat was never reported: an end by the visitor or recovery, a finish naming an older heartbeat
# or none at all. The bill then stays unknown, and that time (from the last applied heartbeat, or the
# claim, to the end) is charged at the conservative per-second rate as `unreported_seconds`
# (Demo::GuideAllowance), so ending a room early never makes it free.
#
# Recovery passes `stale_before`: the finish then goes ahead only while the connection's last sign
# of life (heartbeat, claim or join) is still that old, so a late heartbeat wins the race.
module Demo
  class FinishGuideService < ApplicationService
    REASONS = DemoGuideConnection::END_REASONS

    # The visitor ending their own guide room.
    def self.for_visitor(connection:)
      call(connection: connection, reason: "ended_by_visitor", agent: false)
    end

    def initialize(connection:, reason:, final_sequence: nil, stale_before: nil, agent: true)
      @connection, @reason, @final_sequence, @stale_before, @agent = connection, reason, final_sequence, stale_before, agent
    end

    # @return [ServiceResult<Hash>] `{}`, or a plain failure when recovery finds the connection no longer quiet
    def call
      return GuideConnectionAccess.invalid_request("Unsupported finish reason") unless REASONS.include?(@reason)
      return GuideConnectionAccess.invalid_request("Invalid final heartbeat") unless @final_sequence.nil? || @final_sequence.is_a?(Integer)

      @connection.user.with_lock do
        @connection.lock!
        next success({}) if @connection.status == "ended"
        next failure("Guide connection is not quiet") if @stale_before && !quiet?

        now = Time.current
        reported = @agent && !@final_sequence.nil? && @final_sequence == @connection.heartbeat_sequence
        unreported = reported ? 0 : GuideAllowance.unreported_seconds(@connection, now)
        @connection.update!(status: "ended", ended_at: now, end_reason: @reason, unreported_seconds: @connection.unreported_seconds + unreported)
        GuideBill.close(@connection, known: reported)
        VisitLog.guide_room_ended(connection: @connection)
        success({})
      end
    end

    private

    def quiet?
      (@connection.last_heartbeat_at || @connection.claimed_at || @connection.authorized_at) <= @stale_before
    end
  end
end
