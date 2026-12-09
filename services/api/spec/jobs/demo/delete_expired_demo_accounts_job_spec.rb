# The recurring cleanup job deletes one batch and, after a full batch, queues itself to continue
# after that batch's last id, so a run always moves forward and ends.
require "rails_helper"

RSpec.describe Demo::DeleteExpiredDemoAccountsJob do
  include ActiveJob::TestHelper

  def batch(full:, last_id: "last-id", deleted_count: 0)
    ServiceResult.new(success: true, errors: [],
      value: Demo::DeleteExpiredDemoAccountsService::Batch.new(deleted_count: deleted_count, last_id: last_id, full: full))
  end

  it "deletes expired demo accounts" do
    expired = create(:user, :demo, demo_expires_at: 1.minute.ago)
    described_class.perform_now
    expect(User.exists?(expired.id)).to be(false)
  end

  it "after a full batch queues one more run that continues after the batch's last id" do
    allow(Demo::DeleteExpiredDemoAccountsService).to receive(:call).and_return(batch(full: true, last_id: "abc"))
    expect { described_class.perform_now }.to have_enqueued_job(described_class).with("abc")

    allow(Demo::DeleteExpiredDemoAccountsService).to receive(:call).and_return(batch(full: false))
    expect { described_class.perform_now }.not_to have_enqueued_job(described_class)
  end

  it "ends its run even when every account in a batch fails to delete" do
    stub_const("Demo::DeleteExpiredDemoAccountsService::BATCH_SIZE", 2)
    stuck = Array.new(3) { create(:user, :demo, demo_expires_at: 1.minute.ago) }
    allow_any_instance_of(User).to receive(:destroy!).and_raise(ActiveRecord::RecordNotDestroyed, "stuck")

    perform_enqueued_jobs { described_class.perform_later }

    expect(performed_jobs.size).to eq(2)
    expect(User.where(id: stuck.map(&:id)).count).to eq(3)
  end

  it "is scheduled in production" do
    schedule = YAML.load_file(Rails.root.join("config/recurring.yml"), aliases: true)
    expect(schedule.dig("production", "delete_expired_demo_accounts", "class")).to eq(described_class.name)
  end
end
