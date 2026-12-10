# Reserve a short-lived owned capture, without contacting or charging a provider.
# Terminal task changes record owner-visible outcomes in the same transaction.
require "digest"

module Interviews
  class AuthorizeTranscriptionService < ApplicationService
    MAX_CAPTURES_PER_PROMPT = 6

    def initialize(interview:, question_id:, expected_revision:, retry_operation_id: nil)
      @interview, @question_id, @revision = interview, question_id, expected_revision
      @retry_operation_id = retry_operation_id
    end

    # @return [ServiceResult<Hash>] one opaque, single-use streaming capability
    def call
      live = TurnBasedOnly.refusal(@interview)
      return live if live

      @interview.user.with_lock do
        @interview.lock!
        next failure("Interview is not active") unless @interview.active? && @interview.expires_at > Time.current && @interview.execution_mode == "real"
        next failure("Finish reviewing the previous answer first") unless TurnReview.capture_allowed?(@interview, @retry_operation_id)
        next failure("Interview revision is stale") unless @revision.is_a?(Integer) && @revision == @interview.revision
        question = @interview.questions.find_by(id: @question_id, position: @interview.current_question_position)
        next failure("Question is not current") unless question
        next failure("An answer is already processing") if @interview.operations.turn.where(status: %w[pending running]).exists?
        captures = InterviewTranscriptionCapture.where(interview_session: @interview)
        # A permission request can outlive a cancelled browser attempt. Replacing
        # an unredeemed capability spends nothing and fences its late callback.
        captures.where(status: "authorized").update_all(status: "failed", updated_at: Time.current)
        captures.where(status: %w[authorized streaming]).where("expires_at <= ?", Time.current).find_each do |capture|
          capture.update!(status: "failed", transcript: nil)
          AiTasks::UpdateTaskService.call(task: capture.ai_task, attributes: { status: "failed", completed_at: Time.current, error_message: "capture_expired" }) if capture.ai_task
        end
        next failure("A transcription is already active") if captures.where(status: %w[authorized streaming]).exists?
        active = InterviewTranscriptionCapture.joins(:interview_session)
          .where(interview_sessions: { user_id: @interview.user_id }, status: "streaming")
          .where("interview_transcription_captures.expires_at > ?", Time.current)
        next failure("Another transcription is already active") if active.exists?
        # The cap is per prompt: accepting an answer, skipping or continuing bumps the revision, so
        # earlier turns on the same question never use up the starts the current prompt needs.
        # A retry shares one fresh allowance with every retry of that same reviewed answer.
        if captures.where(question: question, expected_revision: @revision).count >= MAX_CAPTURES_PER_PROMPT
          next failure("This prompt reached its live transcription limit. Type your answer or use recorded transcription.")
        end
        root = @interview.operations.preparation.first&.ai_task
        allowance = AiUsage::CheckAiTaskAllowanceService.call(user: @interview.user, existing_task: root, interview: true)
        next allowance unless allowance.success?
        token = SecureRandom.urlsafe_base64(32)
        capture = captures.create!(question: question, expected_revision: @revision,
          token_digest: Digest::SHA256.hexdigest(token), observation_id: SecureRandom.uuid,
          expires_at: [ 150.seconds.from_now, @interview.expires_at ].min)
        success({ capture_id: capture.id, token: token })
      end
    end
  end
end
