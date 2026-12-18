# Lets a demo visitor open the voice guide's LiveKit room. It creates or reuses the demo account's
# one open DemoGuideConnection and signs a short join token that also asks LiveKit to dispatch the
# guide agent. A new room needs enough of the guide allowance left, the all-demo daily budget not
# spent and fewer than 5 earlier rooms on the account (Demo::GuideAllowance); a rejoin of the open
# room does not. Only demo accounts may join. A new room is also counted on the demo's visit record.
# No LiveKit call happens here.
module Demo
  class JoinGuideService < ApplicationService
    # The LiveKit agent name the guide worker registers under.
    AGENT_NAME = "careerdrafter-demo-guide".freeze
    TOKEN_TTL = 10.minutes
    CONFIGURATION = %w[LIVEKIT_URL LIVEKIT_API_KEY LIVEKIT_API_SECRET].freeze
    DEMO_ONLY = "The guided tour is only part of the demo.".freeze

    def initialize(user:)
      @user = user
    end

    # @return [ServiceResult<Hash>] `{ livekit_url:, token:, connection_id: }`; the token lets identity
    #   `demo-visitor-<user id>` join only this room and dispatches the guide agent with metadata
    #   holding only `demo_guide_connection_id`. Refusals carry `demo_only` or `demo_guide_limit`.
    def call
      return failure(DEMO_ONLY, code: :demo_only) unless @user.demo?

      missing = CONFIGURATION.select { |name| ENV[name].blank? }
      if missing.any?
        Rails.logger.error("Demo guide is not configured: set #{missing.join(', ')}")
        return failure(GuideAllowance::UNAVAILABLE)
      end
      @user.with_lock do
        next failure("This demo has ended.") if @user.demo_ended?

        connection = @user.demo_guide_connections.open.first
        # A rejoin reuses its open connection; only a new room needs allowance left.
        unless connection
          next failure(GuideAllowance::UNAVAILABLE, code: :demo_guide_limit) if GuideAllowance.start_refused?(@user)

          id = SecureRandom.uuid
          connection = @user.demo_guide_connections.build(id: id, room_name: "demo-guide-#{id}-#{SecureRandom.urlsafe_base64(12)}")
          VisitLog.guide_room_opened(user: @user)
        end
        # Every join signs a fresh token, so the wait for the agent's claim starts again (recovery).
        connection.update!(authorized_at: Time.current)
        success(join_details(connection))
      end
    end

    private

    def join_details(connection)
      token = LiveKit::AccessToken.new(api_key: ENV.fetch("LIVEKIT_API_KEY"), api_secret: ENV.fetch("LIVEKIT_API_SECRET"),
        identity: "demo-visitor-#{@user.id}", ttl: TOKEN_TTL.to_i)
      token.video_grant = LiveKit::VideoGrant.new(roomJoin: true, room: connection.room_name)
      metadata = { demo_guide_connection_id: connection.id }.to_json
      token.room_config = LiveKit::Proto::RoomConfiguration.new(agents: [ LiveKit::Proto::RoomAgentDispatch.new(agent_name: AGENT_NAME, metadata: metadata) ])
      { livekit_url: ENV.fetch("LIVEKIT_URL"), token: token.to_jwt, connection_id: connection.id }
    end
  end
end
