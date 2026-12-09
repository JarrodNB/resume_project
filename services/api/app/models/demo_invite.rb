# One shareable demo link, `/demo/<code>`. Each resume or application can get its own code so
# visits can be counted. `Demo::StartDemoService` decides whether a link can start a demo.
# Index:
#   - CODE_FORMAT: lowercase letters and digits in hyphen-separated words, e.g. `acme-2026`
#   - demo_users: demo accounts this link created (the database nulls their link if it is deleted)
#   - demo_visits: how each demo the link started went (outlives the demo accounts)
#   - usable_at?: active and not past its expiry
#   - code_with_random_suffix: a slug plus a random base36 suffix, so codes can't be guessed
class DemoInvite < ApplicationRecord
  CODE_FORMAT = /\A[a-z0-9]+(?:-[a-z0-9]+)*\z/
  CODE_MAX_LENGTH = 64
  SUFFIX_LENGTH = 6

  has_many :demo_users, class_name: "User", inverse_of: :demo_invite, dependent: nil
  has_many :demo_visits, dependent: nil # the database deletes them with the link

  validates :code, presence: true, uniqueness: true, length: { maximum: CODE_MAX_LENGTH },
    format: { with: CODE_FORMAT, message: "must be lowercase letters, digits and single hyphens" }
  validates :label, presence: true, length: { maximum: TextLimits::SHORT }
  validates :daily_account_limit, numericality: { only_integer: true, greater_than_or_equal_to: 0 }

  # `acme-2026` becomes e.g. `acme-2026-k7f3x2` (6 random base36 characters, about 2 billion options).
  def self.code_with_random_suffix(slug)
    suffix = SecureRandom.random_number(36**SUFFIX_LENGTH).to_s(36).rjust(SUFFIX_LENGTH, "0")
    slug.empty? ? suffix : "#{slug}-#{suffix}"
  end

  def usable_at?(time)
    active? && (expires_at.nil? || expires_at > time)
  end
end
