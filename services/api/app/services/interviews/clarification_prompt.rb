# Resolves the latest saved answerable prompt; acknowledgements and answers never enter clarification.
# `current?` admits new prompt work. `latest?` only decides what saved work stays readable: it also
# holds while the prompt's answer is processed or reviewed, so finished results do not disappear.
module Interviews
  module ClarificationPrompt
    def self.current?(interview, message)
      latest?(interview, message) && !TurnReview.pending_operation(interview)
    end

    def self.latest?(interview, message)
      interview.execution_mode == "real" && interview.active? && interview.expires_at > Time.current && message &&
        message.question.position == interview.current_question_position &&
        interview.messages.where(question_id: message.question_id, kind: %w[opening follow_up]).order(:position).last&.id == message.id
    end
  end
end
