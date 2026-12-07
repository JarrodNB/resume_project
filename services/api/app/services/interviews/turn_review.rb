# Reads the owned saved review phase and validates bounded coaching output.
# Coaching is separate from canonical interviewer speech and model dialogue.
module Interviews
  module TurnReview
    def self.pending_operation(interview)
      return nil if interview.conversation_live?

      interview.operations.turn.accepted.where(continued_at: nil).where.not(pending_response: {}).order(:created_at, :id).last
    end

    def self.current(interview)
      return nil unless interview.conversation_turn_based? && interview.active? && interview.expires_at > Time.current && !interview.content_purged_at

      operation = pending_operation(interview)
      return nil unless operation

      answer = interview.messages.answer.find_by(id: operation.pending_response["answer_message_id"], question_id: operation.question_id)
      prompt = interview.messages.where(kind: %w[opening follow_up]).find_by(id: operation.pending_response["prompt_message_id"], question_id: operation.question_id)
      return nil unless answer && prompt

      { operation_id: operation.id, answer_message_id: answer.id, prompt_message_id: prompt.id, coaching: answer.coaching }
    end

    # Only an explicit reference to this saved review authorizes replacement capture.
    # Its revision is checked by callers before any durable work is reserved.
    def self.capture_allowed?(interview, retry_operation_id)
      review = current(interview)
      review ? review[:operation_id] == retry_operation_id : retry_operation_id.nil?
    end

    def self.valid_coaching?(value)
      value.is_a?(Hash) && value.keys.sort == %w[example_answer improvements strengths] &&
        text?(value["example_answer"], 4000) && %w[strengths improvements].all? do |key|
          value[key].is_a?(Array) && value[key].length.between?(1, 3) && value[key].all? { |text| text?(text, 1000) }
        end
    end

    def self.text?(value, limit)
      value.is_a?(String) && value.strip.present? && value.length <= limit
    end
    private_class_method :text?
  end
end
