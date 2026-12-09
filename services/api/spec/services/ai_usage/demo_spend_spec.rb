# Demo accounts spend from their own budgets: one cap over each demo's whole life and one daily
# budget across all demos. Their spend never counts toward the site-wide trial budget, so demo
# visits can't pause AI for real trial users, and they get no live interview budget. Every spend
# or plan refusal a demo sees is one plain message with no trial or subscription wording.
require "rails_helper"

RSpec.describe "Demo account AI spend" do
  around { |example| travel_to(Time.utc(2026, 12, 4, 12)) { example.run } }

  let(:demo) { create(:user, :demo) }
  let(:trial_user) { create(:user) }

  def charge(user, cost, created_at: Time.current)
    create(:ai_task, user: user, status: "completed", cost_microdollars: cost, created_at: created_at,
      counts_toward_trial_budget: AiUsage::SiteDailySpend.counts_user?(user))
  end

  def allowance(user) = AiUsage::CheckAiTaskAllowanceService.call(user: user)

  it "keeps demo spend out of the site-wide trial budget and counts it in the demo budget" do
    charge(demo, 400)
    AiEmbeddingRequest.create!(user: demo, model: "text-embedding-3-small", purpose: "career_library", cost_microdollars: 5,
      counts_toward_trial_budget: AiUsage::SiteDailySpend.counts_user?(demo))
    charge(trial_user, 30)

    expect(AiUsage::SiteDailySpend.counts_user?(demo)).to be(false)
    expect(AiUsage::SiteDailySpend.known_microdollars).to eq(30)
    expect(AiUsage::DemoDailySpend.known_microdollars).to eq(405)
  end

  it "pauses demo accounts, not real trial users, once the demo budget is used" do
    stub_const("DEMO_DAILY_AI_BUDGET_MICRODOLLARS", 1_000)
    charge(create(:user, :demo), 1_000)

    expect(allowance(demo).errors).to eq([ AiUsage::CheckAiTaskAllowanceService::DEMO_LIMIT_MESSAGE ])
    expect(allowance(trial_user)).to be_success
  end

  it "doesn't pause demo accounts when real trial users use up the site budget" do
    stub_const("SITE_DAILY_AI_BUDGET_MICRODOLLARS", 1_000)
    charge(create(:user), 1_000)

    expect(allowance(trial_user).errors).to eq([ AiUsage::CheckAiTaskAllowanceService::SITE_LIMIT_MESSAGE ])
    expect(allowance(demo)).to be_success
  end

  it "keeps counting a demo account's spend today after the account is deleted" do
    expired = create(:user, :demo, created_at: 25.hours.ago, demo_expires_at: 1.hour.ago)
    charge(expired, 700)
    charge(expired, 50, created_at: 13.hours.ago) # yesterday (UTC)
    expired.destroy!

    expect(AiUsage::DemoDailySpend.known_microdollars).to eq(700)
    expect(AiUsage::SiteDailySpend.known_microdollars).to eq(0)
    expect(DeletedAccountAiSpend.where(demo: true).sum(:cost_microdollars)).to eq(750)
  end

  it "caps each demo account over its whole life, not per UTC day" do
    demo = create(:user, :demo, created_at: Time.utc(2026, 12, 3, 22), demo_expires_at: Time.utc(2026, 12, 4, 22))
    expect(Billing::ResolvePlanService.call(user: demo).value.daily_spend_cap_microdollars).to eq(DEMO_ACCOUNT_AI_SPEND_CAP_MICRODOLLARS)

    charge(demo, DEMO_ACCOUNT_AI_SPEND_CAP_MICRODOLLARS - 1, created_at: Time.utc(2026, 12, 3, 23))
    expect(allowance(demo)).to be_success

    charge(demo, 1)
    expect(allowance(demo).errors).to eq([ AiUsage::CheckAiTaskAllowanceService::DEMO_LIMIT_MESSAGE ])
  end

  it "gives demo accounts a plain refusal with no trial or subscription wording, keeping the plan-ended code" do
    ended = create(:user, :demo, demo_expires_at: 1.minute.ago)
    result = allowance(ended)
    expect(result.errors).to eq([ "This demo has reached its AI limit for now." ])
    expect(result.code).to eq(:plan_ended)
    expect(result.errors.join).not_to match(/trial|subscri/i)
  end

  it "gives demo accounts no live interview budget, with a plain refusal" do
    expect(Interviews::LiveAllowance.remaining_microdollars(demo)).to eq(0)
    expect(Interviews::LiveAllowance.start_refusal(demo)).to eq(Interviews::LiveAllowance::DEMO_UNAVAILABLE)
    expect(Interviews::LiveAllowance.start_refusal(trial_user)).to be_nil
  end

  it "still lets demo accounts start turn-based interview work" do
    expect(AiUsage::CheckAiTaskAllowanceService.call(user: demo, interview: true)).to be_success
  end
end
