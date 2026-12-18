# Keeps each demo visit's record (DemoVisit) up to date as the demo goes on: started by
# Demo::StartDemoService, a guide room opened (Demo::JoinGuideService), the guide agent arriving in
# it (Demo::ClaimGuideConnectionService; only then did the visitor really get the guide), a tour stop
# reached (Demo::RecordGuideTourStopService) and a guide room ended (Demo::FinishGuideService, which
# recovery also uses, and a claim refused because the allowance is spent). Callers already hold the locks that make these safe to repeat: a rejoin opens no new
# room, and an ended connection is never ended again, so its seconds are added once. A demo account
# made before visits were recorded has none, and every update then does nothing.
module Demo
  module VisitLog
    module_function

    def started(user:, invite:, at:)
      DemoVisit.create!(demo_invite: invite, user: user, started_at: at)
    end

    # A new guide room, not a rejoin of the open one (whether or not the guide then arrives).
    def guide_room_opened(user:)
      visit = DemoVisit.find_by(user_id: user.id)
      return unless visit

      visit.update!(guide_rooms_count: visit.guide_rooms_count + 1)
    end

    # The guide agent claimed a room; the first time marks when the visitor got the guide.
    def guide_arrived(user:, at:)
      visit = DemoVisit.find_by(user_id: user.id)
      visit.update!(guide_started_at: at) if visit && visit.guide_started_at.nil?
    end

    def stop_reached(user:, stop:)
      visit = DemoVisit.find_by(user_id: user.id)
      return unless visit

      stops = DemoGuideConnection::TOUR_STOPS
      furthest = [ visit.furthest_stop, stop ].compact.max_by { |name| stops.index(name) }
      visit.update!(last_stop: stop, furthest_stop: furthest)
    end

    # The room's counted seconds and the time no heartbeat reported, once, when it ends.
    def guide_room_ended(connection:)
      visit = DemoVisit.find_by(user_id: connection.user_id)
      return unless visit

      seconds = connection.billed_seconds + connection.unreported_seconds
      visit.update!(guide_end_reason: connection.end_reason, guide_seconds: visit.guide_seconds + seconds)
    end
  end
end
