# One row per voice guide room a demo visitor opens (docs/architecture/demo-guide.md). The partial
# unique index keeps at most one open connection per demo account; a rejoin reuses it. The
# connection is deleted with its user, and its bill (an AI task) keeps its own row until then.
class CreateDemoGuideConnections < ActiveRecord::Migration[8.1]
  def change
    create_table :demo_guide_connections, id: :uuid do |t|
      t.references :user, type: :uuid, null: false, foreign_key: { on_delete: :cascade }, index: false
      t.references :ai_task, type: :uuid, foreign_key: { on_delete: :nullify }, index: { unique: true }
      t.string :room_name, null: false
      t.string :status, null: false, default: "authorized"
      t.datetime :authorized_at, null: false
      t.datetime :claimed_at
      t.datetime :last_heartbeat_at
      t.datetime :ended_at
      t.integer :heartbeat_sequence, null: false, default: 0
      t.integer :billed_seconds, null: false, default: 0
      t.string :current_tour_stop
      t.string :end_reason
      t.uuid :observation_id
      t.boolean :usage_gap, null: false, default: false
      # Seconds of agent time no heartbeat reported (an end by the visitor or recovery, or a takeover),
      # charged at the conservative per-second rate (Demo::GuideAllowance).
      t.integer :unreported_seconds, null: false, default: 0
      t.timestamps
    end
    add_index :demo_guide_connections, :room_name, unique: true
    add_index :demo_guide_connections, :observation_id, unique: true
    add_index :demo_guide_connections, :user_id, unique: true, where: "status <> 'ended'",
      name: "index_demo_guide_connections_one_open_per_user"
    add_index :demo_guide_connections, [ :user_id, :created_at ]
    add_check_constraint :demo_guide_connections, "status IN ('authorized', 'connected', 'ended')", name: "demo_guide_connection_status"
    add_check_constraint :demo_guide_connections, "billed_seconds >= 0", name: "demo_guide_connection_billed_seconds"
    add_check_constraint :demo_guide_connections, "heartbeat_sequence >= 0", name: "demo_guide_connection_heartbeat_sequence"
    add_check_constraint :demo_guide_connections, "unreported_seconds >= 0", name: "demo_guide_connection_unreported_seconds"
    add_check_constraint :demo_guide_connections,
      "current_tour_stop IS NULL OR current_tour_stop IN ('welcome', 'library', 'saved_job', 'job_resume', 'interview_prep', 'wrap_up')",
      name: "demo_guide_connection_tour_stop"
    add_check_constraint :demo_guide_connections,
      "end_reason IS NULL OR end_reason IN ('completed', 'ended_by_visitor', 'visitor_left', 'idle', 'time_limit', 'allowance', 'disconnected', 'failed')",
      name: "demo_guide_connection_end_reason"
  end
end
