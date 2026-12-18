# The demo guide agent's private Rails callbacks: claiming its dispatched connection, heartbeats with
# usage, tour progress and finishing. All are safe to repeat; stale or foreign calls are refused with
# 409 and change nothing, malformed ones with 422 `invalid_request`, and calls for a connection or demo
# that is over carry `connection_ended`.
require "rails_helper"

RSpec.describe "Internal demo guide connections", type: :request do
  let(:user) { create(:user, :demo) }
  let(:connection) do
    with_livekit_env { Demo::JoinGuideService.call(user: user) }
    user.demo_guide_connections.sole
  end
  let(:headers) { { "Authorization" => "Bearer guide-test" } }
  let(:base) { "/internal/demo_guide/connections/#{connection.id}" }
  let(:answer_usage) do
    { model: "gpt-6-luna", input_tokens: 1_000, cached_input_tokens: 400, output_tokens: 300, cost_microdollars: 9_000 }
  end

  around do |example|
    original = ENV["INTERVIEW_SERVICE_SECRET"]
    ENV["INTERVIEW_SERVICE_SECRET"] = "guide-test"
    example.run
  ensure
    ENV["INTERVIEW_SERVICE_SECRET"] = original
  end

  def claim(room_name: connection.room_name)
    post "#{base}/claim", params: { room_name: room_name }, headers: headers, as: :json
  end

  def heartbeat(sequence, billed_seconds_delta: 30, usage: [ answer_usage ])
    post "#{base}/heartbeat", params: { sequence: sequence, billed_seconds_delta: billed_seconds_delta, usage: usage },
      headers: headers, as: :json
  end

  def tour_stop(stop)
    post "#{base}/tour_stop", params: { stop: stop }, headers: headers, as: :json
  end

  def finish(reason = "completed", **extra)
    post "#{base}/finish", params: { reason: reason, **extra }, headers: headers, as: :json
  end

  it "requires the interview service secret on every callback" do
    %w[claim heartbeat tour_stop finish].each do |callback|
      post "#{base}/#{callback}", params: {}, as: :json
      expect(response).to have_http_status(:unauthorized)
      post "#{base}/#{callback}", params: {}, headers: { "Authorization" => "Bearer wrong" }, as: :json
      expect(response).to have_http_status(:unauthorized)
    end
    expect(connection.reload.status).to eq("authorized")
  end

  it "answers 404 for an unknown connection" do
    post "/internal/demo_guide/connections/#{SecureRandom.uuid}/claim", params: { room_name: "x" }, headers: headers, as: :json
    expect(response).to have_http_status(:not_found)
  end

  describe "claim" do
    it "marks the connection connected once, opens one bill and returns the seconds left and heartbeat sequence" do
      freeze_time do
        claim
        expect(response).to have_http_status(:ok)
        expect(response.headers["Cache-Control"]).to eq("no-store")
        expect(response.parsed_body).to eq("seconds_left" => 900, "heartbeat_sequence" => 0)
        expect(connection.reload).to have_attributes(status: "connected", claimed_at: Time.current, last_heartbeat_at: Time.current,
          usage_gap: false, unreported_seconds: 0)
      end
      task = connection.ai_task
      expect(task).to have_attributes(user_id: user.id, task_type: "demo_guide_conversation", status: "queued", subject: connection,
        counts_toward_trial_budget: false, input: { "demo_guide_connection_id" => connection.id })
      expect(task.ai_usage_attempts.sole).to have_attributes(attempt_id: connection.observation_id, finalized: false)
      first_claimed_at = connection.claimed_at
      travel 5.seconds do
        claim # a takeover (or a lost reply's retry) keeps the first claim and bill, and marks the usage incomplete
        expect(response).to have_http_status(:ok)
      end
      expect(connection.reload).to have_attributes(claimed_at: first_claimed_at, ai_task_id: task.id, usage_gap: true)
      expect(user.ai_tasks.count).to eq(1)
    end

    it "lets a takeover agent continue from the last applied heartbeat and charges the time the first agent never reported" do
      freeze_time
      claim
      travel(30.seconds) { 3.times { |index| heartbeat(index + 1) } }
      travel(70.seconds) do
        claim
        expect(response).to have_http_status(:ok)
        expect(response.parsed_body).to eq("seconds_left" => 810, "heartbeat_sequence" => 3)
        expect(connection.reload).to have_attributes(usage_gap: true, unreported_seconds: 40, last_heartbeat_at: Time.current)
        expect(Demo::GuideAllowance.remaining_microdollars(user)).to eq(600_000 - 27_000 - 40_000)
        # The takeover agent's own heartbeats follow on from 3; a restart at 1 would be stale.
        heartbeat(4)
        expect(response.parsed_body).to eq("action" => "continue")
      end
    end

    it "ends an unclaimed room as allowance, telling the agent to leave, when the allowance is already spent" do
      connection # joined while there was allowance left
      earlier = create(:demo_guide_connection, user: user, status: "ended", end_reason: "completed")
      earlier.update!(ai_task: create(:ai_task, user: user, task_type: "demo_guide_conversation", status: "completed",
        cost_microdollars: Demo::GuideAllowance::LIFETIME_MICRODOLLARS))
      claim
      expect(response).to have_http_status(:conflict)
      expect(response.parsed_body).to eq("errors" => [ "The guide allowance is spent" ], "code" => "connection_ended")
      expect(connection.reload).to have_attributes(status: "ended", end_reason: "allowance", ai_task_id: nil, unreported_seconds: 0)

      other = create(:user, :demo)
      rejoined = with_livekit_env { Demo::JoinGuideService.call(user: other) } && other.demo_guide_connections.sole
      create(:ai_task, user: create(:user, :demo), status: "completed", cost_microdollars: DEMO_DAILY_AI_BUDGET_MICRODOLLARS)
      post "/internal/demo_guide/connections/#{rejoined.id}/claim", params: { room_name: rejoined.room_name }, headers: headers, as: :json
      expect(response.parsed_body).to include("code" => "connection_ended")
      expect(rejoined.reload).to have_attributes(status: "ended", end_reason: "allowance")
    end

    it "refuses another room, a malformed room name and a missing one without changes" do
      claim(room_name: "demo-guide-other")
      expect(response).to have_http_status(:conflict)
      expect(response.parsed_body).to eq("errors" => [ "Guide connection does not match this room" ])
      post "#{base}/claim", params: { room_name: 12 }, headers: headers, as: :json
      expect(response).to have_http_status(:unprocessable_content)
      expect(response.parsed_body).to include("code" => "invalid_request")
      post "#{base}/claim", params: {}, headers: headers, as: :json
      expect(response).to have_http_status(:unprocessable_content)
      expect(connection.reload).to have_attributes(status: "authorized", ai_task_id: nil)
    end

    it "refuses an ended connection and an expired demo with connection_ended" do
      connection.update!(status: "ended", ended_at: Time.current, end_reason: "failed")
      claim
      expect(response).to have_http_status(:conflict)
      expect(response.parsed_body).to eq("errors" => [ "Guide connection has ended" ], "code" => "connection_ended")

      other = create(:user, :demo)
      guide = with_livekit_env { Demo::JoinGuideService.call(user: other) } && other.demo_guide_connections.sole
      other.update_columns(demo_expires_at: 1.minute.ago)
      post "/internal/demo_guide/connections/#{guide.id}/claim", params: { room_name: guide.room_name }, headers: headers, as: :json
      expect(response).to have_http_status(:conflict)
      expect(response.parsed_body).to eq("errors" => [ "This demo has ended" ], "code" => "connection_ended")
      expect(guide.reload.status).to eq("authorized")
    end
  end

  describe "heartbeat" do
    it "adds counted seconds and usage once per sequence, replays a repeat and refuses an older one" do
      claim
      travel 30.seconds do
        heartbeat(1)
        expect(response).to have_http_status(:ok)
        expect(response.parsed_body).to eq("action" => "continue")
        expect(connection.reload).to have_attributes(billed_seconds: 30, heartbeat_sequence: 1, last_heartbeat_at: Time.current)
      end
      heartbeat(1)
      expect(response).to have_http_status(:ok)
      expect(response.parsed_body).to eq("action" => "continue")
      heartbeat(2, billed_seconds_delta: 12, usage: [ answer_usage, { model: "gpt-transcribe", audio_milliseconds: 12_000, cost_microdollars: 900 },
        { model: "gpt-4o-mini-tts", input_tokens: 50, output_tokens: 2_000, cost_microdollars: 24_030 } ])
      heartbeat(1)
      expect(response).to have_http_status(:conflict)
      expect(response.parsed_body).to eq("errors" => [ "Heartbeat sequence is stale" ])
      expect(connection.reload).to have_attributes(billed_seconds: 42, heartbeat_sequence: 2)
      task = connection.ai_task.reload
      expect(task).to have_attributes(input_tokens: 2_050, cached_input_tokens: 800, output_tokens: 2_600, cost_microdollars: 42_930)
      expect(AiUsage::AttemptEntries.as_hashes(task.ai_usage_attempts.sole)).to contain_exactly(
        { "stage" => "demo_guide", "provider" => "openai", "model" => "gpt-6-luna", "input_tokens" => 2_000,
          "cached_input_tokens" => 800, "output_tokens" => 600, "cost_microdollars" => 18_000 },
        { "stage" => "demo_guide", "provider" => "openai", "model" => "gpt-transcribe", "audio_milliseconds" => 12_000,
          "cost_microdollars" => 900 },
        { "stage" => "demo_guide", "provider" => "openai", "model" => "gpt-4o-mini-tts", "input_tokens" => 50,
          "output_tokens" => 2_000, "cost_microdollars" => 24_030 }
      )
    end

    it "still bills the earlier realtime model, from a worker running the earlier code during a deploy" do
      claim
      heartbeat(1, usage: [ answer_usage.merge(model: "gpt-realtime-2.1-mini") ])
      expect(response).to have_http_status(:ok)
      expect(connection.reload.ai_task.cost_microdollars).to eq(9_000)
    end

    it "counts guide spend toward the all-demo budget and the guide allowance, not the demo's own cap for other AI work" do
      claim
      heartbeat(1, usage: [ answer_usage.merge(cost_microdollars: 450_000) ])
      expect(AiUsage::DemoDailySpend.known_microdollars).to eq(450_000)
      expect(Demo::GuideAllowance.remaining_microdollars(user)).to eq(150_000)
      expect(AiUsage::DailySpend.known_microdollars(user)).to eq(0)
      expect(AiUsage::CheckAiTaskAllowanceService.call(user: user)).to be_success
      expect(user.ai_tasks.general_ai).to be_empty
      expect(AiTasks::ListRunningTasksService.call(user: user).value).to be_empty
    end

    it "says wrap up for allowance once the guide allowance is spent, counting this heartbeat's cost" do
      claim
      heartbeat(1, usage: [ answer_usage.merge(cost_microdollars: Demo::GuideAllowance::LIFETIME_MICRODOLLARS - 1) ])
      expect(response.parsed_body).to eq("action" => "continue")
      heartbeat(2, usage: [ answer_usage.merge(cost_microdollars: 1) ])
      expect(response.parsed_body).to eq("action" => "wrap_up", "reason" => "allowance")
    end

    it "says wrap up for allowance once all demos together have spent today's budget" do
      claim
      other = create(:user, :demo)
      create(:ai_task, user: other, status: "completed", cost_microdollars: DEMO_DAILY_AI_BUDGET_MICRODOLLARS)
      heartbeat(1, usage: [])
      expect(response.parsed_body).to eq("action" => "wrap_up", "reason" => "allowance")
    end

    it "says wrap up for time_limit after 15 counted minutes or 25 minutes on the wall clock" do
      claim
      heartbeat(1, billed_seconds_delta: 899, usage: [])
      expect(response.parsed_body).to eq("action" => "continue")
      heartbeat(2, billed_seconds_delta: 1, usage: [])
      expect(response.parsed_body).to eq("action" => "wrap_up", "reason" => "time_limit")
    end

    it "says wrap up for time_limit once the connection has been claimed 25 minutes, however little was counted" do
      claim
      travel(Demo::GuideAllowance::CONNECTION_WALL_CLOCK - 1.second) do
        heartbeat(1, billed_seconds_delta: 0, usage: [])
        expect(response.parsed_body).to eq("action" => "continue")
      end
      travel(Demo::GuideAllowance::CONNECTION_WALL_CLOCK + 1.second) do
        heartbeat(2, billed_seconds_delta: 0, usage: [])
        expect(response.parsed_body).to eq("action" => "wrap_up", "reason" => "time_limit")
      end
    end

    it "counts an unpriced bill at the conservative per-second rate" do
      claim
      heartbeat(1, billed_seconds_delta: 100, usage: [ answer_usage.except(:cost_microdollars) ])
      expect(response).to have_http_status(:ok)
      expect(Demo::GuideAllowance.remaining_microdollars(user)).to eq(600_000 - (100 * Demo::GuideAllowance::UNPRICED_MICRODOLLARS_PER_SECOND))
    end

    it "refuses an unclaimed connection, malformed heartbeats and unknown models without changes" do
      heartbeat(1)
      expect(response).to have_http_status(:conflict)
      expect(response.parsed_body).to eq("errors" => [ "The guide agent has not claimed this connection" ])
      claim
      [ { sequence: "1", billed_seconds_delta: 30, usage: [] }, { sequence: 0, billed_seconds_delta: 30, usage: [] },
        { sequence: 1, billed_seconds_delta: 901, usage: [] }, { sequence: 1, billed_seconds_delta: 30, usage: [ answer_usage.merge(extra: 1) ] },
        { sequence: 1, billed_seconds_delta: 30, usage: [ answer_usage, answer_usage ] } ].each do |body|
        post "#{base}/heartbeat", params: body, headers: headers, as: :json
        expect(response).to have_http_status(:unprocessable_content), body.inspect
        expect(response.parsed_body).to include("code" => "invalid_request")
      end
      # The live interview's retired transcription model is not the guide's.
      heartbeat(1, usage: [ { model: "gpt-live-transcribe", audio_milliseconds: 10, cost_microdollars: 1 } ])
      expect(response).to have_http_status(:conflict)
      expect(response.parsed_body).to include("code" => "unknown_usage_model")
      expect(connection.reload).to have_attributes(heartbeat_sequence: 0, billed_seconds: 0)
      expect(connection.ai_task.cost_microdollars).to eq(0)
    end

    it "tells the agent to leave once the connection ended or the demo expired" do
      claim
      user.update_columns(demo_expires_at: 1.second.ago)
      heartbeat(1)
      expect(response).to have_http_status(:conflict)
      expect(response.parsed_body).to include("code" => "connection_ended")
      expect(connection.reload.heartbeat_sequence).to eq(0)
    end
  end

  describe "tour_stop" do
    it "records the stop reached, accepts repeats and any order, and refuses unknown stops" do
      tour_stop("library")
      expect(response).to have_http_status(:conflict)
      claim
      tour_stop("library")
      expect(response).to have_http_status(:ok)
      expect(response.parsed_body).to eq({})
      tour_stop("library")
      expect(response).to have_http_status(:ok)
      tour_stop("welcome")
      expect(connection.reload.current_tour_stop).to eq("welcome")
      tour_stop("checkout")
      expect(response).to have_http_status(:unprocessable_content)
      expect(response.parsed_body).to include("code" => "invalid_request")
      expect(connection.reload.current_tour_stop).to eq("welcome")
    end
  end

  describe "finish" do
    it "ends the connection with a known bill, is safe to repeat, and later callbacks are told to leave" do
      claim
      heartbeat(1)
      travel(20.seconds) { finish("completed", final_sequence: 1) }
      expect(response).to have_http_status(:ok)
      expect(response.parsed_body).to eq({})
      expect(connection.reload).to have_attributes(status: "ended", end_reason: "completed")
      task = connection.ai_task.reload
      expect(task).to have_attributes(status: "completed", cost_microdollars: 9_000)
      expect(task.ai_usage_attempts.sole).to have_attributes(finalized: true, incomplete: false)
      expect(connection.unreported_seconds).to eq(0)
      expect(user.ai_task_outcomes).to be_empty
      finish("visitor_left")
      expect(response).to have_http_status(:ok)
      expect(connection.reload).to have_attributes(end_reason: "completed", unreported_seconds: 0)
      heartbeat(2)
      expect(response).to have_http_status(:conflict)
      expect(response.parsed_body).to include("code" => "connection_ended")
      tour_stop("wrap_up")
      expect(response.parsed_body).to include("code" => "connection_ended")
    end

    it "keeps the bill unknown and charges the unreported time when the agent names an older final heartbeat, or none" do
      freeze_time
      claim
      heartbeat(1)
      travel(10.seconds) { heartbeat(2) }
      travel(25.seconds) { finish("time_limit", final_sequence: 1) }
      expect(connection.reload.ai_task.ai_usage_attempts.sole.incomplete).to be(true)
      expect(connection.unreported_seconds).to eq(15)

      other = create(:user, :demo)
      silent = with_livekit_env { Demo::JoinGuideService.call(user: other) } && other.demo_guide_connections.sole
      post "/internal/demo_guide/connections/#{silent.id}/claim", params: { room_name: silent.room_name }, headers: headers, as: :json
      post "/internal/demo_guide/connections/#{silent.id}/heartbeat", params: { sequence: 1, billed_seconds_delta: 30, usage: [ answer_usage ] },
        headers: headers, as: :json
      travel(45.seconds) do
        2.times do # a repeat finish changes nothing
          post "/internal/demo_guide/connections/#{silent.id}/finish", params: { reason: "completed" }, headers: headers, as: :json
          expect(response).to have_http_status(:ok)
        end
      end
      expect(silent.reload.ai_task.ai_usage_attempts.sole.incomplete).to be(true)
      expect(silent.unreported_seconds).to eq(45)
      expect(Demo::GuideAllowance.remaining_microdollars(other)).to eq(600_000 - 9_000 - 45_000)

      other = create(:user, :demo)
      taken = with_livekit_env { Demo::JoinGuideService.call(user: other) } && other.demo_guide_connections.sole
      2.times { post "/internal/demo_guide/connections/#{taken.id}/claim", params: { room_name: taken.room_name }, headers: headers, as: :json }
      post "/internal/demo_guide/connections/#{taken.id}/finish", params: { reason: "completed", final_sequence: 0 }, headers: headers, as: :json
      expect(taken.reload.ai_task.ai_usage_attempts.sole.incomplete).to be(true)
    end

    it "refuses unknown reasons and a malformed final heartbeat" do
      claim
      finish("bored")
      expect(response).to have_http_status(:unprocessable_content)
      finish("completed", final_sequence: "2")
      expect(response).to have_http_status(:unprocessable_content)
      expect(connection.reload.status).to eq("connected")
    end

    it "ends an unclaimed connection without a bill" do
      finish("failed")
      expect(response).to have_http_status(:ok)
      expect(connection.reload).to have_attributes(status: "ended", end_reason: "failed", ai_task_id: nil)
    end
  end
end
