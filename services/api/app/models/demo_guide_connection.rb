# One voice guide room a demo visitor opened (docs/architecture/demo-guide.md, phase 2). Rails
# authorizes it when the visitor joins; the guide agent then claims it, reports counted seconds and
# provider usage in heartbeats (each `heartbeat_sequence` applied once), records the tour stop it
# reached and ends it. A demo account has at most one connection that is not ended; a rejoin reuses
# it. Its provider bill is a `demo_guide_conversation` AI task (Demo::GuideBill); `unreported_seconds`
# is agent time no heartbeat reported, charged at a conservative rate (Demo::GuideAllowance).
class DemoGuideConnection < ApplicationRecord
  STATUSES = %w[authorized connected ended].freeze
  TOUR_STOPS = %w[welcome library saved_job job_resume interview_prep wrap_up].freeze
  END_REASONS = %w[completed ended_by_visitor visitor_left idle time_limit allowance disconnected failed].freeze

  belongs_to :user
  belongs_to :ai_task, optional: true # the connection's bill, opened when the agent claims it
  scope :open, -> { where.not(status: "ended") }
  validates :room_name, :authorized_at, presence: true
  validates :status, inclusion: { in: STATUSES }
  validates :current_tour_stop, inclusion: { in: TOUR_STOPS }, allow_nil: true
  validates :end_reason, inclusion: { in: END_REASONS }, allow_nil: true
  validates :billed_seconds, :unreported_seconds, numericality: { only_integer: true, greater_than_or_equal_to: 0 }
end
