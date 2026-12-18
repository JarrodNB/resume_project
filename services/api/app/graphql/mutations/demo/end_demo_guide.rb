# Lets a demo visitor end their voice guide room from the End button. Safe to repeat: an ended
# connection stays ended. Only the visitor's own connection can be ended.
module Mutations
  module Demo
    class EndDemoGuide < Mutations::BaseMutation
      argument :connection_id, ID, required: true
      field :ended, Boolean, null: true, description: "True once the guide connection has ended."

      def resolve(connection_id:)
        raise GraphQL::ExecutionError, "Authentication required" unless current_user
        unless current_user.demo?
          return { ended: nil, errors: [ ::Demo::JoinGuideService::DEMO_ONLY ], error_code: "demo_only" }
        end

        connection = current_user.demo_guide_connections.find(connection_id)
        result = ::Demo::FinishGuideService.for_visitor(connection: connection)
        { ended: result.success? || nil }.merge(error_fields_from(result))
      end
    end
  end
end
