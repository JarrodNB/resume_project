# Lets a demo visitor open the voice guide's LiveKit room. Returns the LiveKit address, a short-lived
# join token and the guide connection's ID (for endDemoGuide). Refused with DEMO_ONLY for real
# accounts and DEMO_GUIDE_LIMIT when the guide allowance or the account's 5 guide rooms are used up,
# or the all-demo daily budget is spent.
module Mutations
  module Demo
    class JoinDemoGuide < Mutations::BaseMutation
      field :livekit_url, String, null: true, description: "LiveKit server address the browser connects to."
      field :token, String, null: true, description: "Join token for this guide room only; expires after about ten minutes."
      field :connection_id, ID, null: true, description: "The guide connection, for endDemoGuide."

      def resolve
        raise GraphQL::ExecutionError, "Authentication required" unless current_user

        result = ::Demo::JoinGuideService.call(user: current_user)
        (result.success? ? result.value : {}).merge(error_fields_from(result))
      end
    end
  end
end
