# Commits a claimed turn as one durable outcome. Only Rails chooses message positions,
# answer counts, and progress; a replay returns the saved result without writing again.
# Terminal task changes record owner-visible outcomes in the same transaction.
require "digest"

module Interviews
  class AcceptTurnService < ApplicationService
    CLOSING = QuestionProgression::CLOSING

    # Whether this answer uses the question's last allowed answer, so the interview moves on whatever
    # the model decides. Mirrored in services/ai/database/interview_inputs.py (`final_answer`), which
    # stops streamed speech from voicing a follow-up that would be discarded; both test the same cases.
    def self.final_answer?(accepted_answer_count:, answer_cap:)
      accepted_answer_count + 1 >= answer_cap
    end

    def initialize(operation:, attempt_id:, claim_generation:, transcript:, decision:, reply: nil,
      acknowledgement: nil, coaching: nil)
      @operation = operation
      @attempt_id, @claim_generation = attempt_id, claim_generation
      @transcript, @decision, @reply = transcript, decision, reply
      @acknowledgement, @coaching = acknowledgement, coaching
    end

    # Receives an already-authorized internal operation, not a browser-supplied owner ID.
    # @return [ServiceResult<Hash>] saved acceptance receipt, including message IDs/revision
    def call
      return failure("Invalid acceptance payload") unless valid_payload?

      interview = @operation.interview_session
      live = TurnBasedOnly.refusal(interview)
      return live if live
      interview.user.with_lock(requires_new: true) do
        interview.lock!
        @questions = interview.questions.lock.to_a
        question = @questions.find { |candidate| candidate.id == @operation.question_id }
        @operation.lock!
        @operation.ai_task&.lock!
        fingerprint = Digest::SHA256.hexdigest(JSON.generate(canonical_payload))
        next failure("Interview expired") if interview.expires_at <= Time.current || interview.expired?
        if @operation.accepted?
          next replay_matches?(fingerprint) ? success(@operation.accepted_result) : failure("Accepted result conflicts with its original payload")
        end
        next failure("Claim is stale or expired") unless current_claim?
        if @operation.text_only?
          next failure("Reviewed answer expired") unless @operation.created_at + 1.hour > Time.current
        else
          recording = InterviewSessionMedia.lock.find_by(id: @operation.recording_id, interview_session: interview,
          question_id: question.id, kind: "recording", status: "ready")
          next failure("Recording unavailable or expired") unless recording && recording.expires_at > Time.current
        end
        next failure("Reviewed answer differs from submitted text") if @operation.transcription_mode == "typed" && @transcript != @operation.candidate_transcript
        next failure("Interview is not active") unless interview.active? && interview.expires_at > Time.current
        next failure("Interview revision is stale") unless @operation.expected_revision == interview.revision && question.position == interview.current_question_position
        previous_review = TurnReview.pending_operation(interview)
        if @operation.message_id
          next failure("Answer retry is no longer current") unless previous_review && previous_review.question_id == question.id &&
            previous_review.pending_response["answer_message_id"] == @operation.message_id && @coaching
          answer = interview.messages.answer.lock.find_by(id: @operation.message_id, question_id: question.id)
          next failure("Saved answer is unavailable") unless answer
          answer.update!(content: @transcript, coaching: @coaching)
        else
          next failure("Finish reviewing the previous answer first") if previous_review
          message_position = (interview.messages.maximum(:position) || -1) + 1
          answer = interview.messages.create!(question: question, kind: "answer", position: message_position,
            semantic_key: "turn:#{@operation.id}:answer", content: @transcript, coaching: @coaching || {})
        end

        if @coaching
          prompt = interview.messages.where(question: question, kind: %w[opening follow_up])
            .where("position < ?", answer.position).order(:position).last
          @operation.pending_response = { "decision" => @decision, "reply" => @reply,
            "acknowledgement" => @acknowledgement, "answer_message_id" => answer.id, "prompt_message_id" => prompt.id }
          previous_review.update!(pending_response: {}) if previous_review
        else
          # Old in-flight executors omit coaching and retain their original acceptance contract.
          response = TurnResponse.save(interview: interview, question: question, questions: @questions, operation: @operation,
            decision: @decision, reply: @reply, acknowledgement: @acknowledgement,
            answer_count: question.accepted_answer_count + 1)
        end
        question.update!(accepted_answer_count: question.accepted_answer_count + 1) unless @operation.message_id
        interview.update!(revision: interview.revision + 1)
        receipt = { "revision" => interview.revision, "status" => interview.status,
          "message_ids" => [ answer.id, response&.id ].compact, "question_id" => question.id }
        @operation.update!(status: "accepted", accepted_at: Time.current, result_fingerprint: fingerprint, accepted_result: receipt)
        AiTasks::UpdateTaskService.call(task: @operation.ai_task, attributes: { status: "completed", completed_at: Time.current }) if @operation.ai_task
        InterviewSessionMedia.where(id: @operation.recording_id, interview_session: interview, kind: "recording")
          .update_all(expires_at: Time.current)
        success(receipt)
      end
    rescue ActiveRecord::RecordInvalid => error
      failure(error.record.errors)
    end

    private

    def valid_reply?
      return @reply.nil? || (@reply.is_a?(String) && @reply.length <= TextLimits::PROSE) if @decision == "advance"

      @reply.is_a?(String) && @reply.present? && @reply.length <= TextLimits::PROSE
    end

    def valid_acknowledgement?
      @acknowledgement.nil? || (@acknowledgement.is_a?(String) && @acknowledgement.present? &&
        @acknowledgement.length <= InterviewSessionMessage::ACKNOWLEDGEMENT_LIMIT &&
        (@decision != "continue" || @acknowledgement.length + 2 + @reply.length <= TextLimits::PROSE))
    end

    def current_claim?
      @operation.turn? && @operation.running? && @attempt_id.present? &&
        @operation.attempt_id == @attempt_id && @operation.claim_generation == @claim_generation &&
        @operation.lease_expires_at > Time.current && @operation.execution_deadline > Time.current
    end

    def valid_payload?
      @transcript.is_a?(String) && @transcript.present? && @transcript.length <= TextLimits::PROSE &&
        %w[continue advance].include?(@decision) && valid_reply? && valid_acknowledgement? &&
        (@coaching.nil? || TurnReview.valid_coaching?(@coaching))
    end

    # Turns accepted before model history was retired saved a fingerprint that included
    # `history_version: 1` and an empty `model_history`. A retried callback for one of them
    # must still replay its saved result instead of reporting a conflict.
    def replay_matches?(fingerprint)
      saved = @operation.result_fingerprint
      saved == fingerprint || saved == fingerprint_of(canonical_payload(history_version: 1, model_history: []))
    end

    def fingerprint_of(payload)
      Digest::SHA256.hexdigest(JSON.generate(payload))
    end

    def canonical_payload(legacy_fields = {})
      # JSON object order is irrelevant to identity.
      normalize = ->(value) do
        case value
        when Hash then value.stringify_keys.sort.to_h.transform_values { |child| normalize.call(child) }
        when Array then value.map { |child| normalize.call(child) }
        else value
        end
      end
      payload = { attempt_id: @attempt_id, claim_generation: @claim_generation, transcript: @transcript,
        decision: @decision, reply: @reply }.merge(legacy_fields)
      # Omitted acknowledgements keep historical fingerprints replayable.
      payload[:acknowledgement] = @acknowledgement unless @acknowledgement.nil?
      payload[:coaching] = @coaching unless @coaching.nil?
      normalize.call(payload)
    end
  end
end
