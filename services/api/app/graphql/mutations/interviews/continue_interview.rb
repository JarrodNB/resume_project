# Authorizes applying the pending response after an answer's coaching review.
module Mutations
  module Interviews
    class ContinueInterview < BaseInterviewMutation
      argument :interview_id, ID, required: true
      argument :operation_id, ID, required: true
      argument :expected_revision, Integer, required: true
      field :interview, Types::InterviewSessionType, null: true

      def resolve(interview_id:, **args)
        session = interview(interview_id)
        snapshot_result(::Interviews::ContinueTurnService.call(interview: session, **args), session)
      end
    end
  end
end
