# Stops new AI work for demo accounts once all demo accounts together have spent the demo budget
# today (UTC), so a leaked demo link can't run up cost. It is separate from the site-wide trial
# budget (AiUsage::SiteDailySpend): demo spend never counts there, so real trial users are never
# paused by demo visits, and real users' spend never counts here.
# A task or embedding is demo spend when its user is a demo account (that never changes for a
# user). Spend from demo accounts deleted since is kept in DeletedAccountAiSpend with `demo` set.
# Counts every kind of task, including live bills, though demo accounts get no live allowance.
# Cached briefly like the site total, so it can overshoot by what's spent in CACHE_TTL.
# Unknown costs add nothing, the same as the other caps.
module AiUsage
  module DemoDailySpend
    CACHE_TTL = 30.seconds

    def self.limit_reached?
      known_microdollars >= DEMO_DAILY_AI_BUDGET_MICRODOLLARS
    end

    def self.known_microdollars
      day_start = Time.now.utc.beginning_of_day
      Rails.cache.fetch("ai_usage/demo_daily_spend/#{day_start.to_date.iso8601}", expires_in: CACHE_TTL) do
        demo_users = User.demo.select(:id)
        AiTask.where(created_at: day_start.., user_id: demo_users).sum(:cost_microdollars) +
          AiEmbeddingRequest.where(created_at: day_start.., user_id: demo_users).sum(:cost_microdollars) +
          DeletedAccountAiSpend.where(spend_date: day_start.to_date, demo: true).sum(:cost_microdollars)
      end
    end
  end
end
