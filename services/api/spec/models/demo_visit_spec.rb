# A demo visit keeps only known tour stops and end reasons, and never a negative count.
require "rails_helper"

RSpec.describe DemoVisit do
  it "accepts only known stops, end reasons and counts" do
    expect(build(:demo_visit, furthest_stop: "checkout")).not_to be_valid
    expect(build(:demo_visit, last_stop: "checkout")).not_to be_valid
    expect(build(:demo_visit, guide_end_reason: "bored")).not_to be_valid
    expect(build(:demo_visit, guide_seconds: -1)).not_to be_valid
    expect(build(:demo_visit, last_stop: "library", furthest_stop: "job_resume", guide_end_reason: "idle")).to be_valid
  end

  it "has database checks behind the stops" do
    visit = create(:demo_visit)
    expect { visit.update_column(:furthest_stop, "checkout") }.to raise_error(ActiveRecord::StatementInvalid)
    expect { visit.update_column(:last_stop, "checkout") }.to raise_error(ActiveRecord::StatementInvalid)
  end
end
