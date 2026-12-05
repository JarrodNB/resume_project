# The public voice guide interface: a demo visitor joins the guide's LiveKit room and ends it.
# Real accounts are refused with DEMO_ONLY; a new room needs guide allowance left and fewer than 5
# earlier rooms (DEMO_GUIDE_LIMIT). Ending a room early charges the agent time no heartbeat reported.
require "rails_helper"

RSpec.describe "Demo guide GraphQL" do
  let(:user) { create(:user, :demo) }
  let(:join) { "mutation { joinDemoGuide(input: {}) { livekitUrl token connectionId errors errorCode } }" }
  let(:end_guide) { 'mutation($input: EndDemoGuideInput!) { endDemoGuide(input: $input) { ended errors errorCode } }' }

  around { |example| with_livekit_env { example.run } }

  describe "joinDemoGuide" do
    it "returns a ten-minute token for the guide room that dispatches only the guide agent with the connection ID" do
      result = freeze_time { execute_graphql(join, user: user) }
      expect(result["errors"]).to be_nil
      payload = result.dig("data", "joinDemoGuide")
      connection = user.demo_guide_connections.sole
      expect(payload).to include("livekitUrl" => "wss://live.example.test", "connectionId" => connection.id, "errors" => [], "errorCode" => nil)
      expect(connection).to have_attributes(status: "authorized", authorized_at: be_present)
      expect(connection.room_name).to match(/\Ademo-guide-#{connection.id}-[A-Za-z0-9_-]{16}\z/)

      claims = decode_livekit_token(payload["token"])
      expect(claims["sub"]).to eq("demo-visitor-#{user.id}")
      expect(claims["exp"] - claims["nbf"]).to be_within(5).of(10.minutes.to_i)
      expect(claims["video"]).to include("roomJoin" => true, "room" => connection.room_name)
      agents = claims.dig("roomConfig", "agents")
      expect(agents.length).to eq(1)
      expect(agents.first["agentName"]).to eq("careerdrafter-demo-guide")
      expect(JSON.parse(agents.first["metadata"])).to eq("demo_guide_connection_id" => connection.id)
    end

    it "reuses the open connection on a rejoin, even once the allowance is spent, with a fresh token" do
      first = execute_graphql(join, user: user).dig("data", "joinDemoGuide")
      connection = user.demo_guide_connections.sole
      connection.update!(status: "connected", claimed_at: Time.current)
      Demo::GuideBill.open(connection).update!(cost_microdollars: Demo::GuideAllowance::LIFETIME_MICRODOLLARS)
      travel(1.minute) do
        second = execute_graphql(join, user: user).dig("data", "joinDemoGuide")
        expect(second).to include("connectionId" => first["connectionId"], "errors" => [])
        expect(decode_livekit_token(second["token"]).dig("video", "room")).to eq(connection.room_name)
      end
      expect(user.demo_guide_connections.count).to eq(1)
      expect(connection.reload.authorized_at).to be > connection.created_at
    end

    it "refuses real accounts with DEMO_ONLY and signed-out requests" do
      result = execute_graphql(join, user: create(:user)).dig("data", "joinDemoGuide")
      expect(result).to include("token" => nil, "connectionId" => nil, "errorCode" => "DEMO_ONLY")
      expect(execute_graphql(join, user: nil).dig("errors", 0, "message")).to eq("Authentication required")
      expect(execute_graphql(end_guide, user: nil, variables: { input: { connectionId: SecureRandom.uuid } }).dig("errors", 0, "message"))
        .to eq("Authentication required")
      expect(DemoGuideConnection.count).to eq(0)
    end

    it "refuses a new room with DEMO_GUIDE_LIMIT when too little guide allowance is left" do
      spent = create(:demo_guide_connection, user: user, status: "ended", end_reason: "completed")
      spent.update!(ai_task: create(:ai_task, user: user, task_type: "demo_guide_conversation", status: "completed",
        cost_microdollars: Demo::GuideAllowance::LIFETIME_MICRODOLLARS - Demo::GuideAllowance::MIN_START_MICRODOLLARS + 1))
      result = execute_graphql(join, user: user).dig("data", "joinDemoGuide")
      expect(result).to include("token" => nil, "errors" => [ "The guided tour isn't available right now." ], "errorCode" => "DEMO_GUIDE_LIMIT")
      expect(user.demo_guide_connections.open).to be_empty
    end

    it "refuses a new room with DEMO_GUIDE_LIMIT when all demos together spent today's budget" do
      create(:ai_task, user: create(:user, :demo), status: "completed", cost_microdollars: DEMO_DAILY_AI_BUDGET_MICRODOLLARS)
      result = execute_graphql(join, user: user).dig("data", "joinDemoGuide")
      expect(result).to include("errors" => [ "The guided tour isn't available right now." ], "errorCode" => "DEMO_GUIDE_LIMIT")
    end

    it "refuses a sixth room with DEMO_GUIDE_LIMIT, though the open room may still be rejoined" do
      Demo::GuideAllowance::LIFETIME_ROOMS.times do
        connection_id = execute_graphql(join, user: user).dig("data", "joinDemoGuide", "connectionId")
        expect(connection_id).to be_present
        execute_graphql(end_guide, user: user, variables: { input: { connectionId: connection_id } }) unless
          user.demo_guide_connections.count == Demo::GuideAllowance::LIFETIME_ROOMS
      end
      rejoin = execute_graphql(join, user: user).dig("data", "joinDemoGuide")
      expect(rejoin).to include("errors" => [], "connectionId" => user.demo_guide_connections.open.sole.id)

      Demo::FinishGuideService.for_visitor(connection: user.demo_guide_connections.open.sole)
      result = execute_graphql(join, user: user).dig("data", "joinDemoGuide")
      expect(result).to include("token" => nil, "errors" => [ "The guided tour isn't available right now." ], "errorCode" => "DEMO_GUIDE_LIMIT")
      expect(user.demo_guide_connections.count).to eq(Demo::GuideAllowance::LIFETIME_ROOMS)
    end

    it "says the tour is unavailable, without a code, when LiveKit is not configured" do
      result = with_livekit_env("LIVEKIT_URL" => nil) { execute_graphql(join, user: user) }.dig("data", "joinDemoGuide")
      expect(result).to include("token" => nil, "errors" => [ "The guided tour isn't available right now." ], "errorCode" => nil)
    end
  end

  describe "endDemoGuide" do
    it "ends the visitor's own connection with an unknown bill and is safe to repeat" do
      connection_id = execute_graphql(join, user: user).dig("data", "joinDemoGuide", "connectionId")
      connection = user.demo_guide_connections.sole
      connection.update!(status: "connected", claimed_at: Time.current)
      Demo::GuideBill.open(connection)
      2.times do
        result = execute_graphql(end_guide, user: user, variables: { input: { connectionId: connection_id } })
        expect(result.dig("data", "endDemoGuide")).to eq("ended" => true, "errors" => [], "errorCode" => nil)
      end
      expect(connection.reload).to have_attributes(status: "ended", end_reason: "ended_by_visitor")
      expect(connection.ai_task.reload.status).to eq("completed")
      expect(connection.ai_task.ai_usage_attempts.sole.incomplete).to be(true)
    end

    it "charges claimed time the agent never reported, so join, claim and end cycles still spend the allowance" do
      freeze_time
      spent = Demo::GuideAllowance::LIFETIME_ROOMS.times.sum do
        connection_id = execute_graphql(join, user: user).dig("data", "joinDemoGuide", "connectionId")
        connection = DemoGuideConnection.find(connection_id)
        expect(Demo::ClaimGuideConnectionService.call(connection: connection, room_name: connection.room_name)).to be_success
        travel(20.seconds) { execute_graphql(end_guide, user: user, variables: { input: { connectionId: connection_id } }) }
        expect(connection.reload).to have_attributes(end_reason: "ended_by_visitor", unreported_seconds: 20)
        expect(connection.ai_task.ai_usage_attempts.sole).to have_attributes(finalized: true, incomplete: true)
        20 * Demo::GuideAllowance::UNPRICED_MICRODOLLARS_PER_SECOND
      end
      expect(Demo::GuideAllowance.remaining_microdollars(user)).to eq(Demo::GuideAllowance::LIFETIME_MICRODOLLARS - spent)
      expect(AiUsage::DemoDailySpend.known_microdollars).to eq(spent)
      # The ledger keeps only what the provider reported; the floor is an estimate kept on the connection.
      expect(user.ai_tasks.sum(:cost_microdollars)).to eq(0)
      expect(execute_graphql(join, user: user).dig("data", "joinDemoGuide", "errorCode")).to eq("DEMO_GUIDE_LIMIT")
    end

    it "never ends another visitor's connection, and refuses real accounts" do
      connection_id = execute_graphql(join, user: user).dig("data", "joinDemoGuide", "connectionId")
      other = execute_graphql(end_guide, user: create(:user, :demo), variables: { input: { connectionId: connection_id } })
      expect(other.dig("errors", 0, "message")).to eq("Record not found")
      real = execute_graphql(end_guide, user: create(:user), variables: { input: { connectionId: connection_id } })
      expect(real.dig("data", "endDemoGuide")).to include("ended" => nil, "errorCode" => "DEMO_ONLY")
      expect(DemoGuideConnection.find(connection_id).status).to eq("authorized")
    end
  end
end
