# Marks temporary demo accounts. `demo_expires_at` is when the account stops signing in and the
# cleanup job deletes it (null for real accounts); `demo_invite_id` is the link that made it,
# nulled if the link is deleted. Deleted accounts' daily AI spend totals also record whether they
# came from a demo, so the all-demo daily budget still counts a demo deleted earlier the same day.
class AddDemoFieldsToUsers < ActiveRecord::Migration[8.1]
  def change
    add_column :users, :demo_expires_at, :datetime
    add_index :users, :demo_expires_at
    add_reference :users, :demo_invite, type: :uuid, foreign_key: { on_delete: :nullify }, index: true

    add_column :deleted_account_ai_spends, :demo, :boolean, null: false, default: false
    remove_index :deleted_account_ai_spends, [ :spend_date, :counts_toward_trial_budget ],
      name: "index_deleted_account_ai_spends_on_day_and_budget", unique: true
    add_index :deleted_account_ai_spends, [ :spend_date, :counts_toward_trial_budget, :demo ],
      name: "index_deleted_account_ai_spends_on_day_and_budget", unique: true
  end
end
