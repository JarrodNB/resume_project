# Exercises diagnostic-driver continuation through the real saved coaching review seam.
require "rails_helper"
require_relative "../../script/interview_check_review"

RSpec.describe InterviewCheckReview do
  let(:interview) { Interviews::CreateFixtureService.call(user: create(:user)).value }
  let(:question) { interview.questions.first }
  let(:decision) { "continue" }

  def accept_answer
    operation = Interviews::SubmitTurnService.call(interview: interview, question_id: question.id,
      recording_id: ready_interview_recording(interview).id, expected_revision: interview.revision,
      submission_key: SecureRandom.uuid).value
    operation.update!(status: "running", claim_generation: 1, attempt_id: SecureRandom.uuid,
      lease_expires_at: 30.seconds.from_now, execution_deadline: 2.minutes.from_now)
    result = Interviews::AcceptTurnService.call(operation: operation, attempt_id: operation.attempt_id,
      claim_generation: operation.claim_generation, transcript: "I repaired our scheduler.",
      decision: decision, reply: decision == "continue" ? "What changed after that?" : nil,
      coaching: { "strengths" => [ "You named your action." ], "improvements" => [ "Explain the result." ],
        "example_answer" => "I repaired our scheduler and [add the true result]." })
    expect(result).to be_success
    operation
  end

  it "continues a recovered saved review before a driver waits for dependent speech" do
    operation = accept_answer
    expect(interview.messages.follow_up.count).to eq(0)
    expect { described_class.continue_pending(InterviewSession.find(interview.id)) }
      .to change { interview.operations.speech.count }.by(1)
    expect(operation.reload.continued_at).to be_present
    expect(interview.messages.follow_up.pluck(:content)).to eq([ "What changed after that?" ])
    expect(interview.operations.speech.find_by(message: interview.messages.follow_up.last)).to be_present
  end

  it "does not duplicate dialogue or speech when the driver resumes after Continue" do
    accept_answer
    described_class.continue_pending(interview)
    before = [ interview.messages.count, interview.operations.speech.count, interview.reload.revision ]
    described_class.continue_pending(InterviewSession.find(interview.id))
    expect([ interview.messages.count, interview.operations.speech.count, interview.reload.revision ]).to eq(before)
  end

  it "leaves a session without a saved answer review unchanged" do
    before = [ interview.messages.count, interview.operations.count, interview.revision ]
    described_class.continue_pending(interview)
    expect([ interview.messages.count, interview.operations.count, interview.reload.revision ]).to eq(before)
  end

  it "stops on rejected continuation without discarding the saved answer" do
    operation = accept_answer
    interview.update!(expires_at: 1.second.ago)
    expect { described_class.continue_pending(interview) }.to raise_error(RuntimeError, /continuation rejected/)
    expect(operation.reload.continued_at).to be_nil
    expect(interview.messages.answer.pluck(:content)).to eq([ "I repaired our scheduler." ])
  end

  context "when the last answer advances" do
    let(:decision) { "advance" }

    it "completes after the saved review instead of attempting another answer" do
      operation = accept_answer
      expect(interview.reload).to be_active
      expect { described_class.continue_pending(interview) }
        .not_to change { interview.operations.speech.count }
      expect(interview).to be_completed
      expect(operation.reload.continued_at).to be_present
      expect(interview.messages.closing.count).to eq(1)
    end
  end
end
