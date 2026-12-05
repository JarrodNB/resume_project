# A demo account has at most one open guide connection; known stops and reasons only.
require "rails_helper"

RSpec.describe DemoGuideConnection do
  it "allows one open connection per demo account, and any number of ended ones" do
    user = create(:user, :demo)
    create(:demo_guide_connection, user: user, status: "ended", end_reason: "completed")
    create(:demo_guide_connection, user: user)
    expect { create(:demo_guide_connection, user: user, status: "connected") }.to raise_error(ActiveRecord::RecordNotUnique)
  end

  it "accepts only known statuses, tour stops and end reasons" do
    expect(build(:demo_guide_connection, status: "paused")).not_to be_valid
    expect(build(:demo_guide_connection, current_tour_stop: "checkout")).not_to be_valid
    expect(build(:demo_guide_connection, end_reason: "bored")).not_to be_valid
    expect(build(:demo_guide_connection, current_tour_stop: "job_resume", end_reason: "visitor_left")).to be_valid
  end

  it "is deleted with its user" do
    connection = create(:demo_guide_connection)
    connection.user.destroy!
    expect(described_class.exists?(connection.id)).to be(false)
  end
end
