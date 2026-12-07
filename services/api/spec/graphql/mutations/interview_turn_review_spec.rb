# Exercises public review visibility and owner-authorized, replay-safe continuation.
require "rails_helper"

RSpec.describe "Interview turn review GraphQL" do
  let(:user) { create(:user) }
  let(:interview) { Interviews::CreateFixtureService.call(user: user).value }
  let(:operation) do
    turn = Interviews::SubmitTurnService.call(interview: interview, question_id: interview.questions.first.id,
      transcription_mode: "typed", candidate_transcript: "I fixed a scheduler.", expected_revision: 0,
      submission_key: SecureRandom.uuid).value
    turn.update!(status: "running", claim_generation: 1, attempt_id: SecureRandom.uuid,
      lease_expires_at: 30.seconds.from_now, execution_deadline: 2.minutes.from_now)
    turn
  end
  let(:coaching) { { "strengths" => [ "Specific action." ], "improvements" => [ "Add the outcome." ], "example_answer" => "I fixed the scheduler and [add the true outcome]." } }
  let(:mutation) do
    'mutation($id: ID!, $operation: ID!, $revision: Int!) { continueInterview(input: {interviewId: $id, operationId: $operation, expectedRevision: $revision}) { interview { id status revision review { operationId } } errors } }'
  end
  before do
    expect(Interviews::AcceptTurnService.call(operation: operation, attempt_id: operation.attempt_id,
      claim_generation: operation.claim_generation, transcript: "I fixed a scheduler.", decision: "advance", coaching: coaching)).to be_success
  end

  it "restores saved coaching without publishing private pending interviewer output" do
    result = execute_graphql('query($id: ID!) { interviewSession(id: $id) { review { operationId answerMessageId promptMessageId coaching } messages { kind coaching } } }',
      user: user, variables: { id: interview.id })
    expect(result["errors"]).to be_nil
    expect(result.dig("data", "interviewSession", "review")).to include("operationId" => operation.id, "coaching" => coaching)
    expect(result.dig("data", "interviewSession", "messages").map { |message| message["kind"] }).to eq(%w[opening answer])
  end

  it "continues exactly once through the owned mutation" do
    variables = { id: interview.id, operation: operation.id, revision: interview.reload.revision }
    2.times do
      result = execute_graphql(mutation, user: user, variables: variables)
      expect(result["errors"]).to be_nil
      expect(result.dig("data", "continueInterview", "errors")).to eq([])
      expect(result.dig("data", "continueInterview", "interview", "status")).to eq("completed")
    end
    expect(interview.messages.closing.count).to eq(1)
  end

  it "rejects someone else's interview, anonymous access and a malformed operation identity" do
    variables = { id: interview.id, operation: operation.id, revision: interview.reload.revision }
    expect(execute_graphql(mutation, user: create(:user), variables: variables)["errors"]).to be_present
    expect(execute_graphql(mutation, user: nil, variables: variables)["errors"]).to be_present
    malformed = execute_graphql(mutation, user: user, variables: variables.merge(operation: "invalid"))
    expect(malformed.dig("data", "continueInterview", "errors")).to include("Invalid continuation")
    expect(interview.messages.closing).to be_empty
  end

  it "reserves an owned replacement through the existing submission mutation" do
    retry_mutation = 'mutation($id: ID!, $question: ID!, $review: ID!, $revision: Int!, $key: String!) { submitInterviewTurn(input: {interviewId: $id, questionId: $question, retryOperationId: $review, expectedRevision: $revision, submissionKey: $key, transcriptionMode: "typed", candidateTranscript: "I repaired the scheduler and measured the result."}) { interview { review { operationId } operations { id messageId status } } errors } }'
    variables = { id: interview.id, question: interview.questions.first.id, review: operation.id,
      revision: interview.reload.revision, key: SecureRandom.uuid }
    result = execute_graphql(retry_mutation, user: user, variables: variables)
    expect(result["errors"]).to be_nil
    expect(result.dig("data", "submitInterviewTurn", "errors")).to eq([])
    pending = interview.operations.turn.pending.sole
    expect(pending.message_id).to eq(interview.messages.answer.sole.id)
    expect(result.dig("data", "submitInterviewTurn", "interview", "review", "operationId")).to eq(operation.id)
    expect(execute_graphql(retry_mutation, user: create(:user), variables: variables)["errors"]).to be_present
    expect(execute_graphql(retry_mutation, user: nil, variables: variables)["errors"]).to be_present
  end
end
