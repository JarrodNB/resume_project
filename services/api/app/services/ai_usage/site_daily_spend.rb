# Stops new trial-user AI work once the trial users' combined known spend today (UTC) reaches a
# site-wide limit, so a wave of fake signups can't run up an unbounded bill. Paying subscribers are
# never blocked by it, and their spend does not count toward the total. Demo accounts don't count
# either: they have their own all-demo budget (AiUsage::DemoDailySpend), so demo visits can never
# pause AI for real trial users.
# Each receipt keeps its plan classification from creation, including after cancellation or upgrade.
# Counts general AI, spoken interviews and background embeddings, because all of them are billed.
# Spend from accounts deleted since is kept as anonymous daily totals (DeletedAccountAiSpend), so deleting an
# account does not reset the total.
# Embedding jobs are counted but never refused: they are derived data with no user waiting on them.
# The total is cached briefly because this runs under a lock on the user row, so it can overshoot
# by what's spent in CACHE_TTL. Unknown costs add nothing, the same as per-user daily caps.
module AiUsage
  module SiteDailySpend
    CACHE_TTL = 30.seconds

    # Capture this once when work starts; later plan changes must not move its costs.
    def self.counts_user?(user)
      !user.demo? && !BillingSubscription.paid.exists?(user_id: user.id)
    end

    def self.limit_reached?
      known_microdollars >= SITE_DAILY_AI_BUDGET_MICRODOLLARS
    end

    def self.known_microdollars
      day_start = Time.now.utc.beginning_of_day
      Rails.cache.fetch("ai_usage/site_daily_spend/#{day_start.to_date.iso8601}", expires_in: CACHE_TTL) do
        AiTask.where(created_at: day_start..).where(counts_toward_trial_budget: true).sum(:cost_microdollars) +
          AiEmbeddingRequest.where(created_at: day_start..).where(counts_toward_trial_budget: true).sum(:cost_microdollars) +
          DeletedAccountAiSpend.where(spend_date: day_start.to_date, counts_toward_trial_budget: true).sum(:cost_microdollars)
      end
    end
  end
end
