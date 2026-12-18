# Deletes demo accounts whose 24 hours are up, with everything they own.
# Uses the same model deletion as a user deleting their own account (User#destroy!), so the
# account's AI spend is kept as anonymous daily totals (User#keep_ai_spend_totals) and interview
# audio and uploads are cleaned up by the usual callbacks. Demo accounts cannot start billing,
# so there is never a Stripe subscription to cancel first.
#
# Works through expired accounts in id order, one batch at a time. The caller passes the last id
# of the previous batch to continue after it, so an account that fails to delete is passed over
# (and retried by the next scheduled run) instead of filling every batch and starving the rest.
module Demo
  class DeleteExpiredDemoAccountsService < ApplicationService
    BATCH_SIZE = 200

    Batch = Data.define(:deleted_count, :last_id, :full) do
      # More expired accounts may follow this batch.
      def full? = full
    end

    # @param after_id [String, nil] continue after this user id; nil starts from the beginning
    def initialize(after_id: nil)
      @after_id = after_id
    end

    # Safe to run twice or at the same time: each account is rechecked under its row lock, and
    # an account already deleted is skipped.
    # @return [ServiceResult] value is a Batch: how many accounts were deleted, the last id
    #   examined, and whether the batch was full (so more may follow after last_id)
    def call
      scope = expired_accounts.order(:id)
      scope = scope.where("users.id > ?", @after_id) if @after_id
      batch = scope.limit(BATCH_SIZE).to_a
      deleted = batch.count { |user| delete_account(user) }
      success(Batch.new(deleted_count: deleted, last_id: batch.last&.id, full: batch.size == BATCH_SIZE))
    end

    private

    # @return [Boolean] whether this run deleted the account
    def delete_account(user)
      user.with_lock do
        next false unless expired_accounts.exists?(user.id)

        user.destroy!
        true
      end
    rescue ActiveRecord::RecordNotFound
      false
    rescue ActiveRecord::RecordNotDestroyed, ActiveRecord::InvalidForeignKey => error
      Rails.logger.warn("Could not delete demo account #{user.id}: #{error.class}")
      false
    end

    def expired_accounts
      User.demo.where(demo_expires_at: ..Time.current)
    end
  end
end
