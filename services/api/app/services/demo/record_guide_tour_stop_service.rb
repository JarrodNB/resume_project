# Records the tour stop the guide agent has reached, so Rails knows where each tour got to. The
# agent's code keeps the tour's place; Rails only checks the stop is one of the known stops and the
# connection is claimed and open. Safe to repeat; a visitor may skip ahead or go back. The demo's
# visit record keeps the latest and the furthest stop.
module Demo
  class RecordGuideTourStopService < ApplicationService
    def initialize(connection:, stop:)
      @connection, @stop = connection, stop
    end

    # @return [ServiceResult<Hash>] `{}`
    def call
      return GuideConnectionAccess.invalid_request("Unknown tour stop") unless DemoGuideConnection::TOUR_STOPS.include?(@stop)

      GuideConnectionAccess.with_locked(@connection, claimed: true) do
        @connection.update!(current_tour_stop: @stop)
        VisitLog.stop_reached(user: @connection.user, stop: @stop)
        success({})
      end
    end
  end
end
