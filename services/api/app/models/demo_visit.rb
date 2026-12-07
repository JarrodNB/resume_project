# One demo a link started: when it began, whether the visitor used the voice guide, how far the
# tour got and how it ended (docs/architecture/demo-guide.md, "Visits"). Demo::VisitLog keeps it up
# to date. It outlives the demo account (cleanup only clears `user_id`) and holds no personal data.
class DemoVisit < ApplicationRecord
  belongs_to :demo_invite
  belongs_to :user, optional: true

  validates :started_at, presence: true
  validates :last_stop, :furthest_stop, inclusion: { in: DemoGuideConnection::TOUR_STOPS }, allow_nil: true
  validates :guide_end_reason, inclusion: { in: DemoGuideConnection::END_REASONS }, allow_nil: true
  validates :guide_rooms_count, :guide_seconds, numericality: { only_integer: true, greater_than_or_equal_to: 0 }
end
