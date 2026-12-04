# Demo accounts can't change their password, start billing or receive any email; real accounts
# keep working as before.
require "rails_helper"

RSpec.describe "Demo account restrictions" do
  include ActiveJob::TestHelper

  let(:demo) { create(:user, :demo) }
  let(:gateway) { FakeStripeGateway.new }

  before { clear_enqueued_jobs }

  it "refuses a password change with a clear error" do
    result = Accounts::ChangePasswordService.call(user: demo, current_password: "a quiet orchard after rain",
      password: "a brand new evening lantern", password_confirmation: "a brand new evening lantern")

    expect(result).not_to be_success
    expect(result.code).to eq(:demo_account)
    expect(result.errors).to eq([ Accounts::ChangePasswordService::DEMO_REFUSED ])
    expect(demo.reload.valid_password?("a quiet orchard after rain")).to be(true)
  end

  it "refuses billing checkout and the billing portal without calling Stripe" do
    checkout = Billing::StartCheckoutService.call(user: demo, gateway: gateway)
    portal = Billing::StartPortalService.call(user: demo, gateway: gateway)

    [ checkout, portal ].each do |result|
      expect(result).not_to be_success
      expect(result.code).to eq(:demo_account)
      expect(result.errors).to eq([ Billing::BillingPage::DEMO_REFUSED ])
    end
    expect(FakeStripeGateway.customers_created).to be_empty
    expect(BillingSubscription.where(user: demo)).to be_empty
  end

  it "still lets a real account start checkout" do
    expect(Billing::StartCheckoutService.call(user: create(:user), gateway: gateway)).to be_success
  end

  it "sends no password reset email, answering as for an unknown address" do
    result = Accounts::RequestPasswordResetService.call(email: demo.email)

    expect(result).to be_success
    expect(enqueued_jobs.map { |job| job[:job] }).not_to include(AccountMailDeliveryJob)
    expect(demo.reload.reset_password_token).to be_nil
  end

  it "drops any Devise notification instead of mailing the placeholder address" do
    demo.send(:send_devise_notification, :confirmation_instructions, "token")
    expect(enqueued_jobs.map { |job| job[:job] }).not_to include(AccountMailDeliveryJob)
  end

  it "sends no trial-ending email, though the demo's trial ends within the window" do
    demo
    real = create(:user, trial_ends_at: 20.hours.from_now)

    Accounts::SendTrialEndingEmailsService.call

    expect(demo.reload.trial_ending_email_sent_at).to be_nil
    expect(real.reload.trial_ending_email_sent_at).to be_present
  end

  it "is left alone by the unverified-account cleanup" do
    demo.update_columns(created_at: 8.days.ago)
    Accounts::DeleteUnverifiedAccountsService.call
    expect(User.exists?(demo.id)).to be(true)
  end
end
