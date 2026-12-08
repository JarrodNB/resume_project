# Saves Rails-owned follow-up, next-question or closing text after an accepted answer.
# Callers hold the owner, interview and ordered question locks and persist the new revision.
module Interviews
  module TurnResponse
    def self.save(interview:, question:, questions:, operation:, decision:, reply:, acknowledgement:, answer_count:)
      position = (interview.messages.maximum(:position) || -1) + 1
      # The saved count includes this answer (or its replacement). Keep the same
      # final-answer rule that execution hydration uses before the answer is saved.
      final = AcceptTurnService.final_answer?(accepted_answer_count: answer_count - 1, answer_cap: interview.answer_cap)
      if decision == "advance" || final
        response = QuestionProgression.open_next_question(interview, questions, question, position: position, acknowledgement: acknowledgement) ||
          QuestionProgression.complete_with_closing(interview, question, position: position, acknowledgement: acknowledgement)
      else
        response = interview.messages.create!(question: question, kind: "follow_up", position: position,
          semantic_key: "turn:#{operation.id}:reply", content: reply, acknowledgement: acknowledgement)
      end
      if interview.active? && SpeechPlayback.provider?(interview)
        speech = interview.operations.create!(kind: "speech", question: response.question, message: response)
        AiExecutions::ScheduleOperationService.call(operation: speech)
      end
      response
    end
  end
end
