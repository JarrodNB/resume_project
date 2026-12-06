# Exercises replacing the exact reviewed answer without advancing or losing the last saved attempt.
require "rails_helper"

RSpec.describe "Interview answer retry" do
  let(:interview) { Interviews::CreateFixtureService.call(user: create(:user), question_count: 2).value }
  let(:question) { interview.questions.first }
  let(:coaching) { { "strengths" => [ "Concrete action." ], "improvements" => [ "Add the result." ], "example_answer" => "I repaired the scheduler and [add the true result]." } }
  let!(:original) do
    turn = Interviews::SubmitTurnService.call(interview: interview, question_id: question.id,
      transcription_mode: "typed", candidate_transcript: "I repaired the scheduler.", expected_revision: 0,
      submission_key: SecureRandom.uuid).value
    claim(turn)
    expect(accept(turn, "I repaired the scheduler.")).to be_success
    turn.reload
  end

  def claim(turn)
    turn.update!(status: "running", claim_generation: 1, attempt_id: SecureRandom.uuid,
      lease_expires_at: 30.seconds.from_now, execution_deadline: 2.minutes.from_now)
  end

  def accept(turn, text, **args)
    Interviews::AcceptTurnService.call(operation: turn, attempt_id: turn.attempt_id, claim_generation: turn.claim_generation,
      transcript: text, decision: "continue", reply: "What changed?", coaching: coaching, **args)
  end

  def retry_input(**args)
    { interview: interview.reload, question_id: question.id, transcription_mode: "typed",
      candidate_transcript: "I repaired the scheduler and reduced failures.", expected_revision: interview.revision,
      retry_operation_id: original.id, submission_key: SecureRandom.uuid }.merge(args)
  end

  it "reserves a retry of the current exact prompt while preserving the saved answer and feedback" do
    saved = interview.messages.answer.last
    result = Interviews::SubmitTurnService.call(**retry_input)
    expect(result).to be_success
    expect(result.value.message_id).to eq(saved.id)
    expect(saved.reload).to have_attributes(content: "I repaired the scheduler.", coaching: coaching)
    expect(question.reload.accepted_answer_count).to eq(1)
    expect(interview.reload.revision).to eq(1)
    expect(Interviews::ContinueTurnService.call(interview: interview, operation_id: original.id,
      expected_revision: 1)).not_to be_success
  end

  it "atomically replaces the current answer and feedback without another accepted-answer slot" do
    saved = interview.messages.answer.last
    receipt = original.accepted_result.deep_dup
    input = retry_input
    turn = Interviews::SubmitTurnService.call(**input).value
    claim(turn)
    revised = coaching.merge("example_answer" => "I repaired the scheduler and reduced failures.")
    expect(accept(turn, input[:candidate_transcript], coaching: revised)).to be_success
    expect(saved.reload).to have_attributes(content: input[:candidate_transcript], coaching: revised)
    expect(interview.messages.answer.count).to eq(1)
    expect(question.reload.accepted_answer_count).to eq(1)
    expect(original.reload.pending_response).to eq({})
    expect(original.accepted_result).to eq(receipt)
    expect(Interviews::TurnReview.current(interview.reload)).to include(operation_id: turn.id,
      answer_message_id: saved.id, prompt_message_id: interview.messages.opening.first.id)
    expect(accept(turn, input[:candidate_transcript], coaching: revised)).to be_success
    expect(question.reload.accepted_answer_count).to eq(1)
    expect(Interviews::ContinueTurnService.call(interview: interview, operation_id: turn.id,
      expected_revision: interview.revision)).to be_success
    expect(interview.messages.follow_up.count).to eq(1)
  end

  it "keeps the previous saved attempt after a failed retry and permits continuing it" do
    saved = interview.messages.answer.last
    turn = Interviews::SubmitTurnService.call(**retry_input).value
    claim(turn)
    expect(accept(turn, turn.candidate_transcript, coaching: coaching.merge("strengths" => []))).not_to be_success
    expect(saved.reload).to have_attributes(content: "I repaired the scheduler.", coaching: coaching)
    expect(original.reload.pending_response).to be_present
    turn.update!(status: "failed", failure_code: "dependency_unavailable")
    expect(Interviews::ContinueTurnService.call(interview: interview.reload, operation_id: original.id,
      expected_revision: interview.revision)).to be_success
    expect(question.reload.accepted_answer_count).to eq(1)
  end

  it "replays the original acceptance and retry submission without restoring replaced content" do
    input = retry_input
    turn = Interviews::SubmitTurnService.call(**input).value
    expect(Interviews::SubmitTurnService.call(**input).value.id).to eq(turn.id)
    expect(Interviews::SubmitTurnService.call(**input.except(:retry_operation_id))).not_to be_success
    claim(turn)
    expect(accept(turn, input[:candidate_transcript])).to be_success
    expect(accept(original, "I repaired the scheduler.").value).to eq(original.accepted_result)
    expect(interview.messages.answer.last.content).to eq(input[:candidate_transcript])
    expect(Interviews::SubmitTurnService.call(**input).value.id).to eq(turn.id)
    expect(Interviews::SubmitTurnService.call(**retry_input)).not_to be_success
    expect(Interviews::ContinueTurnService.call(interview: interview.reload, operation_id: original.id,
      expected_revision: interview.revision)).not_to be_success
  end

  it "retries a follow-up and retains its exact prompt without increasing the follow-up allowance" do
    expect(Interviews::ContinueTurnService.call(interview: interview.reload, operation_id: original.id,
      expected_revision: interview.revision)).to be_success
    prompt = interview.messages.follow_up.last
    follow_up = Interviews::SubmitTurnService.call(**retry_input.except(:retry_operation_id).merge(
      candidate_transcript: "Failures fell.")).value
    claim(follow_up)
    expect(accept(follow_up, "Failures fell.")).to be_success
    replacement = Interviews::SubmitTurnService.call(**retry_input(retry_operation_id: follow_up.id)).value
    claim(replacement)
    expect(accept(replacement, replacement.candidate_transcript)).to be_success
    expect(Interviews::TurnReview.current(interview.reload)[:prompt_message_id]).to eq(prompt.id)
    expect(question.reload.accepted_answer_count).to eq(2)
    expect(interview.messages.answer.count).to eq(2)
  end

  it "allows retrying the final answer before completing the session" do
    interview.questions.where.not(id: question.id).delete_all
    replacement = Interviews::SubmitTurnService.call(**retry_input).value
    claim(replacement)
    expect(accept(replacement, replacement.candidate_transcript, decision: "advance", reply: nil)).to be_success
    expect(interview.reload.status).to eq("active")
    expect(Interviews::ContinueTurnService.call(interview: interview, operation_id: replacement.id,
      expected_revision: interview.revision)).to be_success
    expect(interview.reload.status).to eq("completed")
    expect(interview.messages.answer.pluck(:content)).to eq([ replacement.candidate_transcript ])
  end

  it "keeps continuation available after the existing prepared submission limit is reached" do
    interview.operations.create!(kind: "preparation", status: "accepted", accepted_at: Time.current,
      result_fingerprint: "prepared")
    5.times do
      failed = Interviews::SubmitTurnService.call(**retry_input).value
      expect(failed).to be_present
      failed.update!(status: "failed", failure_code: "dependency_unavailable")
    end
    expect(Interviews::SubmitTurnService.call(**retry_input)).not_to be_success
    expect(question.reload.accepted_answer_count).to eq(1)
    expect(Interviews::ContinueTurnService.call(interview: interview.reload, operation_id: original.id,
      expected_revision: interview.revision)).to be_success
  end

  it "rolls back replacement content and review transfer if the new acceptance cannot be saved" do
    saved = interview.messages.answer.last
    replacement = Interviews::SubmitTurnService.call(**retry_input).value
    claim(replacement)
    allow(replacement).to receive(:update!).and_raise(ActiveRecord::RecordInvalid.new(replacement))
    expect(accept(replacement, replacement.candidate_transcript)).not_to be_success
    expect(saved.reload.content).to eq("I repaired the scheduler.")
    expect(original.reload.pending_response).to be_present
    expect(interview.reload.revision).to eq(1)
  end

  it "rejects malformed or foreign retry identities and expired review state" do
    other = Interviews::CreateFixtureService.call(user: create(:user)).value
    expect(Interviews::SubmitTurnService.call(**retry_input(retry_operation_id: "invalid"))).not_to be_success
    expect(Interviews::SubmitTurnService.call(**retry_input(interview: other, question_id: other.questions.first.id,
      expected_revision: other.revision))).not_to be_success
    interview.update!(expires_at: 1.second.ago)
    expect(Interviews::SubmitTurnService.call(**retry_input)).not_to be_success
    expect(interview.messages.answer.last.content).to eq("I repaired the scheduler.")
  end

  it "authorizes recorded retry capture only for this review and binds transcription and submission to it" do
    storage = instance_double(Interviews::MediaStorage, upload_url: "https://storage.example.test/upload")
    metadata = { interview: interview.reload, question_id: question.id, expected_revision: interview.revision,
      content_type: "audio/webm", byte_size: 100, checksum: "a" * 22 + "==", storage: storage }
    expect(Interviews::ReserveRecordingService.call(**metadata)).not_to be_success
    expect(Interviews::ReserveRecordingService.call(**metadata, retry_operation_id: SecureRandom.uuid)).not_to be_success
    upload = Interviews::ReserveRecordingService.call(**metadata, retry_operation_id: original.id)
    expect(upload).to be_success
    recording = InterviewSessionMedia.find_by!(interview_session: interview, id: upload.value[:media_id])
    expect(recording.metadata).to include("retry_operation_id" => original.id)
    recording.update!(status: "ready")
    capture_args = { interview: interview, question_id: question.id, expected_revision: interview.revision,
      recording_id: recording.id }
    expect(Interviews::StartRecordedTranscriptionService.call(**capture_args, retry_operation_id: original.id)).to be_success
    unscoped = ready_interview_recording(interview)
    expect(Interviews::StartRecordedTranscriptionService.call(**capture_args.merge(recording_id: unscoped.id),
      retry_operation_id: original.id)).not_to be_success
    expect(Interviews::SubmitTurnService.call(**retry_input(recording_id: unscoped.id,
      transcription_mode: "browser"))).not_to be_success
  end

  context "with a real interview's streaming transcription" do
    let(:interview) { Interviews::CreateFixtureService.call(user: create(:user), execution_mode: "real").value }

    it "requires the exact review identity and a still-current revision for the capture grant" do
      args = { interview: interview.reload, question_id: question.id, expected_revision: interview.revision }
      expect(Interviews::AuthorizeTranscriptionService.call(**args)).not_to be_success
      expect(Interviews::AuthorizeTranscriptionService.call(**args, retry_operation_id: SecureRandom.uuid)).not_to be_success
      expect(Interviews::AuthorizeTranscriptionService.call(**args, retry_operation_id: original.id)).to be_success
      expect(Interviews::AuthorizeTranscriptionService.call(**args.merge(expected_revision: 0), retry_operation_id: original.id)).not_to be_success
    end
  end
end
