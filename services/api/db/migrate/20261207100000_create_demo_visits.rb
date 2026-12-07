# One row per demo a link started, so an operator can see how each visit went
# (docs/architecture/demo-guide.md, "Visits"). The visit outlives its demo account: cleanup deletes
# the account and the database only clears `user_id`. It holds no personal data, only times, tour
# stops, the guide's end reason and counted seconds. Deleting a link deletes its visits.
class CreateDemoVisits < ActiveRecord::Migration[8.1]
  STOPS = "'welcome', 'library', 'saved_job', 'job_resume', 'interview_prep', 'wrap_up'".freeze

  def change
    create_table :demo_visits, id: :uuid do |t|
      t.references :demo_invite, type: :uuid, null: false, foreign_key: { on_delete: :cascade }, index: false
      t.references :user, type: :uuid, foreign_key: { on_delete: :nullify }, index: { unique: true }
      t.datetime :started_at, null: false
      t.datetime :guide_started_at
      t.integer :guide_rooms_count, null: false, default: 0
      t.string :last_stop
      t.string :furthest_stop
      t.string :guide_end_reason
      t.integer :guide_seconds, null: false, default: 0
      t.timestamps
    end
    add_index :demo_visits, [ :demo_invite_id, :started_at ]
    add_check_constraint :demo_visits, "guide_rooms_count >= 0", name: "demo_visit_guide_rooms_count"
    add_check_constraint :demo_visits, "guide_seconds >= 0", name: "demo_visit_guide_seconds"
    add_check_constraint :demo_visits, "last_stop IS NULL OR last_stop IN (#{STOPS})", name: "demo_visit_last_stop"
    add_check_constraint :demo_visits, "furthest_stop IS NULL OR furthest_stop IN (#{STOPS})", name: "demo_visit_furthest_stop"
  end
end
