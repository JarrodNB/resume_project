# Demo link factory: an active link with a unique code and the default daily cap.
# Use create(:user, :demo, demo_invite: invite) for a demo account made from it.
FactoryBot.define do
  factory :demo_invite do
    sequence(:code) { |n| "demo-link-#{n}" }
    label { "Resume link" }
  end
end
