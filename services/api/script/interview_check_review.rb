# Shared human-Continue handoff for explicit paid and synthetic interview check drivers.
# Uses the public lifecycle service; never performs provider work or retries an operation.
module InterviewCheckReview
  def self.continue_pending(interview)
    interview.reload
    operation = Interviews::TurnReview.pending_operation(interview)
    return interview unless operation

    result = Interviews::ContinueTurnService.call(interview: interview, operation_id: operation.id,
      expected_revision: interview.revision)
    raise "Review continuation rejected: #{result.errors.join(', ')}" unless result.success?

    result.value
  end
end
