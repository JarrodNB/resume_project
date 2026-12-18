# How much the demo voice guide may still spend and talk (docs/architecture/demo-guide.md, phase 2).
#
# Each demo account has one hidden guide allowance of US$0.60 over its whole life, counted from what
# its guide rooms actually cost (their `demo_guide_conversation` bills, which each heartbeat adds to).
# A bill with a model the price list can't price counts at least a conservative cost per counted
# second, the same rate as live interviews. Agent time no heartbeat reported (the visitor or recovery
# ended the room, the agent finished without naming its last heartbeat, or a second agent took it
# over) is charged on top at that same rate: the connection keeps those seconds as
# `unreported_seconds`, so ending a room early is never free. Guide spend, that floor included,
# also counts toward the all-demo daily budget (AiUsage::DemoDailySpend), and once that is spent no
# guide may start or carry on either. Guide spend is left out of the demo account's own US$0.50 cap
# for other AI work (AiUsage::DailySpend), so a full tour never blocks the tailoring and interviews
# it shows off. A demo account may open at most 5 guide rooms over its life (a rejoin of the open
# room is not a new one).
# Each connection also has 15 counted minutes and a 25-minute wall-clock cap after its claim.
# No amount ever reaches the visitor: they only see that the tour isn't available, or hear the goodbye.
module Demo
  module GuideAllowance
    CONNECTION_SECONDS = 15 * 60
    CONNECTION_WALL_CLOCK = 25.minutes
    LIFETIME_MICRODOLLARS = 600_000 # US$0.60 per demo account
    # A new room needs this much left (US$0.10), so the tour isn't cut off right after the welcome.
    MIN_START_MICRODOLLARS = 100_000
    LIFETIME_ROOMS = 5
    UNPRICED_MICRODOLLARS_PER_SECOND = Interviews::LiveAllowance::UNPRICED_MICRODOLLARS_PER_SECOND
    UNAVAILABLE = "The guided tour isn't available right now.".freeze

    # @return [Integer] guide microdollars the demo account may still spend, never below zero
    def self.remaining_microdollars(user)
      [ LIFETIME_MICRODOLLARS - spent_microdollars(user), 0 ].max
    end

    # True when a new guide room may not start: the account already opened its 5 rooms, too little of
    # the guide allowance is left, or the all-demo daily budget is spent.
    def self.start_refused?(user)
      user.demo_guide_connections.count >= LIFETIME_ROOMS || remaining_microdollars(user) < MIN_START_MICRODOLLARS ||
        AiUsage::DemoDailySpend.limit_reached?
    end

    # True when a running guide must wrap up for spend (this heartbeat's own cost already counts).
    def self.spent?(user)
      remaining_microdollars(user) <= 0 || AiUsage::DemoDailySpend.limit_reached?
    end

    # @return [Integer] counted seconds left on this connection's 15-minute clock
    def self.seconds_left(connection)
      [ CONNECTION_SECONDS - connection.billed_seconds, 0 ].max
    end

    # True once a claimed connection has been open for the wall-clock cap.
    def self.wall_clock_passed?(connection, now: Time.current)
      connection.claimed_at.present? && connection.claimed_at <= now - CONNECTION_WALL_CLOCK
    end

    # Wall-clock seconds of agent time since the last applied heartbeat (or the claim) that no
    # heartbeat reported, up to `until_time`. Never counts past the latest moment recovery lets any
    # room run (the wall-clock cap plus recovery's margin), so a stalled recovery job can't inflate it.
    # @return [Integer] 0 for a connection no agent claimed
    def self.unreported_seconds(connection, until_time)
      return 0 unless connection.claimed_at

      reported_until = connection.last_heartbeat_at || connection.claimed_at
      last_possible = connection.claimed_at + CONNECTION_WALL_CLOCK + RecoverGuideConnectionsService::WALL_CLOCK_MARGIN
      [ ([ until_time, last_possible ].min - reported_until).ceil, 0 ].max
    end

    # The conservative charge for `seconds` of unreported or unpriced guide time.
    def self.floor_microdollars(seconds)
      seconds * UNPRICED_MICRODOLLARS_PER_SECOND
    end

    # The guide bills' known cost; a bill with an unpriced entry counts at least the conservative
    # per-second cost of its counted time. Unreported seconds are charged on top.
    def self.spent_microdollars(user)
      rows = user.demo_guide_connections.left_joins(:ai_task)
        .pluck("demo_guide_connections.billed_seconds", "demo_guide_connections.unreported_seconds", "ai_tasks.id", "ai_tasks.cost_microdollars")
      unpriced = AiUsageEntry.where(ai_task_id: rows.filter_map { |row| row[2] }, cost_microdollars: nil).distinct.pluck(:ai_task_id).to_set
      rows.sum do |billed_seconds, unreported_seconds, task_id, cost|
        reported = unpriced.include?(task_id) ? [ cost.to_i, floor_microdollars(billed_seconds) ].max : cost.to_i
        reported + floor_microdollars(unreported_seconds)
      end
    end
    private_class_method :spent_microdollars
  end
end
