# Applies a saved interviewer response once, after the owner finishes reading answer coaching.
# Duplicate requests return saved progress; stale tabs cannot continue a different review.
module Interviews
  class ContinueTurnService < ApplicationService
    def initialize(interview:, operation_id:, expected_revision:)
      @interview, @operation_id, @expected_revision = interview, operation_id, expected_revision
    end

    # @return [ServiceResult<InterviewSession>] current owned interview after progression
    def call
      live = TurnBasedOnly.refusal(@interview)
      return live if live
      return failure("Invalid continuation") unless @operation_id.is_a?(String) &&
        @operation_id.match?(/\A[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\z/) &&
        @expected_revision.is_a?(Integer) && @expected_revision >= 0

      @interview.user.with_lock(requires_new: true) do
        @interview.lock!
        questions = @interview.questions.order(:position).lock.to_a
        operation = @interview.operations.turn.lock.find_by(id: @operation_id)
        next failure("Interview unavailable or expired") if @interview.expires_at <= Time.current || @interview.content_purged_at || @interview.abandoned? || @interview.expired?
        next failure("Review is unavailable") unless operation&.accepted?
        next success(@interview) if operation.continued_at
        next failure("Interview is not active") unless @interview.active?
        next failure("Interview revision is stale") unless @interview.revision == @expected_revision
        next failure("Review is not current") unless TurnReview.pending_operation(@interview)&.id == operation.id && operation.pending_response.present?
        next failure("An answer is already processing") if @interview.operations.where(kind: %w[turn transcription], status: %w[pending running]).exists?

        question = questions.find { |candidate| candidate.id == operation.question_id && candidate.position == @interview.current_question_position }
        next failure("Question is not current") unless question

        pending = operation.pending_response
        TurnResponse.save(interview: @interview, question: question, questions: questions, operation: operation,
          decision: pending.fetch("decision"), reply: pending["reply"], acknowledgement: pending["acknowledgement"],
          answer_count: question.accepted_answer_count)
        operation.update!(continued_at: Time.current, pending_response: {})
        @interview.update!(revision: @interview.revision + 1)
        success(@interview)
      end
    rescue ActiveRecord::RecordInvalid => error
      failure(error.record.errors)
    end
  end
end
