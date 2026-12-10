# Exercise owned live transcription admission and immutable completion without provider I/O.
require "rails_helper"

RSpec.describe "Live interview transcription captures" do
  let(:interview) { Interviews::CreateFixtureService.call(user: create(:user), execution_mode: "real").value }
  let(:input) { { interview: interview, question_id: interview.questions.first.id, expected_revision: 0 } }

  it "issues one owned capability and admits one paid connection before microphone upload" do
    result = Interviews::AuthorizeTranscriptionService.call(**input)
    expect(result).to be_success
    grant = result.value
    expect(grant[:token]).to be_present
    admitted = Interviews::TranscriptionCaptureService.call(action: "redeem", token: grant[:token], model: "gpt-transcribe")
    expect(admitted).to be_success
    capture = InterviewTranscriptionCapture.find(grant[:capture_id])
    expect(capture.status).to eq("streaming")
    expect(capture.ai_task.input).to include("model" => "gpt-transcribe")
    expect(capture.ai_task.ai_usage_attempts.find_by!(attempt_id: capture.observation_id)).to be_incomplete
    reservation = InterviewVerificationReservation.find_by!(observation_id: capture.observation_id)
    expect(reservation).to have_attributes(reserved_microdollars: 9_000, actual_microdollars: nil)
    expect(Interviews::TranscriptionCaptureService.call(action: "redeem", token: grant[:token], model: "gpt-transcribe")).not_to be_success
  end

  it "transcribes with the batch model, the same one the AI service names" do
    # services/ai/tests/test_interview_live_transcription.py checks the AI service's side.
    expect(Interviews::TranscriptionCaptureService::MODEL).to eq("gpt-transcribe")
    expect(Interviews::TranscriptionCaptureService::MODELS).to eq([ "gpt-transcribe", "gpt-live-transcribe" ])
  end

  it "refuses a model it does not bill, before admitting anything" do
    grant = Interviews::AuthorizeTranscriptionService.call(**input).value
    result = Interviews::TranscriptionCaptureService.call(action: "redeem", token: grant[:token], model: "whisper-9")
    expect(result).not_to be_success
    expect(InterviewTranscriptionCapture.find(grant[:capture_id]).status).to eq("authorized")
    expect(InterviewVerificationReservation.count).to eq(0)
    expect(interview.user.ai_tasks.interview_transcription).to be_empty
  end

  it "records an AI process on the earlier code, which names no model, under the earlier model at its reported price" do
    grant = Interviews::AuthorizeTranscriptionService.call(**input).value
    expect(Interviews::TranscriptionCaptureService.call(action: "redeem", token: grant[:token])).to be_success
    capture = InterviewTranscriptionCapture.find(grant[:capture_id])
    expect(InterviewVerificationReservation.find_by!(observation_id: capture.observation_id).reserved_microdollars).to eq(34_000)
    usage = { "audio_milliseconds" => 120_000, "cost_microdollars" => 34_000 }
    expect(Interviews::TranscriptionCaptureService.call(action: "finish", capture_id: capture.id, transcript: "My answer", usage: usage)).to be_success
    expect(AiUsage::AttemptEntries.as_hashes(capture.ai_task.ai_usage_attempts.sole).sole).to include(
      "model" => "gpt-live-transcribe", "audio_milliseconds" => 120_000, "cost_microdollars" => 34_000)
    expect(capture.ai_task.reload.cost_microdollars).to eq(34_000)
  end
end

