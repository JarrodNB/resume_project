# The live bill accepts only the models the live agent uses (the realtime model, its transcription
# and its turn decider), plus its earlier transcription model (so a worker still running the earlier
# code is not refused). The AI service keeps the same names
# as fixed constants (services/ai/tests/test_model_prices.py checks the same values), so a changed
# name on one side fails a test instead of silently ending every live interview.
require "rails_helper"

RSpec.describe Interviews::LiveConversationBill do
  it "bills exactly the live agent's realtime, transcription and turn decider models, plus its earlier transcription model" do
    expect(described_class::MODELS).to eq([ "gpt-realtime-2.1-mini", "gpt-transcribe", "gpt-live-transcribe", "gpt-6-luna" ])
  end

  it "accepts a heartbeat with a priced turn decider entry beside the realtime and transcription entries" do
    usage = [
      { "model" => "gpt-realtime-2.1-mini", "input_tokens" => 3_000, "cached_input_tokens" => 0, "output_tokens" => 200, "cost_microdollars" => 9_000 },
      { "model" => "gpt-transcribe", "audio_milliseconds" => 12_500, "cost_microdollars" => 938 },
      { "model" => "gpt-6-luna", "input_tokens" => 2_000, "cached_input_tokens" => 0, "output_tokens" => 60, "cost_microdollars" => 230 }
    ]
    expect(described_class.valid_usage?(usage)).to be(true)
    expect(described_class.unknown_model?(usage)).to be(false)
    expect(described_class.unknown_model?([ { "model" => "gpt-6.1-terra", "input_tokens" => 1 } ])).to be(true)
  end

  it "has a verification reservation for the realtime model, so a claim can open the bill" do
    expect(Interviews::VerificationBudget::RESERVATIONS).to have_key([ "live_conversation", "openai", described_class::REALTIME_MODEL ])
  end

  it "shares the session's preparation admission and fails closed when that admission is missing" do
    user = create(:user)
    interview = ready_live_interview(user)
    connection = with_livekit_env do
      Interviews::JoinLiveService.call(interview: interview)
      interview.reload.live_connections.sole
    end
    interview.operations.preparation.first.update!(ai_task: nil)

    result = Interviews::ClaimLiveConnectionService.call(connection: connection, room_name: connection.room_name)
    expect(result).not_to be_success
    expect(result.errors.join).to include("admission is invalid")
    expect(connection.reload).to have_attributes(status: "authorized", ai_task: nil)
    expect(user.ai_tasks.where(task_type: "interview_live_conversation")).to be_empty
  end
end
