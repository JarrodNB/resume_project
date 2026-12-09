# Every 15 minutes, deletes demo accounts past their 24 hours. After a full batch it queues itself
# again to continue after that batch's last id, so a run always moves forward through the expired
# accounts and ends; accounts that failed to delete are retried by the next scheduled run.
module Demo
  class DeleteExpiredDemoAccountsJob < ApplicationJob
    queue_as :maintenance

    # @param after_id [String, nil] continue after this user id (set only by the job itself)
    def perform(after_id = nil)
      batch = DeleteExpiredDemoAccountsService.call(after_id: after_id).value
      self.class.perform_later(batch.last_id) if batch.full?
    end
  end
end
