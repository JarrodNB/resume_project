# Stops an unfinished interview without deleting its accounting evidence. Audio becomes
# unavailable in the transaction; bounded cleanup deletes objects later and reaps late writes.
# Terminal task changes record owner-visible outcomes in the same transaction. An open live
# room is closed too (bill unknown), so the live agent is refused and leaves.
module Interviews
  class AbandonService < ApplicationService
    def initialize(interview:)
      @interview = interview
    end

    # @return [ServiceResult<InterviewSession>] the same terminal interview on replay
    def call
      @interview.user.with_lock do
        @interview.lock!
        next success(@interview) if @interview.abandoned?
        next failure("Interview cannot be abandoned") unless %w[preparing ready active].include?(@interview.status) && @interview.expires_at > Time.current

        FinishLiveService.close_open(@interview, reason: "ended_by_candidate")
        @interview.questions.order(:position).lock.load
        @interview.operations.order(:id).lock.each do |operation|
          operation.ai_task&.lock!
          operation.update!(candidate_transcript: nil) if operation.candidate_transcript
          operation.update!(pending_response: {}) if operation.pending_response.present?
          operation.update!(accepted_result: {}) if operation.transcription?
          next if operation.accepted? || operation.expired?

          operation.update!(status: "expired", retry_at: nil, checkpoint: nil,
            claim_generation: operation.claim_generation + 1, failure_code: "interview_abandoned")
          # Do not finalize execution/provider usage markers: an in-flight provider
          # can still report its real charge, and unknown spend must remain unknown.
          AiTasks::UpdateTaskService.call(task: operation.ai_task, attributes: { status: "failed", error_message: "interview_abandoned", completed_at: Time.current }) if operation.ai_task
        end
        InterviewSessionMedia.where(interview_session: @interview).order(:id).lock.each do |media|
          media.update!(status: media.deleted? ? "deleted" : "delete_pending", expires_at: Time.current,
            next_delete_at: media.deleted? ? Time.current : nil)
        end
        InterviewTranscriptionCapture.where(interview_session: @interview).order(:id).lock.each do |capture|
          capture.ai_task&.lock!
          capture.update!(transcript: nil, status: capture.status == "completed" ? "completed" : "failed")
          AiTasks::UpdateTaskService.call(task: capture.ai_task, attributes: { status: "failed", error_message: "interview_abandoned", completed_at: Time.current }) if capture.ai_task && capture.status != "completed"
        end
        @interview.career_references.update_all(references: [])
        @interview.clarifications.update_all(explanation: nil)
        @interview.user.ai_tasks.where(subject: @interview, task_type: %w[interview_clarification interview_references]).find_each do |task|
          task.with_lock do
            AiTasks::UpdateTaskService.call(task: task, attributes: { input: {}, result: nil, status: task.finished? ? task.status : "failed",
              error_message: "interview_abandoned", completed_at: task.completed_at || Time.current })
          end
        end
        @interview.update!(status: "abandoned", revision: @interview.revision + 1)
        success(@interview)
      end
    rescue ActiveRecord::RecordInvalid => error
      failure(error.record.errors)
    end
  end
end
