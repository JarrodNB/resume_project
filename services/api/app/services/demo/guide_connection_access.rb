# The shared check every demo guide agent callback makes before it changes anything: the connection
# must still be open and belong to an unexpired demo account. Callers hold the user lock, then the
# connection lock, while they check and write.
# Every refusal here means the guide's work is over (the visitor or recovery ended it, or the demo
# ended), so it carries the `connection_ended` code, which tells the agent to leave. A malformed
# request is refused up front with `invalid_request`, which the controller answers with 422.
# The codes are the live interview agent's (Interviews::LiveConnectionAccess), so both agents read
# Rails' answers the same way.
module Demo
  module GuideConnectionAccess
    ENDED_CODE = Interviews::LiveConnectionAccess::ENDED_CODE
    INVALID_CODE = Interviews::LiveConnectionAccess::INVALID_CODE

    # @return [ServiceResult] a failure for a malformed agent request
    def self.invalid_request(message)
      Interviews::LiveConnectionAccess.invalid_request(message)
    end

    # @return [String, nil] why the agent may not act for this connection, or nil when it may
    def self.refusal(user, connection)
      return "Guide connection has ended" if connection.status == "ended"
      return "This demo has ended" unless user.demo? && !user.demo_ended?

      nil
    end

    # Runs the block under the user and connection locks with the access check done. With
    # `claimed: true` the agent must also have claimed the connection (connected, with its bill open).
    # @return [ServiceResult] the block's result, a `connection_ended` failure, or a plain failure
    #   for an unclaimed connection
    def self.with_locked(connection, claimed: false)
      user = connection.user
      user.with_lock do
        connection.lock!
        reason = refusal(user, connection)
        next Interviews::LiveConnectionAccess.ended(reason) if reason
        if claimed && !(connection.status == "connected" && connection.ai_task_id)
          next ServiceResult.new(success: false, value: nil, errors: [ "The guide agent has not claimed this connection" ])
        end

        yield user
      end
    end
  end
end
