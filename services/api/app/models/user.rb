# An account holder authenticated by Devise and server-side browser sessions.
# New passwords use Devise's length and offline common-password checks plus bcrypt's byte limit;
# existing passwords stay usable until the account holder chooses a replacement.
# Index:
#   - profile columns: name, contact_email, phone, location, links, summary
#   - include_summary: default for new resumes; never changes existing resume output
#   - resume_section_order: default section order for new resumes and the library page; never
#     changes existing resume output. Empty means the standard order.
#   - career library: experiences, projects, educations (most recent first), certifications (issued date), skills (by position),
#     career_contexts (answers the user added from gap analysis, by created_at)
#   - jobs, resumes, ai_tasks, ai_task_outcomes, interview_question_sets, interview_sessions, chat_conversations
#   - library_embeddings: vectors of the career library entries (derived data)
#   - trial_ends_at: end of the free trial; billing_subscription: the paid plan (see Billing::ResolvePlanService)
#   - daily_ai_spend_cap_microdollars: operator override of the daily AI spend cap size; does not grant access
#   - demo_expires_at / demo_invite: set only on temporary demo accounts (see Demo::StartDemoService);
#     demo accounts never receive email and stop authenticating once demo_expires_at passes;
#     demo_guide_connections are their voice guide rooms (DemoGuideConnection)
class User < ApplicationRecord
  include ScreenedFields
  screenable_fields %w[summary]
  devise :database_authenticatable, :registerable, :validatable, :uncommon_password, :confirmable, :recoverable

  has_many :experiences, -> { most_recent_first }, dependent: :destroy
  has_many :projects, -> { most_recent_first }, dependent: :destroy
  has_many :educations, -> { most_recent_first }, dependent: :destroy
  has_many :certifications, -> { order(Arel.sql("issued_date DESC NULLS LAST"), :position, :id) }, dependent: :destroy
  has_many :skills, -> { order(:position) }, dependent: :destroy
  has_many :career_contexts, -> { order(:created_at) }, dependent: :destroy
  has_many :chat_conversations, dependent: :destroy
  has_many :jobs, dependent: :destroy
  has_many :resumes, dependent: :destroy
  has_many :avoided_interview_questions, dependent: :destroy
  has_many :interview_question_sets, -> { order(created_at: :desc, id: :desc) }, dependent: :destroy
  has_many :interview_sessions, -> { order(created_at: :desc, id: :desc) }, dependent: :destroy
  has_many :ai_task_outcomes, dependent: :delete_all
  # Runs before the dependent deletes below remove the rows it reads.
  before_destroy :keep_ai_spend_totals, prepend: true
  # Removed before the AI tasks their bills point at.
  has_many :demo_guide_connections, dependent: :delete_all
  has_many :ai_tasks, dependent: :destroy
  has_many :ai_embedding_requests, dependent: :delete_all
  has_many :library_embeddings, dependent: :delete_all
  has_one :billing_subscription, dependent: :delete
  belongs_to :demo_invite, optional: true, inverse_of: :demo_users

  scope :demo, -> { where.not(demo_expires_at: nil) }

  validates :include_summary, inclusion: { in: [ true, false ] }

  validates :name, :contact_email, :phone, :location, length: { maximum: TextLimits::SHORT }
  validates :summary, length: { maximum: TextLimits::PROSE }
  validate :links_within_limits
  validate :link_urls_are_web_addresses, if: :links_changed?
  validate :resume_section_order_lists_each_section_once
  validate :password_safe_for_bcrypt

  # The saved section order, with any section type added after it was saved at the end.
  def ordered_resume_section_types
    saved = resume_section_order & ResumeSection::ORDERABLE_TYPES
    saved + (ResumeSection::ORDERABLE_TYPES - saved)
  end

  # bcrypt cannot hash NUL bytes or non-text input. Keep invalid values for validation without
  # calling its eager hasher; ordinary passwords still use Devise unchanged.
  def password=(value)
    return @password = value unless value.nil? || (value.is_a?(String) && !value.include?("\0"))

    super
  end

  # Malformed credentials get the same failed-login result as any incorrect password.
  def valid_password?(value)
    return false unless value.is_a?(String) && !value.include?("\0")

    super
  end

  # A temporary demo account made from a demo link. It has a placeholder email and no known password.
  def demo? = demo_expires_at.present?

  # A demo account whose 24 hours are up. It can't sign in any more, though the cleanup job may not
  # have deleted it yet.
  def demo_ended?(now = Time.current) = demo? && demo_expires_at <= now

  # Devise asks this on every request that resolves a session (and so does
  # BrowserSessions::ResolveSessionIdentityService for HTTP and ActionCable), so an ended demo is
  # signed out everywhere the moment it expires.
  def active_for_authentication?
    super && !demo_ended?
  end

  def inactive_message
    demo_ended? ? :demo_ended : super
  end

  # Standard Devise integration: Rails owns asynchronous delivery and retries, not the AI queues.
  # Demo accounts have a placeholder address that must never be mailed.
  def send_devise_notification(notification, *args)
    return if demo?

    devise_mailer.send(notification, self, *args).deliver_later
  end

  private

  def password_safe_for_bcrypt
    return if password.nil?
    unless password.is_a?(String)
      errors.add(:password, "must be text")
      return
    end
    return unless password_required?

    errors.add(:password, "cannot contain a null character") if password.include?("\0")
    if password.bytesize > 72
      errors.add(:password, "must be 72 bytes or fewer (some characters use more than one byte)")
    end
  end

  # devise-uncommon_password 0.4.9 assumes a value on new records; let Devise's
  # presence/type validations report malformed passwords instead of raising on downcase.
  def not_common_password
    super if password.is_a?(String)
  end

  # Contact is left out because it is always the header. Empty restores the standard order.
  def resume_section_order_lists_each_section_once
    return if resume_section_order.empty? || resume_section_order.sort == ResumeSection::ORDERABLE_TYPES.sort

    errors.add(:resume_section_order, "must list each section exactly once")
  end

  # Caps how many links the profile holds and how long each one is.
  def links_within_limits
    return unless links.is_a?(Array)

    errors.add(:base, "You can save up to #{TextLimits::MAX_LINKS} links") if links.size > TextLimits::MAX_LINKS
    invalid_shape = links.any? do |link|
      link.is_a?(String) ? link.blank? : !link.is_a?(Hash) || link["label"].blank? || link["url"].blank?
    end
    errors.add(:links, "must include a label and URL") if invalid_shape
    too_long = links.any? do |link|
      values = link.is_a?(Hash) ? [ link["label"], link["url"] ] : [ link ]
      values.any? { |value| value.to_s.length > TextLimits::SHORT }
    end
    errors.add(:links, "is too long (maximum is #{TextLimits::SHORT} characters)") if too_long
  end

  # Keeps the account's AI cost as anonymous daily totals, so deleting it can't reset the
  # site-wide trial budget. See AiUsage::RecordDeletedAccountSpendService.
  def keep_ai_spend_totals
    AiUsage::RecordDeletedAccountSpendService.call(user: self)
  end

  # Link addresses are opened from the app and put into exported resumes, so only web addresses
  # (see WebAddress) are saved. Only checked when links change, so older saved data never
  # blocks an unrelated save.
  def link_urls_are_web_addresses
    return unless links.is_a?(Array)

    unsafe = links.any? { |link| link.is_a?(Hash) && !WebAddress.valid?(link["url"]) }
    errors.add(:links, "must use web addresses that start with http:// or https://") if unsafe
  end
end
