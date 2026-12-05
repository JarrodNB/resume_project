# Private callbacks for the demo voice guide agent (docs/architecture/demo-guide.md, phase 2). The
# agent authenticates with the same service secret as the live interview agent; the connection record
# establishes which demo account it may touch. Business rules live in the Demo guide services; this
# controller only maps HTTP. A refusal is 409 with `errors`; when the connection or the demo is over it
# also has `code: "connection_ended"`, which tells the agent to leave. A malformed request (missing or
# wrongly typed parameters) is 422 with `code: "invalid_request"`.
module Internal
  class DemoGuideConnectionsController < ActionController::API
    include ServiceCallbacks
    before_action :find_connection
    rescue_from ActiveRecord::RecordNotFound, with: -> { render json: { errors: [ "Record not found" ] }, status: :not_found }
    rescue_from ActionController::ParameterMissing, with: -> { render json: { errors: [ "Missing parameter" ], code: "invalid_request" }, status: :unprocessable_content }

    def claim
      respond Demo::ClaimGuideConnectionService.call(connection: @connection, room_name: params.require(:room_name))
    end

    def heartbeat
      respond Demo::RecordGuideHeartbeatService.call(connection: @connection, sequence: params.require(:sequence),
        billed_seconds_delta: params.require(:billed_seconds_delta), usage: params.to_unsafe_h["usage"])
    end

    def tour_stop
      respond Demo::RecordGuideTourStopService.call(connection: @connection, stop: params.require(:stop))
    end

    def finish
      respond Demo::FinishGuideService.call(connection: @connection, reason: params.require(:reason), final_sequence: params[:final_sequence])
    end

    private

    def service_busy_message
      "Demo guide service is busy; retry the same request"
    end

    def find_connection
      @connection = DemoGuideConnection.find(params[:id])
    end

    def respond(result)
      return render json: result.value, status: :ok if result.success?

      status = result.code == Demo::GuideConnectionAccess::INVALID_CODE ? :unprocessable_content : :conflict
      render json: { errors: result.errors, code: result.code&.to_s }.compact, status: status
    end
  end
end
