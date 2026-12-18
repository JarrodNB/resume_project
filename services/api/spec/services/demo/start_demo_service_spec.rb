# Demo links create confirmed, temporary demo accounts holding Maya's sample data, within each
# link's daily cap and the daily cap across all links; every unusable link gives the same failure.
require "rails_helper"

RSpec.describe Demo::StartDemoService do
  let!(:invite) { create(:demo_invite, code: "acme-2026") }

  it "creates a confirmed demo account that expires in 24 hours, with its trial ending then too" do
    freeze_time do
      result = described_class.call(code: "acme-2026")

      expect(result).to be_success
      user = result.value
      expect(user).to be_persisted.and be_confirmed
      expect(user.email).to match(/\Ademo-[0-9a-f-]{36}@demo\.careerdrafter\.invalid\z/)
      expect(user).to have_attributes(demo_invite: invite, demo_expires_at: 24.hours.from_now, trial_ends_at: 24.hours.from_now)
      expect(user).to be_demo
      expect(Billing::ResolvePlanService.call(user: user).value).to be_trial
    end
  end

  it "fills the account with Maya's sample data and counts the visit" do
    freeze_time do
      user = described_class.call(code: "acme-2026").value

      expect(user.name).to eq("Maya Okafor")
      expect(user.experiences.count).to eq(Demo::MayaSampleData::EXPERIENCES.size)
      expect(user.jobs.count).to eq(Demo::MayaSampleData::JOBS.size)
      expect(invite.reload).to have_attributes(visits_count: 1, last_visited_at: Time.current)
    end
  end

  it "gives every account a different email and an unknown password" do
    first = described_class.call(code: "acme-2026").value
    second = described_class.call(code: "acme-2026").value
    expect(first.email).not_to eq(second.email)
    expect(first.valid_password?("")).to be(false)
  end

  it "accepts a code with surrounding spaces or capitals" do
    expect(described_class.call(code: " ACME-2026 ")).to be_success
  end

  it "sends no email when creating the account" do
    expect { described_class.call(code: "acme-2026") }.not_to have_enqueued_job(AccountMailDeliveryJob)
  end

  def expect_unavailable(code)
    result = nil
    expect { result = described_class.call(code: code) }.not_to change(User, :count)
    expect(result).not_to be_success
    expect(result.code).to eq(:demo_link_unavailable)
  end

  it "refuses unknown, malformed and non-text codes" do
    [ "missing", "acme_2026", "", nil, 42, [ "acme-2026" ], { "code" => "acme-2026" } ].each { |code| expect_unavailable(code) }
  end

  it "refuses an inactive link" do
    invite.update!(active: false)
    expect_unavailable("acme-2026")
  end

  it "refuses an expired link" do
    invite.update!(expires_at: 1.minute.ago)
    expect_unavailable("acme-2026")
  end

  it "refuses a link that has made its daily number of accounts, until the next UTC day" do
    invite.update!(daily_account_limit: 2)
    travel_to Time.utc(2026, 12, 4, 23, 0) do
      2.times { expect(described_class.call(code: "acme-2026")).to be_success }
      expect_unavailable("acme-2026")
      expect(invite.reload.visits_count).to eq(2)
    end
    travel_to Time.utc(2026, 12, 5, 0, 5) do
      expect(described_class.call(code: "acme-2026")).to be_success
    end
  end

  it "refuses every link once all links together have made the day's demo accounts" do
    stub_const("DEMO_ACCOUNTS_PER_DAY", 2)
    other = create(:demo_invite, code: "globex-2026")
    travel_to Time.utc(2026, 12, 4, 12) do
      expect(described_class.call(code: "acme-2026")).to be_success
      expect(described_class.call(code: "globex-2026")).to be_success
      expect_unavailable("acme-2026")
      expect_unavailable("globex-2026")
      expect(other.reload.visits_count).to eq(1)
    end
    travel_to Time.utc(2026, 12, 5, 0, 1) do
      expect(described_class.call(code: "globex-2026")).to be_success
    end
  end

  it "doesn't count real accounts toward the all-links cap" do
    stub_const("DEMO_ACCOUNTS_PER_DAY", 1)
    create(:user)
    expect(described_class.call(code: "acme-2026")).to be_success
  end

  it "rolls everything back when the sample data can't be saved" do
    allow(Demo::CopySampleDataService).to receive(:call).and_raise(Demo::CopySampleDataService::SampleDataInvalid)
    expect { described_class.call(code: "acme-2026") }.to raise_error(Demo::CopySampleDataService::SampleDataInvalid)
    expect(User.count).to eq(0)
    expect(invite.reload.visits_count).to eq(0)
  end
end
