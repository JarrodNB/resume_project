# Ends demo guide rooms whose agent went quiet, so they never stay open (or billable) forever. The
# guide agent sends a heartbeat about every 30 seconds, so a connected room with no heartbeat for 2
# minutes lost its agent: it ends as `disconnected`. A joined room the agent never claimed within 5
# minutes of the latest join ends as `failed` (a rejoin signs a fresh token, so the wait starts again
# at `authorized_at`). A connected room still open 5 minutes past its 25-minute wall-clock cap ends
# as `time_limit` even while it heartbeats: its agent ignored the heartbeat's wrap-up. Ending a
# claimed room charges its agent's time since the last heartbeat as unreported (Demo::FinishGuideService).
#
# Safe to run twice and to race a late agent call: Demo::FinishGuideService re-checks under row locks
# that the connection is still open and still quiet. Works in bounded batches, oldest first. A finish
# that raises is logged and reported, and the rest still run; that connection is tried again next run.
module Demo
  class RecoverGuideConnectionsService < ApplicationService
    HEARTBEAT_TIMEOUT = 2.minutes
    CLAIM_TIMEOUT = 5.minutes
    WALL_CLOCK_MARGIN = 5.minutes

    def initialize(limit: 50)
      @limit = limit
    end

    # @return [ServiceResult<Integer>] how many connections were ended
    def call
      now = Time.current
      quiet = DemoGuideConnection.open.where(
        "(status = 'connected' AND COALESCE(last_heartbeat_at, claimed_at) <= :quiet) OR " \
        "(status = 'authorized' AND authorized_at <= :unclaimed)", quiet: now - HEARTBEAT_TIMEOUT, unclaimed: now - CLAIM_TIMEOUT)
      ended = quiet.order(:created_at, :id).limit(@limit).to_a.count do |connection|
        claimed = connection.status == "connected"
        finish(connection, reason: claimed ? "disconnected" : "failed", stale_before: now - (claimed ? HEARTBEAT_TIMEOUT : CLAIM_TIMEOUT))
      end
      over = DemoGuideConnection.open.where(status: "connected")
        .where(claimed_at: ..(now - GuideAllowance::CONNECTION_WALL_CLOCK - WALL_CLOCK_MARGIN))
      ended += over.order(:claimed_at, :id).limit(@limit).to_a.count { |connection| finish(connection, reason: "time_limit") }
      success(ended)
    end

    private

    def finish(connection, **options)
      FinishGuideService.call(connection: connection, agent: false, **options).success?
    rescue StandardError => error
      Rails.logger.error("Demo guide connection recovery failed for #{connection.id}: #{error.class.name}")
      Rails.error.report(error, handled: true, context: { demo_guide_connection_id: connection.id })
      false
    end
  end
end
