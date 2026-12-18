# Demo link codes are lowercase slugs, unique, and usable only while active and unexpired.
require "rails_helper"

RSpec.describe DemoInvite do
  it "accepts lowercase hyphenated codes and rejects anything else" do
    expect(build(:demo_invite, code: "acme-2026")).to be_valid
    [ "Acme-2026", "acme_2026", "-acme", "acme--2026", "acme 2026", "", "a" * 65 ].each do |code|
      expect(build(:demo_invite, code: code)).not_to be_valid, code
    end
  end

  it "keeps codes unique" do
    create(:demo_invite, code: "acme-2026")
    expect(build(:demo_invite, code: "acme-2026")).not_to be_valid
  end

  it "defaults to an active link with a daily cap of 5 and no visits" do
    invite = create(:demo_invite)
    expect(invite).to have_attributes(active: true, daily_account_limit: 5, visits_count: 0, expires_at: nil)
  end

  it "adds a random base36 suffix to a slug, giving a valid code" do
    codes = Array.new(20) { described_class.code_with_random_suffix("acme-2026") }
    expect(codes).to all(match(/\Aacme-2026-[a-z0-9]{6}\z/))
    expect(codes.uniq.size).to be > 1
    expect(build(:demo_invite, code: codes.first)).to be_valid
  end

  it "is usable only while active and before its expiry" do
    now = Time.current
    expect(build(:demo_invite).usable_at?(now)).to be(true)
    expect(build(:demo_invite, active: false).usable_at?(now)).to be(false)
    expect(build(:demo_invite, expires_at: now).usable_at?(now)).to be(false)
    expect(build(:demo_invite, expires_at: now + 1.minute).usable_at?(now)).to be(true)
  end

  it "leaves its demo accounts in place, unlinked, when deleted" do
    invite = create(:demo_invite)
    user = create(:user, :demo, demo_invite: invite)
    invite.destroy!
    expect(user.reload.demo_invite_id).to be_nil
  end
end
