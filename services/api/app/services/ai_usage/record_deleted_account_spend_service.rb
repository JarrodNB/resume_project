# Description: Before an account is deleted, adds what its AI tasks and embedding requests cost
# (and a demo guide's charge for unreported time) to the anonymous daily totals in DeletedAccountAiSpend. The totals keep the day (UTC) and
# whether the spend counted toward the trial budget, whether the account was a demo, and nothing
# that identifies the user.
# Runs in the same transaction as the deletion, so the spend is kept if and only if the account goes.
module AiUsage
  class RecordDeletedAccountSpendService < ApplicationService
    def initialize(user:)
      @user = user
    end

    def call
      totals = Hash.new { |hash, key| hash[key] = { cost: 0, requests: 0 } }
      add_task_rows(totals)
      add_guide_floor_rows(totals)
      add_embedding_rows(totals)
      # Always write in the same order, so two accounts deleted at once can't wait on each other's rows.
      totals.sort_by { |(spend_date, counts_toward_trial_budget), _| [ spend_date, counts_toward_trial_budget ? 1 : 0 ] }.each do |(spend_date, counts_toward_trial_budget), amount|
        DeletedAccountAiSpend.add(spend_date: spend_date, counts_toward_trial_budget: counts_toward_trial_budget,
                                  cost_microdollars: amount[:cost], request_count: amount[:requests], demo: @user.demo?)
      end
      success(totals.size)
    end

    private

    # Task charges are only written under the user's lock, which the deletion already holds.
    # Unknown costs are not counted, the same as in the daily caps.
    def add_task_rows(totals)
      @user.ai_tasks.group(Arel.sql("created_at::date"), :counts_toward_trial_budget)
           .pluck(Arel.sql("created_at::date"), :counts_toward_trial_budget, Arel.sql("COALESCE(SUM(cost_microdollars), 0)"), Arel.sql("COUNT(*)"))
           .each { |spend_date, counts, cost, requests| add_to(totals, spend_date, counts, cost, requests) }
    end

    # Demo guide time no agent heartbeat reported is charged at a conservative rate outside the
    # ledger (Demo::GuideAllowance); keep it on its bill's day so the all-demo budget still sees it.
    def add_guide_floor_rows(totals)
      @user.demo_guide_connections.joins(:ai_task).where.not(unreported_seconds: 0)
           .group(Arel.sql("ai_tasks.created_at::date"), "ai_tasks.counts_toward_trial_budget")
           .pluck(Arel.sql("ai_tasks.created_at::date"), "ai_tasks.counts_toward_trial_budget", Arel.sql("SUM(demo_guide_connections.unreported_seconds)"))
           .each { |spend_date, counts, seconds| add_to(totals, spend_date, counts, Demo::GuideAllowance.floor_microdollars(seconds), 0) }
    end

    # Embedding charges are finalized on another connection that locks only the receipt, so lock the
    # receipts first: a charge being finalized then lands before this read, or finds nothing after the delete.
    def add_embedding_rows(totals)
      @user.ai_embedding_requests.order(:id).lock.pluck(:created_at, :counts_toward_trial_budget, :cost_microdollars)
           .each { |created_at, counts, cost| add_to(totals, created_at.utc.to_date, counts, cost.to_i, 1) }
    end

    def add_to(totals, spend_date, counts, cost, requests)
      totals[[ spend_date, counts ]][:cost] += cost
      totals[[ spend_date, counts ]][:requests] += requests
    end
  end
end