RSpec.describe "Live capture recovery and accounting" do
  let(:interview) { Interviews::CreateFixtureService.call(user: create(:user), execution_mode: "real").value }
  let(:input) { { interview: interview, question_id: interview.questions.first.id, expected_revision: 0 } }
  def capture
    @capture ||= begin
      grant = Interviews::AuthorizeTranscriptionService.call(**input).value
      Interviews::TranscriptionCaptureService.call(action: "redeem", token: grant[:token], model: "gpt-transcribe")
      InterviewTranscriptionCapture.find(grant[:capture_id])
    end
  end

  it "persists final text once and reconciles the actual receipt without charging twice" do
    # One second at US$0.0045 a minute.
    usage = { "audio_milliseconds" => 1000, "cost_microdollars" => 75 }
    args = { action: "finish", capture_id: capture.id, transcript: "My answer", usage: usage }
    expect(Interviews::TranscriptionCaptureService.call(**args)).to be_success
    expect(Interviews::TranscriptionCaptureService.call(**args)).to be_success
    expect(capture.reload.transcript).to eq("My answer")
    expect(capture.ai_task.ai_task_outcomes.pluck(:status)).to eq([ "completed" ])
    expect(capture.ai_task.reload.cost_microdollars).to eq(75)
    expect(AiUsage::AttemptEntries.as_hashes(capture.ai_task.ai_usage_attempts.sole).sole).to eq(
      "stage" => "transcription", "provider" => "openai", "model" => "gpt-transcribe", "audio_milliseconds" => 1000, "cost_microdollars" => 75)
    expect(InterviewVerificationReservation.find_by!(observation_id: capture.observation_id).actual_microdollars).to eq(75)
    expect(Interviews::TranscriptionCaptureService.call(**args.merge(transcript: "Changed"))).not_to be_success
  end

  it "refuses a batch-model cost above two minutes of audio at its price" do
    usage = { "audio_milliseconds" => 120_000, "cost_microdollars" => 9_001 }
    result = Interviews::TranscriptionCaptureService.call(action: "finish", capture_id: capture.id, transcript: "My answer", usage: usage)
    expect(result).not_to be_success
    expect(capture.reload.status).to eq("streaming")
    expect(Interviews::TranscriptionCaptureService.call(action: "finish", capture_id: capture.id, transcript: "My answer",
      usage: usage.merge("cost_microdollars" => 9_000))).to be_success
  end

  it "preserves unknown cost after disconnect and can reconcile a late receipt" do
    args = { action: "fail", capture_id: capture.id }
    expect(Interviews::TranscriptionCaptureService.call(**args)).to be_success
    expect(capture.ai_task.ai_usage_attempts.find_by!(attempt_id: capture.observation_id)).to be_incomplete
    expect(Interviews::TranscriptionCaptureService.call(**args.merge(usage: { "audio_milliseconds" => 1000, "cost_microdollars" => 75 }))).to be_success
    expect(capture.ai_task.reload.cost_microdollars).to eq(75)
    expect(capture.ai_task.ai_task_outcomes.pluck(:status)).to eq([ "failed" ])
  end

  it "rejects stale and abandoned completions while preserving their reported cost" do
    capture
    interview.update!(revision: 1, status: "abandoned")
    result = Interviews::TranscriptionCaptureService.call(action: "finish", capture_id: capture.id, transcript: "Late answer",
      usage: { "audio_milliseconds" => 1000, "cost_microdollars" => 75 })
    expect(result).not_to be_success
    expect(capture.reload.transcript).to be_nil
    expect(capture.ai_task.reload.cost_microdollars).to eq(75)
  end

  it "rejects another active capture, stale input and a foreign question" do
    capture
    expect(Interviews::AuthorizeTranscriptionService.call(**input)).not_to be_success
    expect(Interviews::AuthorizeTranscriptionService.call(**input.merge(expected_revision: 1))).not_to be_success
    expect(Interviews::AuthorizeTranscriptionService.call(**input.merge(question_id: SecureRandom.uuid))).not_to be_success
  end

  it "releases expired capture slots and scrubs their text on session content cleanup" do
    capture.update!(expires_at: 1.second.ago)
    interview.update!(expires_at: 1.second.ago)
    expect(Interviews::CleanupService.call).to be_success
    expect(capture.reload.status).to eq("failed")
    expect(capture.ai_task.reload.status).to eq("failed")
    expect(capture.ai_task.ai_task_outcomes.pluck(:status)).to eq([ "failed" ])
    expect(capture.ai_task.ai_usage_attempts.find_by!(attempt_id: capture.observation_id)).to be_incomplete
  end
end

