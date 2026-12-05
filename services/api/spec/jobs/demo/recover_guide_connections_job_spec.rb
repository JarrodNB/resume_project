# The recurring job only runs the guide recovery service.
require "rails_helper"

RSpec.describe Demo::RecoverGuideConnectionsJob do
  it "ends quiet guide connections" do
    allow(Demo::RecoverGuideConnectionsService).to receive(:call)
    described_class.perform_now
    expect(Demo::RecoverGuideConnectionsService).to have_received(:call)
  end

  it "is scheduled every minute" do
    schedule = YAML.load_file(Rails.root.join("config/recurring.yml"), aliases: true)
    expect(schedule.dig("production", "recover_demo_guide_connections")).to eq(
      "class" => "Demo::RecoverGuideConnectionsJob", "schedule" => "every minute")
  end
end
