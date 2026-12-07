# Separate committed database connections exercise simultaneous Continue requests.
require "rails_helper"

RSpec.describe "Interview coaching review concurrency" do
  self.use_transactional_tests = false

  before do
    @user = create(:user, email: "turn-review-#{SecureRandom.uuid}@example.com")
    @interview = Interviews::CreateFixtureService.call(user: @user).value
    @question = @interview.questions.first
    @operation = Interviews::SubmitTurnService.call(interview: @interview, question_id: @question.id,
      transcription_mode: "typed", candidate_transcript: "I repaired our scheduler.", expected_revision: 0,
      submission_key: SecureRandom.uuid).value
    @operation.update!(status: "running", claim_generation: 1, attempt_id: SecureRandom.uuid,
      lease_expires_at: 30.seconds.from_now, execution_deadline: 2.minutes.from_now)
    coaching = { "strengths" => [ "Specific action." ], "improvements" => [ "Explain the outcome." ], "example_answer" => "I repaired the scheduler and [add the true result]." }
    expect(Interviews::AcceptTurnService.call(operation: @operation, attempt_id: @operation.attempt_id,
      claim_generation: 1, transcript: "I repaired our scheduler.", decision: "continue",
      reply: "What changed?", coaching: coaching)).to be_success
  end

  after do
    media = InterviewSessionMedia.where(interview_session: @interview).pluck(:id)
    @user&.destroy!
    InterviewSessionMedia.where(id: media).delete_all
  end

  it "publishes a single follow-up and speech operation when tabs continue together" do
    ready, start = Queue.new, Queue.new
    threads = 2.times.map do
      Thread.new do
        ActiveRecord::Base.connection_pool.with_connection do |connection|
          ready << connection.select_value("SELECT pg_backend_pid()")
          start.pop
          Interviews::ContinueTurnService.call(interview: InterviewSession.find(@interview.id),
            operation_id: @operation.id, expected_revision: 1)
        end
      end
    end
    expect(2.times.map { Timeout.timeout(10) { ready.pop } }.uniq.size).to eq(2)
    2.times { start << true }
    expect(Timeout.timeout(20) { threads.map(&:value) }).to all(be_success)
    expect(@interview.reload.revision).to eq(2)
    expect(@interview.messages.follow_up.count).to eq(1)
    expect(@interview.operations.speech.where(message: @interview.messages.follow_up.last).count).to eq(1)
    expect(@question.reload.accepted_answer_count).to eq(1)
  ensure
    2.times { start << true } if start
    threads&.each(&:join)
  end
end
