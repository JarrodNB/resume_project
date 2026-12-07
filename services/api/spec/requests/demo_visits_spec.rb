# Each demo a link starts keeps a visit record: guide rooms opened (a rejoin is not a new one), the
# latest and furthest tour stop, how the guide ended and its seconds, each counted once. The record
# outlives the demo account and the operator lists it with `demo:list_visits`.
require "rails_helper"

RSpec.describe "Demo visits", type: :request do
  let(:invite) { create(:demo_invite) }
  let(:user) { Demo::StartDemoService.call(code: invite.code).value }
  let(:visit) { DemoVisit.find_by!(user_id: user.id) }
  let(:headers) { { "Authorization" => "Bearer guide-test" } }
  let(:realtime_usage) do
    { model: "gpt-realtime-2.1-mini", input_tokens: 1_000, cached_input_tokens: 400, output_tokens: 300, cost_microdollars: 9_000 }
  end

  around do |example|
    original = ENV["INTERVIEW_SERVICE_SECRET"]
    ENV["INTERVIEW_SERVICE_SECRET"] = "guide-test"
    example.run
  ensure
    ENV["INTERVIEW_SERVICE_SECRET"] = original
  end

  def join
    with_livekit_env { Demo::JoinGuideService.call(user: user) }
    user.demo_guide_connections.open.sole
  end

  def callback(connection, name, **params)
    post "/internal/demo_guide/connections/#{connection.id}/#{name}", params: params, headers: headers, as: :json
  end

  it "starts with the demo and records nothing about the guide until it is used" do
    freeze_time
    expect(visit).to have_attributes(demo_invite: invite, started_at: Time.current, guide_started_at: nil,
      guide_rooms_count: 0, last_stop: nil, furthest_stop: nil, guide_end_reason: nil, guide_seconds: 0)
  end

  it "counts new guide rooms, not rejoins, and marks the guide started only when the agent first claims one" do
    started = Time.current.change(usec: 0)
    connection = travel_to(started) { join }
    travel_to(started + 1.minute) { join } # a rejoin of the open room
    expect(visit.reload).to have_attributes(guide_started_at: nil, guide_rooms_count: 1) # the guide never arrived yet
    travel_to(started + 2.minutes) { callback(connection, "claim", room_name: connection.room_name) }
    travel_to(started + 3.minutes) { callback(connection, "claim", room_name: connection.room_name) } # a takeover
    expect(visit.reload).to have_attributes(guide_started_at: started + 2.minutes, guide_rooms_count: 1)
    Demo::FinishGuideService.for_visitor(connection: connection)
    second = travel_to(started + 4.minutes) { join }
    travel_to(started + 5.minutes) { callback(second, "claim", room_name: second.room_name) }
    expect(visit.reload).to have_attributes(guide_started_at: started + 2.minutes, guide_rooms_count: 2)
  end

  it "records a room the agent was refused because the allowance is spent" do
    connection = join
    allow(Demo::GuideAllowance).to receive(:spent?).and_return(true)
    callback(connection, "claim", room_name: connection.room_name)
    expect(visit.reload).to have_attributes(guide_started_at: nil, guide_end_reason: "allowance", guide_seconds: 0)
  end

  it "keeps the latest and the furthest tour stop" do
    connection = join
    callback(connection, "claim", room_name: connection.room_name)
    %w[welcome library job_resume library].each { |stop| callback(connection, "tour_stop", stop: stop) }
    expect(visit.reload).to have_attributes(last_stop: "library", furthest_stop: "job_resume")
  end

  it "adds each room's seconds once and keeps the latest end reason" do
    freeze_time
    connection = join
    callback(connection, "claim", room_name: connection.room_name)
    callback(connection, "heartbeat", sequence: 1, billed_seconds_delta: 90, usage: [ realtime_usage ])
    callback(connection, "finish", reason: "completed", final_sequence: 1)
    callback(connection, "finish", reason: "visitor_left") # a repeat changes nothing
    expect(visit.reload).to have_attributes(guide_end_reason: "completed", guide_seconds: 90)

    second = join
    callback(second, "claim", room_name: second.room_name)
    travel(40.seconds) { Demo::FinishGuideService.for_visitor(connection: second) } # 40 unreported seconds
    expect(visit.reload).to have_attributes(guide_end_reason: "ended_by_visitor", guide_seconds: 130)
  end

  it "counts a room recovery ended, once however often recovery runs" do
    freeze_time
    connection = join
    callback(connection, "claim", room_name: connection.room_name)
    travel(3.minutes) do
      Demo::RecoverGuideConnectionsService.call
      Demo::RecoverGuideConnectionsService.call
    end
    expect(visit.reload).to have_attributes(guide_end_reason: "disconnected", guide_seconds: 180)
  end

  it "outlives the demo account and goes with its link" do
    record = visit
    user.destroy!
    expect(record.reload.user_id).to be_nil
    invite.destroy!
    expect(DemoVisit.exists?(record.id)).to be(false)
  end

  it "ignores a demo account made before visits were recorded" do
    old_demo = create(:user, :demo)
    with_livekit_env { Demo::JoinGuideService.call(user: old_demo) }
    expect(old_demo.demo_guide_connections.count).to eq(1)
    expect(DemoVisit.count).to eq(0)
  end
end
