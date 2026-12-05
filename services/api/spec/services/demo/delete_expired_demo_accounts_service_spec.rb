# Expired demo accounts are deleted through the normal model deletion, keeping AI spend totals;
# real accounts and unexpired demos are never touched, and an account that can't be deleted
# never holds up the ones after it.
require "rails_helper"

RSpec.describe Demo::DeleteExpiredDemoAccountsService do
  it "deletes demo accounts past their expiry and reports how many it deleted" do
    expired = create(:user, :demo, demo_expires_at: 1.minute.ago)
    create(:job, user: expired)

    batch = described_class.call.value
    expect(batch).to have_attributes(deleted_count: 1, last_id: expired.id)
    expect(batch).not_to be_full
    expect(User.exists?(expired.id)).to be(false)
    expect(Job.where(user_id: expired.id)).to be_empty
  end

  it "keeps unexpired demo accounts and real accounts" do
    current = create(:user, :demo, demo_expires_at: 1.minute.from_now)
    real = create(:user, created_at: 2.years.ago)

    expect(described_class.call.value).to have_attributes(deleted_count: 0, last_id: nil)
    expect(User.exists?(current.id)).to be(true)
    expect(User.exists?(real.id)).to be(true)
  end

  it "keeps the account's AI spend in the anonymous daily totals, marked as demo spend" do
    expired = create(:user, :demo, demo_expires_at: 1.minute.ago)
    create(:ai_task, user: expired, status: "completed", completed_at: Time.current, cost_microdollars: 12_345, counts_toward_trial_budget: false)

    expect { described_class.call }.to change { DeletedAccountAiSpend.where(demo: true).sum(:cost_microdollars) }.by(12_345)
  end

  it "deletes an account with voice guide rooms and their bills, keeping the guide spend" do
    expired = create(:user, :demo, demo_expires_at: 1.minute.ago)
    ended = create(:demo_guide_connection, user: expired, status: "ended", end_reason: "completed")
    open = create(:demo_guide_connection, user: expired, status: "connected", claimed_at: 2.minutes.ago)
    open.update!(ai_task: Demo::GuideBill.open(open))
    open.ai_task.update!(cost_microdollars: 4_321)
    open.update!(unreported_seconds: 7) # charged at the guide's conservative rate, off the ledger

    expect { described_class.call }.to change { DeletedAccountAiSpend.where(demo: true).sum(:cost_microdollars) }.by(4_321 + 7_000)
      .and change { DeletedAccountAiSpend.where(demo: true).sum(:request_count) }.by(1)
    expect(User.exists?(expired.id)).to be(false)
    expect(DemoGuideConnection.where(id: [ ended.id, open.id ])).to be_empty
    expect(AiTask.where(user_id: expired.id)).to be_empty
  end

  it "is safe to run twice" do
    create(:user, :demo, demo_expires_at: 1.minute.ago)
    described_class.call
    expect(described_class.call.value.deleted_count).to eq(0)
  end

  it "skips an account another run deleted after this batch was read" do
    expired = create(:user, :demo, demo_expires_at: 1.minute.ago)
    allow_any_instance_of(User).to receive(:with_lock).and_wrap_original do |original, &block|
      User.where(id: expired.id).delete_all
      original.call(&block)
    end

    expect(described_class.call.value).to have_attributes(deleted_count: 0, last_id: expired.id)
  end

  context "when an account can't be deleted" do
    before { stub_const("#{described_class}::BATCH_SIZE", 2) }

    let!(:accounts) { Array.new(3) { create(:user, :demo, demo_expires_at: 1.minute.ago) }.sort_by(&:id) }

    before do
      stuck_id = accounts.first.id
      allow_any_instance_of(User).to receive(:destroy!).and_wrap_original do |original, *args|
        raise ActiveRecord::RecordNotDestroyed, "stuck" if original.receiver.id == stuck_id

        original.call(*args)
      end
    end

    it "moves past it, continuing after the last id of the previous batch" do
      first = described_class.call.value
      expect(first).to have_attributes(deleted_count: 1, last_id: accounts.second.id)
      expect(first).to be_full

      second = described_class.call(after_id: first.last_id).value
      expect(second).to have_attributes(deleted_count: 1, last_id: accounts.third.id)
      expect(second).not_to be_full
      expect(User.where(id: accounts.map(&:id)).pluck(:id)).to eq([ accounts.first.id ])
    end
  end
end
