# Exercises chat admission and execution through persisted public operations, never providers.
require "rails_helper"

RSpec.describe "Chat streamed turns" do
  let(:user) { create(:user) }
  let(:chat) { user.chat_conversations.create! }
  before { allow(AiExecutions::NudgeService).to receive(:call).and_return(ServiceResult.new(success: true, value: :accepted, errors: [])) }

  it "admits an owned message once and commits durable shared-runner delivery" do
    query = 'mutation($id: ID!) { sendChatMessage(input: {conversationId:$id, message:"Help with interviews", idempotencyKey:"first"}) { operation { id status message } errors } }'
    first = execute_graphql(query, user: user, variables: { id: chat.id })
    expect(first["errors"]).to be_nil
    payload = first.dig("data", "sendChatMessage")
    expect(payload["errors"]).to eq([])
    expect(payload.dig("operation", "status")).to eq("pending")
    repeat = execute_graphql(query, user: user, variables: { id: chat.id })
    expect(repeat.dig("data", "sendChatMessage", "operation", "id")).to eq(payload.dig("operation", "id"))
    expect(chat.reload.messages).to be_empty
    operation = ChatOperation.find(payload.dig("operation", "id"))
    expect(operation.delivery_job_id).to be_present
    expect(operation.ai_task.task_type).to eq("chat_reply")
    expect(user.ai_tasks.general_ai.count).to eq(1)
  end
  def start(text = "Career question", key = SecureRandom.uuid)
    Chat::StartMessageService.call(conversation: chat, message: text, idempotency_key: key).value
  end

  def claim(operation)
    Chat::ClaimOperationService.call(operation: operation).value
  end

  def identity(saved)
    saved.slice(:attempt_id, :claim_generation)
  end

  it "rejects excessive text and other owners before admission" do
    result = Chat::StartMessageService.call(conversation: chat, message: "a" * 10_001, idempotency_key: "large")
    expect(result).not_to be_success
    expect(user.ai_tasks).to be_empty
    query = 'mutation($id: ID!) { sendChatMessage(input: {conversationId:$id,message:"Question",idempotencyKey:"other"}) { errors } }'
    expect(execute_graphql(query, user: create(:user), variables: { id: chat.id })["errors"].first["message"]).to eq("Record not found")
    expect(execute_graphql(query, user: nil, variables: { id: chat.id })["errors"].first["message"]).to eq("Authentication required")
  end

  it "serializes messages and refuses conflicting idempotency identities" do
    operation = start("First", "same")
    expect(Chat::StartMessageService.call(conversation: chat, message: "Different", idempotency_key: "same").errors).to include("Submission identity conflicts")
    expect(Chat::StartMessageService.call(conversation: chat, message: "Second", idempotency_key: "other").errors).to include("Wait for the current reply to finish")
    expect(chat.operations.count).to eq(1)
    expect(operation.ai_task).to be_queued
  end

  it "uses canonical owned history, a durable lease and general admission" do
    operation = start
    saved = claim(operation)
    expect(saved.fetch(:payload).slice(:conversation_id, :user_id, :expected_position)).to eq(conversation_id: chat.id, user_id: user.id, expected_position: 0)
    expect(saved.keys).to match_array(%i[operation_id attempt_id claim_generation lease_expires_at execution_deadline payload])
    expect(saved.fetch(:payload).keys).to match_array(%i[version conversation_id user_id expected_position summary_base_version summary_through_position summary_plan max_input_characters summarize_every_user_messages])
    expect(saved.to_json).not_to include(operation.message)
    expect(operation.reload.recovery_job_id).to be_present
    expect(operation.execution_attempts.count).to eq(1)
    expect(operation.ai_task.ai_usage_attempts.find_by(attempt_id: saved[:attempt_id])).to be_incomplete
    expect(Chat::ClaimOperationService.call(operation: operation)).not_to be_success
    expect(AiExecutions::RenewClaimService.call(operation: operation, **identity(saved))).to be_success
    expect(AiExecutions::Features.operation("chat", operation.id)).to eq(operation)
    expect(AiExecutions::Features.state("chat", operation.id)[:delivered]).to be(true)
  end

  it "accepts one screened pair, replays exactly and excludes provisional messages" do
    operation = start
    saved = claim(operation)
    args = { operation: operation, **identity(saved), reply: "Practise concise examples.", screened_message_sha256: Digest::SHA256.hexdigest(operation.message) }
    expect(Chat::AcceptReplyService.call(**args)).to be_success
    expect(chat.reload.messages.pluck(:role, :content)).to eq([["user", "Career question"], ["assistant", "Practise concise examples."]])
    expect(chat.messages.first.screened_sha256).to eq(args[:screened_message_sha256])
    expect(Chat::AcceptReplyService.call(**args)).to be_success
    expect(Chat::AcceptReplyService.call(**args.merge(reply: "Changed"))).not_to be_success
    expect(chat.messages.count).to eq(2)
    expect(operation.ai_task.reload).to be_completed
    subsequent = start("Next question")
    expect(claim(subsequent).dig(:payload, :expected_position)).to eq(2)
    expect(subsequent.ai_task.input).to eq("operation_id" => subsequent.id)
  end

  it "rejects unapproved historical user messages instead of treating arbitrary saved text as trusted" do
    chat.messages.create!(role: "user", position: 1, content: "Unchecked")
    operation = start
    expect(Chat::ClaimOperationService.call(operation: operation)).not_to be_success
    expect(operation.reload.failure_code).to eq("screening_unavailable")
  end

  it "keeps blocked text out of history and retries the same logical task explicitly" do
    operation = start
    saved = claim(operation)
    expect(AiExecutions::FailOperationService.call(operation: operation, **identity(saved), code: "screening_blocked", retryable: true)).to be_success
    expect(operation.reload).to be_failed
    expect(chat.messages).to be_empty
    expect(Chat::RetryOperationService.call(operation: operation)).to be_success
    next_saved = claim(operation)
    expect(next_saved[:claim_generation]).to eq(saved[:claim_generation] + 1)
    stale = Chat::AcceptReplyService.call(operation: operation, **identity(saved), reply: "Stale", screened_message_sha256: Digest::SHA256.hexdigest(operation.message))
    expect(stale).not_to be_success
    expect(user.ai_tasks.count).to eq(1)
  end

  it "recovers an expired exact lease once while stale watchdogs cannot change current work" do
    operation = start
    saved = claim(operation)
    expected_at = operation.reload.lease_expires_at
    job_id = operation.recovery_job_id
    travel_to(expected_at + 1.second) do
      expect(AiExecutions::RecoverOperationService.call(operation: operation, **{ attempt_id: saved[:attempt_id], generation: saved[:claim_generation], expected_at: expected_at.iso8601(6), job_id: job_id })).to be_success
      expect(operation.reload).to be_pending
      expect(operation.retry_at).to be > Time.current
    end
    travel_to(operation.retry_at + 1.second) do
      next_saved = claim(operation)
      AiExecutions::RecoverOperationService.call(operation: operation, attempt_id: saved[:attempt_id], generation: saved[:claim_generation], expected_at: expected_at.iso8601(6), job_id: job_id)
      expect(operation.reload).to be_running
      expect(operation.attempt_id).to eq(next_saved[:attempt_id])
    end
  end

  it "registers unknown provider calls before dispatch and bills final or stale usage exactly once" do
    operation = start
    saved = claim(operation)
    observation_id = SecureRandom.uuid
    labels = { observation_id: observation_id, stage: "reply", provider: "openai", model: "gpt-6-luna" }
    expect(Chat::StartProviderAttemptService.call(operation: operation, **identity(saved), **labels)).to be_success
    expect(Chat::StartProviderAttemptService.call(operation: operation, **identity(saved), **labels)).to be_success
    report = operation.ai_task.ai_usage_attempts.find_by!(attempt_id: observation_id)
    expect(report).to be_incomplete
    AiExecutions::FailOperationService.call(operation: operation, **identity(saved), code: "execution_failed", retryable: false)
    usage = [ { "input_tokens" => 20, "cached_input_tokens" => 4, "cache_write_tokens" => 10, "output_tokens" => 8, "cost_microdollars" => 7 } ]
    args = { operation: operation, attempt_id: saved[:attempt_id], observation_id: observation_id, usage: usage }
    expect(Chat::RecordUsageService.call(**args)).to be_success
    expect(Chat::RecordUsageService.call(**args)).to be_success
    expect(operation.ai_task.reload.cost_microdollars).to eq(7)
    expect(report.reload.usage_entries.sole).to have_attributes(cached_input_tokens: 4, cache_write_tokens: 10, cost_microdollars: 7)
    expect(Chat::RecordUsageService.call(**args.merge(usage: [{ "cost_microdollars" => 99 }]))).not_to be_success
    expect(Chat::RecordUsageService.call(operation: operation, attempt_id: saved[:attempt_id], usage: [], incomplete: false)).to be_success
    expect(operation.ai_task.ai_usage_attempts.where(incomplete: true)).to be_empty
  end

  it "refuses a new message once today's spend reaches the daily cap" do
    create(:ai_task, user: user, status: "completed", cost_microdollars: TRIAL_DAILY_AI_SPEND_CAP_MICRODOLLARS)
    result = Chat::StartMessageService.call(conversation: chat, message: "Question", idempotency_key: "budget")
    expect(result.errors).to eq([ AiUsage::CheckAiTaskAllowanceService::DAILY_LIMIT_MESSAGE ])
    expect(chat.operations).to be_empty
  end

  it "records plan_ended, not the generic limit code, when the trial ends before a queued reply is claimed" do
    operation = start
    user.update!(trial_ends_at: 1.minute.ago)
    expect(Chat::ClaimOperationService.call(operation: operation)).not_to be_success
    expect(operation.reload).to have_attributes(status: "failed", failure_code: "plan_ended")
    expect(operation.ai_task.reload.error_message).to eq("plan_ended")
  end

  it "records ai_usage_limit_reached when the daily cap stops a queued reply" do
    operation = start
    create(:ai_task, user: user, status: "completed", cost_microdollars: TRIAL_DAILY_AI_SPEND_CAP_MICRODOLLARS)
    expect(Chat::ClaimOperationService.call(operation: operation)).not_to be_success
    expect(operation.reload).to have_attributes(status: "failed", failure_code: "ai_usage_limit_reached")
  end

  it "checks ownership for explicit retry and exposes saved progress with precise ordering" do
    operation = start
    saved = claim(operation)
    AiExecutions::FailOperationService.call(operation: operation, **identity(saved), code: "execution_failed", retryable: false)
    query = 'mutation($id: ID!) { retryChatMessage(input: {operationId:$id}) { operation { id status updatedAt } errors } }'
    expect(execute_graphql(query, user: create(:user), variables: { id: operation.id })["errors"].first["message"]).to eq("Record not found")
    owned = execute_graphql(query, user: user, variables: { id: operation.id }).dig("data", "retryChatMessage")
    expect(owned["errors"]).to eq([])
    expect(owned.dig("operation", "status")).to eq("pending")
    expect(owned.dig("operation", "updatedAt")).to match(/\.\d{6}Z\z/)
  end

  it "ignores obsolete dispatcher fences and surfaces exhausted current dispatch" do
    operation = start
    expect(Chat::StopDeliveryService.call(operation: operation, delivery_job_id: "old")).to be_success
    expect(operation.reload).to be_pending
    expect(Chat::StopDeliveryService.call(operation: operation, delivery_job_id: operation.delivery_job_id)).to be_success
    expect(operation.reload).to be_failed
    expect(operation.failure_code).to eq("dependency_unavailable")
    expect(operation.ai_task.reload).to be_failed
  end

  it "rejects oversized canonical context before creating a provider attempt or unbounded claim response" do
    text = "🙂" * 60001
    chat.messages.create!(role: "user", position: 1, content: text, screened_sha256: Digest::SHA256.hexdigest(text))
    chat.messages.create!(role: "assistant", position: 2, content: text)
    operation = start
    result = Chat::ClaimOperationService.call(operation: operation)
    expect(result).not_to be_success
    expect(operation.reload.failure_code).to eq("context_limit")
    expect(operation.execution_attempts).to be_empty
  end

  it "persists exact library approvals on acceptance and cannot approve later edits or another owner" do
    skill = create(:skill, user: user, name: "Ruby", screened_fields: [])
    changed = create(:skill, user: user, name: "Python", screened_fields: [])
    other = create(:skill, user: create(:user), name: "Ruby", screened_fields: [])
    operation = start
    saved = claim(operation)
    report = ->(record, value) { { "record_type" => "skill", "record_id" => record.id,
      "fields" => ["name"], "fingerprints" => { "name" => Digest::SHA256.hexdigest(JSON.generate(value)) } } }
    reports = [report.call(skill, "Ruby"), report.call(changed, "Python"), report.call(other, "Ruby")]
    changed.update!(name: "Edited")
    args = { operation: operation, **identity(saved), reply: "Saved skills reviewed.",
      screened_message_sha256: Digest::SHA256.hexdigest(operation.message), record_screening: reports }
    expect(Chat::AcceptReplyService.call(**args)).to be_success
    expect(skill.reload.screened_fields).to eq(["name"])
    expect(changed.reload.screened_fields).to eq([])
    expect(other.reload.screened_fields).to eq([])
    expect(Chat::AcceptReplyService.call(**args)).to be_success
    expect(Chat::AcceptReplyService.call(**args.merge(record_screening: reports.reverse))).not_to be_success
  end

  it "persists record_screening approvals through the shared recorder and keeps retries idempotent" do
    skill = create(:skill, user: user, name: "Ruby", screened_fields: [])
    changed = create(:skill, user: user, name: "Python", screened_fields: [])
    other = create(:skill, user: create(:user), name: "Ruby", screened_fields: [])
    operation = start
    saved = claim(operation)
    receipt = ->(record, value) { { "record_type" => "skill", "record_id" => record.id, "revision" => {},
      "fingerprints" => { "name" => Digest::SHA256.hexdigest(JSON.generate(value)) } } }
    receipts = [receipt.call(skill, "Ruby"), receipt.call(changed, "Python"), receipt.call(other, "Ruby")]
    changed.update!(name: "Edited")
    args = { operation: operation, **identity(saved), reply: "Saved skills reviewed.",
      screened_message_sha256: Digest::SHA256.hexdigest(operation.message), record_screening: receipts }
    expect(Chat::AcceptReplyService.call(**args)).to be_success
    expect(skill.reload.screened_fields).to eq(["name"])
    expect(changed.reload.screened_fields).to eq([])
    expect(other.reload.screened_fields).to eq([])
    expect(Chat::AcceptReplyService.call(**args)).to be_success
    expect(Chat::AcceptReplyService.call(**args.merge(record_screening: receipts.reverse))).not_to be_success

  end

  it "rejects malformed or unbounded record_screening lists without saving anything" do
    skill = create(:skill, user: user, name: "Ruby", screened_fields: [])
    operation = start
    saved = claim(operation)
    receipt = { "record_type" => "skill", "record_id" => skill.id,
      "fingerprints" => { "name" => Digest::SHA256.hexdigest(JSON.generate("Ruby")) } }
    args = { operation: operation, **identity(saved), reply: "Reviewed.",
      screened_message_sha256: Digest::SHA256.hexdigest(operation.message) }
    expect(Chat::AcceptReplyService.call(**args.merge(record_screening: [receipt] * 501))).not_to be_success
    many = receipt.merge("fingerprints" => (1..17).to_h { |n| [ "field#{n}", "a" * 64 ] })
    expect(Chat::AcceptReplyService.call(**args.merge(record_screening: [many]))).not_to be_success
    expect(Chat::AcceptReplyService.call(**args.merge(record_screening: [receipt.merge("revision" => "1")]))).not_to be_success
    expect(Chat::AcceptReplyService.call(**args.merge(record_screening: "nope"))).not_to be_success
    expect(skill.reload.screened_fields).to eq([])
    expect(chat.messages).to be_empty
  end

  it "does not save library approvals for stale claims or unbounded receipt lists" do
    skill = create(:skill, user: user, name: "Ruby", screened_fields: [])
    operation = start
    saved = claim(operation)
    report = { "record_type" => "skill", "record_id" => skill.id, "fields" => ["name"],
      "fingerprints" => { "name" => Digest::SHA256.hexdigest(JSON.generate("Ruby")) } }
    args = { operation: operation, **identity(saved), reply: "Reviewed.",
      screened_message_sha256: Digest::SHA256.hexdigest(operation.message), record_screening: [report] }
    expect(Chat::AcceptReplyService.call(**args.merge(record_screening: [report] * 501))).not_to be_success
    expect(Chat::AcceptReplyService.call(**args.merge(attempt_id: SecureRandom.uuid))).not_to be_success
    expect(skill.reload.screened_fields).to eq([])
    expect(chat.messages).to be_empty
  end

  it "persists only current owned active job labels after the exact chat claim is accepted" do
    job = create(:job, user: user, title: "Engineer", company: "Acme", screened_fields: [])
    changed = create(:job, user: user, title: "Original", screened_fields: [])
    foreign = create(:job, title: "Private", screened_fields: [])
    archived = create(:job, user: user, title: "Archived", archived_at: Time.current, screened_fields: [])
    receipt = ->(record) { { "record_type" => "job", "record_id" => record.id,
      "fingerprints" => %w[title company].to_h { |field| [ field, Screening::RecordApprovalsService.field_fingerprint(record[field]) ] } } }
    reports = [ job, changed, foreign, archived ].map { |record| receipt.call(record) }
    changed.update!(title: "Edited", company: "Edited company")
    operation = start
    saved = claim(operation)
    args = { operation: operation, **identity(saved), reply: "Your saved jobs.",
      screened_message_sha256: Digest::SHA256.hexdigest(operation.message), record_screening: reports }
    expect(Chat::AcceptReplyService.call(**args.merge(attempt_id: SecureRandom.uuid))).not_to be_success
    expect(job.reload.screened_fields).to eq([])
    expect(Chat::AcceptReplyService.call(**args)).to be_success
    expect(job.reload.screened_fields).to match_array(%w[title company])
    [ changed, foreign, archived ].each { |record| expect(record.reload.screened_fields).to eq([]) }
    expect(Chat::AcceptReplyService.call(**args)).to be_success
  end
end
