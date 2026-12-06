# Real committed connections verify that retry and Continue cannot race into duplicate progress.
require "rails_helper"

RSpec.describe "Interview answer replacement concurrency" do
  self.use_transactional_tests = false

  before do
    @user = create(:user, email: "answer-retry-#{SecureRandom.uuid}@example.test")
    @interview = Interviews::CreateFixtureService.call(user: @user).value
    @question = @interview.questions.first
    @coaching = { "strengths" => [ "Specific action." ], "improvements" => [ "Add the result." ], "example_answer" => "I repaired the scheduler and [add the result]." }
    @original = Interviews::SubmitTurnService.call(interview: @interview, question_id: @question.id,
      transcription_mode: "typed", candidate_transcript: "I repaired the scheduler.", expected_revision: 0,
      submission_key: SecureRandom.uuid).value
    claim(@original)
    expect(accept(@original, @original.candidate_transcript)).to be_success
    @interview.reload
  end

  after do
    media = InterviewSessionMedia.where(interview_session: @interview).pluck(:id)
    @user&.destroy!
    InterviewSessionMedia.where(id: media).delete_all
  end

  def claim(operation)
    operation.update!(status: "running", claim_generation: 1, attempt_id: SecureRandom.uuid,
      lease_expires_at: 30.seconds.from_now, execution_deadline: 2.minutes.from_now)
  end

  def accept(operation, text)
    Interviews::AcceptTurnService.call(operation: operation, attempt_id: operation.attempt_id,
      claim_generation: operation.claim_generation, transcript: text, decision: "continue",
      reply: "What changed?", coaching: @coaching)
  end

  def submit
    Interviews::SubmitTurnService.call(interview: InterviewSession.find(@interview.id), question_id: @question.id,
      expected_revision: 1, retry_operation_id: @original.id, transcription_mode: "typed",
      candidate_transcript: "I repaired the scheduler and measured the result.", submission_key: SecureRandom.uuid)
  end

  def continue_original
    Interviews::ContinueTurnService.call(interview: InterviewSession.find(@interview.id),
      operation_id: @original.id, expected_revision: 1)
  end

  def race(*actions)
    ready, start = Queue.new, Queue.new
    threads = actions.map do |action|
      Thread.new do
        ActiveRecord::Base.connection_pool.with_connection do |connection|
          ready << connection.select_value("SELECT pg_backend_pid()")
          start.pop
          action.call
        end
      end
    end
    expect(actions.size.times.map { Timeout.timeout(10) { ready.pop } }.uniq.size).to eq(actions.size)
    actions.size.times { start << true }
    Timeout.timeout(20) { threads.map(&:value) }
  ensure
    actions.size.times { start << true } if start
    threads&.each(&:join)
  end

  it "admits either continuation or a new retry, never both" do
    results = race(-> { submit }, -> { continue_original })
    expect(results.count(&:success?)).to eq(1)
    expect(@interview.messages.answer.count).to eq(1)
    expect(@question.reload.accepted_answer_count).to eq(1)
    expect(@interview.operations.turn.pending.count + @interview.messages.follow_up.count).to eq(1)
  end

  it "preserves replacement review when Continue races its accepted result" do
    replacement = submit.value
    claim(replacement)
    speech_count = @interview.operations.speech.count
    results = race(-> { accept(replacement, replacement.candidate_transcript) }, -> { continue_original })
    expect(results.first).to be_success
    expect(results.last).not_to be_success
    expect(@interview.messages.answer.sole.content).to eq(replacement.candidate_transcript)
    expect(@interview.messages.follow_up).to be_empty
    expect(@interview.operations.speech.count).to eq(speech_count)
    expect(@question.reload.accepted_answer_count).to eq(1)
    expect(Interviews::TurnReview.current(@interview.reload)[:operation_id]).to eq(replacement.id)
  end

  it "reserves one replacement when separate tabs retry the same answer" do
    results = race(-> { submit }, -> { submit })
    expect(results.count(&:success?)).to eq(1)
    expect(@interview.operations.turn.pending.count).to eq(1)
    expect(@interview.messages.answer.sole.content).to eq("I repaired the scheduler.")
  end
end
