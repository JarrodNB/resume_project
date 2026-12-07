# Public interview output intentionally excludes execution claims, storage keys, and model history.
module Types
  class InterviewSessionType < Types::BaseObject
    field :review, Types::InterviewTurnReviewType, null: true
    field :feedback, Types::InterviewSessionFeedbackType, null: true
    field :id, ID, null: false
    field :status, String, null: false
    field :execution_mode, String, null: false
    field :speech_playback_mode, String, null: false
    field :interview_type, String, null: false
    field :prepared_role, GraphQL::Types::JSON, null: false
    field :job_context, Types::InterviewJobContextType, null: true
    field :setup, Types::InterviewSetupType, null: false
    field :conversation_mode, Types::ConversationModeEnum, null: false, description: "TURN_BASED or LIVE, chosen when preparation starts"
    field :revision, Integer, null: false
    field :answer_cap, Integer, null: false
    field :current_question_position, Integer, null: false
    field :expires_at, GraphQL::Types::ISO8601DateTime, null: false
    field :created_at, GraphQL::Types::ISO8601DateTime, null: false
    field :questions, [ Types::InterviewSessionQuestionType ], null: false
    field :messages, [ Types::InterviewSessionMessageType ], null: false
    field :operations, [ Types::InterviewSessionOperationType ], null: false

    def feedback
      object.feedback if object.completed? && object.expires_at > Time.current && !object.content_purged_at
    end

    def review
      Interviews::TurnReview.current(object)
    end

    def speech_playback_mode
      Interviews::SpeechPlayback.mode(object)
    end

    def job_context
      object.user.jobs.find_by(id: object.job_id)&.attributes&.slice("id", "title", "company", "description", "requirements", "responsibilities", "nice_to_haves")
    end

    def setup
      Interviews::SetupConfiguration.for(object)
    end

    def operations
      object.operations.order(:created_at, :id)
    end
  end
end