RSpec.describe "Live capture authorization fences" do
  let(:user) { create(:user) }
  let(:interview) { Interviews::CreateFixtureService.call(user: user, execution_mode: "real").value }
  let(:input) { { interview: interview, question_id: interview.questions.first.id, expected_revision: 0 } }

  it "replaces an unredeemed capability without blocking a new answer" do
    first = Interviews::AuthorizeTranscriptionService.call(**input).value
    second = Interviews::AuthorizeTranscriptionService.call(**input).value
    expect(second[:capture_id]).not_to eq(first[:capture_id])
    expect(Interviews::TranscriptionCaptureService.call(action: "redeem", token: first[:token])).not_to be_success
    expect(Interviews::TranscriptionCaptureService.call(action: "redeem", token: second[:token])).to be_success
  end

  it "permits only one paid stream across the owner's interviews, even with earlier grants" do
    first = Interviews::AuthorizeTranscriptionService.call(**input).value
    other = Interviews::CreateFixtureService.call(user: user, execution_mode: "real").value
    second = Interviews::AuthorizeTranscriptionService.call(interview: other, question_id: other.questions.first.id, expected_revision: 0).value
    expect(Interviews::TranscriptionCaptureService.call(action: "redeem", token: first[:token])).to be_success
    expect(Interviews::TranscriptionCaptureService.call(action: "redeem", token: second[:token])).not_to be_success
    expect(InterviewVerificationReservation.count).to eq(1)
  end

  it "records a failure even when provider admission fails before the task attaches to its capture" do
    grant = Interviews::AuthorizeTranscriptionService.call(**input).value
    allow(Interviews::VerificationBudget).to receive(:reserve).and_return(false)
    expect(Interviews::TranscriptionCaptureService.call(action: "redeem", token: grant[:token])).not_to be_success
    task = interview.user.ai_tasks.interview_transcription.sole
    expect(task.ai_task_outcomes.pluck(:status)).to eq([ "failed" ])
    expect(InterviewTranscriptionCapture.find(grant[:capture_id]).ai_task_id).to be_nil
  end

  it "announces an expired admitted capture when a fresh authorization releases its slot" do
    first = Interviews::AuthorizeTranscriptionService.call(**input).value
    expect(Interviews::TranscriptionCaptureService.call(action: "redeem", token: first[:token])).to be_success
    capture = InterviewTranscriptionCapture.find(first[:capture_id])
    capture.update!(expires_at: 1.second.ago)
    expect(Interviews::AuthorizeTranscriptionService.call(**input)).to be_success
    expect(capture.ai_task.ai_task_outcomes.pluck(:status)).to eq([ "failed" ])
  end

  it "caps cancelled attempts per question without charging unredeemed capabilities" do
    6.times { expect(Interviews::AuthorizeTranscriptionService.call(**input)).to be_success }
    expect(Interviews::AuthorizeTranscriptionService.call(**input)).not_to be_success
    expect(InterviewVerificationReservation.count).to eq(0)
  end

  it "gives each new prompt on the same question its own capture limit" do
    6.times { expect(Interviews::AuthorizeTranscriptionService.call(**input)).to be_success }
    InterviewTranscriptionCapture.update_all(status: "failed")
    interview.update!(revision: interview.revision + 1)
    expect(Interviews::AuthorizeTranscriptionService.call(**input, expected_revision: interview.revision)).to be_success
  end

  it "scrubs capture text synchronously on abandonment while retaining its bill" do
    grant = Interviews::AuthorizeTranscriptionService.call(**input).value
    Interviews::TranscriptionCaptureService.call(action: "redeem", token: grant[:token])
    capture = InterviewTranscriptionCapture.find(grant[:capture_id])
    Interviews::TranscriptionCaptureService.call(action: "finish", capture_id: capture.id, transcript: "Private answer")
    expect(Interviews::AbandonService.call(interview: interview)).to be_success
    expect(capture.reload.transcript).to be_nil
    expect(capture.ai_task.ai_usage_attempts.find_by!(attempt_id: capture.observation_id)).to be_incomplete
  end

  it "does not let already scrubbed rows starve later expired capture cleanup" do
    grant = Interviews::AuthorizeTranscriptionService.call(**input).value
    capture = InterviewTranscriptionCapture.find(grant[:capture_id])
    capture.update!(status: "failed", transcript: nil)
    interview.update!(expires_at: 1.second.ago)
    other = Interviews::CreateFixtureService.call(user: user, execution_mode: "real").value
    later = Interviews::AuthorizeTranscriptionService.call(interview: other, question_id: other.questions.first.id, expected_revision: 0).value
    later_capture = InterviewTranscriptionCapture.find(later[:capture_id])
    later_capture.update!(expires_at: 1.second.ago)
    Interviews::CleanupService.call(limit: 1)
    expect(later_capture.reload.status).to eq("failed")
  end
end

RSpec.describe "Capture and submitted answer admission" do
  it "rejects a late capability redemption once an answer is already processing" do
    interview = Interviews::CreateFixtureService.call(user: create(:user), execution_mode: "real").value
    question = interview.questions.first
    grant = Interviews::AuthorizeTranscriptionService.call(interview: interview, question_id: question.id, expected_revision: 0).value
    recording = ready_interview_recording(interview)
    expect(Interviews::SubmitTurnService.call(interview: interview, question_id: question.id,
      recording_id: recording.id, expected_revision: 0, submission_key: "already-submitted")).to be_success
    result = Interviews::TranscriptionCaptureService.call(action: "redeem", token: grant[:token])
    expect(result).not_to be_success
    expect(InterviewVerificationReservation.count).to eq(0)
  end
end
