# Saves Rails-owned follow-up, next-question or closing text after an accepted answer.
# Callers hold the owner, interview and ordered question locks and persist the new revision.
module Interviews
  module TurnResponse
    def self.save(interview:, question:, questions:, operation:, decision:, reply:, acknowledgement:, answer_count:)
      position = (interview.messages.maximum(:position) || -1) + 1
      if decision == "advance" || answer_count >= interview.answer_cap
        next_question = questions.find { |candidate| candidate.position == question.position + 1 }
        if next_question
          interview.current_question_position = next_question.position
          response = interview.messages.create!(question: next_question, kind: "opening", position: position,
            semantic_key: "question:#{next_question.id}:opening", content: next_question.content, acknowledgement: acknowledgement)
        else
          interview.status = "completed"
          interview.completed_at = Time.current
          response = interview.messages.create!(question: question, kind: "closing", position: position,
            semantic_key: "interview:closing", content: AcceptTurnService::CLOSING, acknowledgement: acknowledgement)
        end
      else
        response = interview.messages.create!(question: question, kind: "follow_up", position: position,
          semantic_key: "turn:#{operation.id}:reply", content: reply, acknowledgement: acknowledgement)
      end
      if interview.active? && SpeechPlayback.provider?(interview)
        speech = interview.operations.create!(kind: "speech", question: response.question, message: response)
        ScheduleOperationService.call(operation: speech)
      end
      response
    end
  end
end
