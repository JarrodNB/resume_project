# Quiet guide rooms are ended so they never stay open or billable: no heartbeat for 2 minutes
# (`disconnected`), never claimed within 5 minutes (`failed`), or far past the wall-clock cap
# (`time_limit`). A claimed room's time since its last heartbeat is charged as unreported. Safe to run
# twice; a late heartbeat wins.
require "rails_helper"

RSpec.describe Demo::RecoverGuideConnectionsService do
  def claimed_connection(at:)
    connection = create(:demo_guide_connection, status: "connected", authorized_at: at, claimed_at: at, last_heartbeat_at: at)
    Demo::GuideBill.open(connection)
    connection
  end

  it "ends connected rooms quiet for 2 minutes and rooms never claimed within 5, leaving the rest" do
    quiet = claimed_connection(at: 121.seconds.ago)
    lively = claimed_connection(at: 119.seconds.ago)
    unclaimed = create(:demo_guide_connection, authorized_at: 301.seconds.ago)
    waiting = create(:demo_guide_connection, authorized_at: 299.seconds.ago)

    expect(described_class.call.value).to eq(2)
    expect(quiet.reload).to have_attributes(status: "ended", end_reason: "disconnected")
    expect(quiet.ai_task.reload.status).to eq("completed")
    expect(quiet.ai_task.ai_usage_attempts.sole.incomplete).to be(true)
    expect(unclaimed.reload).to have_attributes(status: "ended", end_reason: "failed")
    expect(lively.reload.status).to eq("connected")
    expect(waiting.reload.status).to eq("authorized")
  end

  it "charges the quiet agent's unreported time, never past the latest a room may run" do
    freeze_time
    quiet = claimed_connection(at: 10.minutes.ago)
    quiet.update!(last_heartbeat_at: 3.minutes.ago)
    stalled = claimed_connection(at: 2.hours.ago) # recovery itself was down for a long time
    described_class.call
    expect(quiet.reload).to have_attributes(end_reason: "disconnected", unreported_seconds: 180)
    expect(stalled.reload.unreported_seconds).to eq((Demo::GuideAllowance::CONNECTION_WALL_CLOCK + described_class::WALL_CLOCK_MARGIN).to_i)
    expect(Demo::GuideAllowance.remaining_microdollars(quiet.user)).to eq(600_000 - 180_000)
  end

  it "ends a connection still heartbeating 5 minutes past the wall-clock cap" do
    over = claimed_connection(at: Demo::GuideAllowance::CONNECTION_WALL_CLOCK.ago - 301.seconds)
    over.update!(last_heartbeat_at: Time.current)
    expect(described_class.call.value).to eq(1)
    expect(over.reload).to have_attributes(status: "ended", end_reason: "time_limit")
  end

  it "is safe to run twice" do
    claimed_connection(at: 10.minutes.ago)
    expect(described_class.call.value).to eq(1)
    expect(described_class.call.value).to eq(0)
  end

  it "lets a heartbeat that arrives after the scan win" do
    quiet = claimed_connection(at: 3.minutes.ago)
    allow(DemoGuideConnection).to receive(:open).and_wrap_original do |original|
      DemoGuideConnection.where(id: quiet.id).update_all(last_heartbeat_at: Time.current)
      original.call
    end
    expect(described_class.call.value).to eq(0)
    expect(quiet.reload.status).to eq("connected")
  end

  it "keeps going when one finish raises, and reports it" do
    broken = claimed_connection(at: 10.minutes.ago)
    fine = claimed_connection(at: 10.minutes.ago)
    allow(Demo::FinishGuideService).to receive(:call).and_call_original
    allow(Demo::FinishGuideService).to receive(:call).with(hash_including(connection: broken)).and_raise(ActiveRecord::Deadlocked)
    expect(Rails.error).to receive(:report)
    expect(described_class.call.value).to eq(1)
    expect(fine.reload.status).to eq("ended")
    expect(broken.reload.status).to eq("connected")
  end
end
