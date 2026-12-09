# A demo link's visit record (DemoVisit).
FactoryBot.define do
  factory :demo_visit do
    demo_invite
    started_at { Time.current }
  end
end
