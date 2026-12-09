# Starts a demo from a demo link: checks the link, creates a fresh demo account holding Maya
# Okafor's made-up data, and counts the visit (with a DemoVisit record of how it goes, Demo::VisitLog). The controller then signs the browser in.
#
# A demo account is a normal confirmed User, so every scope and cost record applies (its AI caps
# are demo-specific: see AiUsage::DemoDailySpend). It gets a placeholder email on the reserved
# `.invalid` domain and a random password nobody is told, so only the browser session that started it can reach it. It lasts LIFETIME; its free
# trial ends at the same moment, it stops signing in (User#active_for_authentication?), and
# Demo::DeleteExpiredDemoAccountsService removes it after.
#
# Every reason a link can't be used (unknown, inactive, expired, out of accounts for today, or all
# links together out of accounts for today) gives the same failure, so the response never reveals which.
# The two daily caps are the link's `daily_account_limit` and DEMO_ACCOUNTS_PER_DAY across all links.
module Demo
  class StartDemoService < ApplicationService
    LIFETIME = 24.hours
    EMAIL_DOMAIN = "demo.careerdrafter.invalid"
    UNAVAILABLE = "This demo link isn't available."
    # One transaction-level advisory lock shared by every demo start (see #call).
    LOCK_KEY = "demo:start_demo"

    # @param code [Object] the link code from the request; anything but a String is unavailable
    def initialize(code:)
      @code = code
    end

    # Every demo start takes one shared transaction-level advisory lock before counting today's
    # demo accounts and creating the new one, so visits arriving together (on one link or many)
    # are counted one after another and can't pass either daily cap together. Demo traffic is
    # small, so serializing all starts costs nothing noticeable. The lock is released when the
    # transaction ends. Creation is one transaction: a failure leaves no half-made account and no
    # counted visit.
    # @return [ServiceResult] success with the new demo User, or failure with code :demo_link_unavailable
    def call
      invite = find_invite
      return unavailable unless invite

      ApplicationRecord.transaction do
        connection = ApplicationRecord.connection
        connection.execute("SELECT pg_advisory_xact_lock(hashtext(#{connection.quote(LOCK_KEY)}))")
        invite.reload
        now = Time.current
        return unavailable unless invite.usable_at?(now) && under_daily_limits?(invite, now)

        user = create_demo_user(invite, now)
        CopySampleDataService.call(user: user)
        invite.update!(visits_count: invite.visits_count + 1, last_visited_at: now)
        VisitLog.started(user: user, invite: invite, at: now)
        success(user)
      end
    end

    private

    def find_invite
      return unless @code.is_a?(String)

      code = @code.strip.downcase
      DemoInvite.find_by(code: code) if code.match?(DemoInvite::CODE_FORMAT) && code.length <= DemoInvite::CODE_MAX_LENGTH
    end

    # Counts demo accounts still in the table. That is all of today's: an account is deleted only
    # after its 24 hours, which is always a later UTC day, and a demo can't delete itself.
    def under_daily_limits?(invite, now)
      created_today = User.demo.where(created_at: now.utc.beginning_of_day..)
      created_today.where(demo_invite_id: invite.id).count < invite.daily_account_limit &&
        created_today.count < DEMO_ACCOUNTS_PER_DAY
    end

    def create_demo_user(invite, now)
      expires_at = now + LIFETIME
      user = User.new(email: "demo-#{SecureRandom.uuid}@#{EMAIL_DOMAIN}", password: SecureRandom.base58(40),
        demo_invite: invite, demo_expires_at: expires_at, trial_ends_at: expires_at)
      user.skip_confirmation!
      user.save!
      user
    end

    def unavailable
      failure([ UNAVAILABLE ], code: :demo_link_unavailable)
    end
  end
end
