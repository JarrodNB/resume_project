# Public saved coaching review. Private proposed interviewer output stays on the server until Continue.
module Types
  class InterviewTurnReviewType < Types::BaseObject
    field :operation_id, ID, null: false
    field :answer_message_id, ID, null: false
    field :prompt_message_id, ID, null: false
    field :coaching, GraphQL::Types::JSON, null: false
  end
end
