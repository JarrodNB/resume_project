# The guide agent's first call after LiveKit dispatches it: it proves the dispatch still matches an
# open connection (same room) of an unexpired demo account, and Rails marks the connection connected
# and opens its bill (Demo::GuideBill). Safe to repeat: the first claim time and bill are kept and
# only the heartbeat time moves. A repeat on a connected connection is a takeover (or a lost reply's
# retry): the bill's usage is marked incomplete, and the earlier agent's time since its last applied
# heartbeat, which it will never report, is charged as unreported seconds (Demo::GuideAllowance).
# The answer names the last applied heartbeat sequence, so a takeover agent continues after it.
# A first claim once the guide allowance or the all-demo daily budget is spent (possible for a
# rejoined room, which needs no allowance to rejoin) ends the room as `allowance` instead, and the
# agent is told to leave before it says a word. A first claim also marks, on the demo's visit record,
# when the visitor got the guide.
module Demo
  class ClaimGuideConnectionService < ApplicationService
    def initialize(connection:, room_name:)
      @connection, @room_name = connection, room_name
    end

    # @return [ServiceResult<Hash>] `{ seconds_left:, heartbeat_sequence: }`: counted seconds left on
    #   the connection and its last applied heartbeat sequence
    def call
      return GuideConnectionAccess.invalid_request("Room name must be text") unless @room_name.is_a?(String)

      GuideConnectionAccess.with_locked(@connection) do |user|
        next failure("Guide connection does not match this room") unless
          ActiveSupport::SecurityUtils.secure_compare(@room_name, @connection.room_name)

        now = Time.current
        takeover = @connection.status == "connected"
        next refuse_spent(now) if !takeover && GuideAllowance.spent?(user)

        @connection.update!(status: "connected", claimed_at: @connection.claimed_at || now, last_heartbeat_at: now,
          usage_gap: @connection.usage_gap || takeover,
          unreported_seconds: @connection.unreported_seconds + (takeover ? GuideAllowance.unreported_seconds(@connection, now) : 0))
        GuideBill.open(@connection)
        VisitLog.guide_arrived(user: user, at: now) unless takeover
        success({ seconds_left: GuideAllowance.seconds_left(@connection), heartbeat_sequence: @connection.heartbeat_sequence })
      end
    end

    private

    # Nothing was claimed, so there is no bill to close.
    def refuse_spent(now)
      @connection.update!(status: "ended", ended_at: now, end_reason: "allowance")
      VisitLog.guide_room_ended(connection: @connection)
      Interviews::LiveConnectionAccess.ended("The guide allowance is spent")
    end
  end
end
