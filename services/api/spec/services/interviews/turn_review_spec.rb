# Exercises saved per-answer coaching and explicit progression through the owned turn interface.
require "rails_helper"

RSpec.describe "Interview turn review" do
  let(:interview) { Interviews::CreateFixtureService.call(user: create(:user), question_count: 2).value }
  let(:question) { interview.questions.first }
  let(:operation) do
    turn = Interviews::SubmitTurnService.call(interview: interview, question_id: question.id,
      recording_id: ready_interview_recording(interview).id, expected_revision: interview.revision,
      submission_key: SecureRandom.uuid).value
    turn.update!(status: "running", claim_generation: 1, attempt_id: SecureRandom.uuid,
      lease_expires_at: 30.seconds.from_now, execution_deadline: 2.minutes.from_now)
    turn
  end
  let(:coaching) do
    { "strengths" => [ "You described your own action." ], "improvements" => [ "Explain the result." ],
      "example_answer" => "I repaired the scheduler and [add the true result]." }
  end
  let(:input) do
    { operation: operation, attempt_id: operation.attempt_id, claim_generation: operation.claim_generation,
      transcript: "I repaired our scheduler.", decision: "continue", reply: "What changed after that?",
      acknowledgement: "You repaired the scheduler.", coaching: coaching }
  end

  it "keeps turn-based coaching and continuation away from live interviews" do
    live = ready_live_interview(create(:user, summary: "I maintain laboratory instruments."))
    before = live.attributes.slice("status", "revision", "current_question_position")
    continuation = Interviews::ContinueTurnService.call(interview: live, operation_id: SecureRandom.uuid,
      expected_revision: live.revision)
    expect(continuation.errors).to eq([ "This is a live interview" ])
    expect(Interviews::TurnReview.current(live)).to be_nil
    expect(live.reload.attributes.slice("status", "revision", "current_question_position")).to eq(before)
    expect(live.messages).to be_empty
    expect(live.operations.turn).to be_empty
  end

  it "saves answer coaching without publishing or speaking the proposed follow-up" do
    expect { expect(Interviews::AcceptTurnService.call(**input)).to be_success }
      .not_to change { interview.operations.speech.count }
    expect(interview.messages.order(:position).pluck(:kind)).to eq(%w[opening answer])
    expect(interview.messages.answer.last.coaching).to eq(coaching)
    expect(interview.reload).to have_attributes(status: "active", current_question_position: 0, revision: 1)
    expect(question.reload.accepted_answer_count).to eq(1)
    review = Interviews::TurnReview.current(interview)
    expect(review).to include(operation_id: operation.id, answer_message_id: interview.messages.answer.last.id,
      prompt_message_id: interview.messages.opening.first.id, coaching: coaching)
  end

  it "continues the accepted prompt once and preserves its factual acknowledgement" do
    expect(Interviews::AcceptTurnService.call(**input)).to be_success
    args = { interview: interview.reload, operation_id: operation.id, expected_revision: interview.revision }
    result = Interviews::ContinueTurnService.call(**args)
    expect(result).to be_success
    expect(interview.messages.order(:position).pluck(:kind)).to eq(%w[opening answer follow_up])
    response = interview.messages.follow_up.last
    expect(response).to have_attributes(content: input[:reply], acknowledgement: input[:acknowledgement])
    expect(Interviews::TurnReview.current(interview.reload)).to be_nil
    expect(Interviews::ContinueTurnService.call(**args)).to be_success
    expect(interview.messages.follow_up.count).to eq(1)
    expect(question.reload.accepted_answer_count).to eq(1)
  end

  it "holds the final answer for coaching review before completing" do
    interview.questions.where.not(id: question.id).delete_all
    expect(Interviews::AcceptTurnService.call(**input.merge(decision: "advance", reply: nil))).to be_success
    expect(interview.reload.status).to eq("active")
    expect(interview.messages.closing).to be_empty
    expect(Interviews::ContinueTurnService.call(interview: interview, operation_id: operation.id,
      expected_revision: interview.revision)).to be_success
    expect(interview.reload.status).to eq("completed")
    expect(interview.messages.closing.count).to eq(1)
  end

  it "rejects another submitted answer and skipping while feedback is awaiting Continue" do
    expect(Interviews::AcceptTurnService.call(**input)).to be_success
    args = { interview: interview.reload, question_id: question.id, expected_revision: interview.revision,
      submission_key: SecureRandom.uuid }
    expect(Interviews::SubmitTurnService.call(**args, transcription_mode: "typed", candidate_transcript: "Another answer")).not_to be_success
    expect(Interviews::SkipQuestionService.call(**args)).not_to be_success
    expect(interview.reload.revision).to eq(1)
  end

  it "rejects malformed coaching and stale continuation without altering saved state" do
    expect(Interviews::AcceptTurnService.call(**input.merge(coaching: coaching.merge("strengths" => [])))).not_to be_success
    expect(interview.messages.answer).to be_empty
    expect(Interviews::AcceptTurnService.call(**input)).to be_success
    expect(Interviews::ContinueTurnService.call(interview: interview.reload, operation_id: operation.id,
      expected_revision: 0)).not_to be_success
    expect(Interviews::TurnReview.current(interview)).to be_present
    expect(interview.messages.follow_up).to be_empty
  end

  it "replays coached acceptance without duplicates and rejects changed coaching" do
    first = Interviews::AcceptTurnService.call(**input)
    expect(first).to be_success
    expect(Interviews::AcceptTurnService.call(**input).value).to eq(first.value)
    expect(interview.messages.answer.count).to eq(1)
    expect(Interviews::AcceptTurnService.call(**input.merge(coaching: coaching.merge("example_answer" => "Different example")))).not_to be_success
    expect(interview.messages.answer.last.coaching).to eq(coaching)
  end

  it "holds capped answers for review and then advances to the saved core question" do
    question.update!(accepted_answer_count: interview.answer_cap - 1)
    expect(Interviews::AcceptTurnService.call(**input)).to be_success
    expect(interview.reload.current_question_position).to eq(0)
    expect(Interviews::ContinueTurnService.call(interview: interview, operation_id: operation.id,
      expected_revision: interview.revision)).to be_success
    expect(interview.reload.current_question_position).to eq(1)
    expect(interview.messages.order(:position).last).to have_attributes(kind: "opening", content: interview.questions.last.content)
    expect(interview.messages.follow_up).to be_empty
  end

  it "preserves the review when saving the response fails" do
    expect(Interviews::AcceptTurnService.call(**input)).to be_success
    allow_any_instance_of(InterviewSessionOperation).to receive(:save!).and_wrap_original do |save, *args|
      if save.receiver.speech?
        save.receiver.errors.add(:base, "injected speech failure")
        raise ActiveRecord::RecordInvalid, save.receiver
      end
      save.call(*args)
    end
    expect(Interviews::ContinueTurnService.call(interview: interview.reload, operation_id: operation.id,
      expected_revision: interview.revision)).not_to be_success
    expect(interview.reload.revision).to eq(1)
    expect(operation.reload.continued_at).to be_nil
    expect(Interviews::TurnReview.current(interview)).to be_present
    expect(interview.messages.follow_up).to be_empty
  end

  it "cannot continue someone else's review or one whose text expired" do
    expect(Interviews::AcceptTurnService.call(**input)).to be_success
    other = Interviews::CreateFixtureService.call(user: create(:user)).value
    expect(Interviews::ContinueTurnService.call(interview: other, operation_id: operation.id,
      expected_revision: other.revision)).not_to be_success
    interview.update!(expires_at: 1.second.ago)
    expect(Interviews::TurnReview.current(interview)).to be_nil
    expect(Interviews::ContinueTurnService.call(interview: interview, operation_id: operation.id,
      expected_revision: interview.revision)).not_to be_success
    expect(interview.messages.follow_up).to be_empty
  end

  it "purges retained coaching and proposed response when session text expires" do
    expect(Interviews::AcceptTurnService.call(**input)).to be_success
    interview.update!(expires_at: 1.second.ago)
    storage = instance_double(Interviews::MediaStorage, delete: nil)
    expect(Interviews::CleanupService.call(storage: storage)).to be_success
    expect(interview.messages.answer.last.coaching).to eq({})
    expect(operation.reload.pending_response).to eq({})
  end
end
