# One shareable demo link (`/demo/<code>`). Operators create and turn these off with the
# `demo:*` rake tasks. The daily cap limits how many demo accounts one link may create per
# UTC day; visits count every demo account the link started.
class CreateDemoInvites < ActiveRecord::Migration[8.1]
  def change
    create_table :demo_invites, id: :uuid do |t|
      t.string :code, null: false
      t.string :label, null: false
      t.boolean :active, null: false, default: true
      t.datetime :expires_at
      t.integer :daily_account_limit, null: false, default: 5
      t.integer :visits_count, null: false, default: 0
      t.datetime :last_visited_at
      t.timestamps
    end
    add_index :demo_invites, :code, unique: true
    add_check_constraint :demo_invites, "code = lower(code)", name: "demo_invites_code_lowercase"
    add_check_constraint :demo_invites, "daily_account_limit >= 0", name: "demo_invites_daily_account_limit_not_negative"
  end
end
