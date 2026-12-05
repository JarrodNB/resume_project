# Description: A demo voice guide room as Demo::JoinGuideService leaves it (authorized, not claimed yet).
FactoryBot.define do
  factory :demo_guide_connection do
    user { association :user, :demo }
    sequence(:room_name) { |n| "demo-guide-test-#{n}" }
    authorized_at { Time.current }
  end
end
