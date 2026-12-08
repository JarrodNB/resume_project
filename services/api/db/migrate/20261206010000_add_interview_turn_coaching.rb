# Retains answer coaching and the proposed response until the candidate explicitly continues.
class AddInterviewTurnCoaching < ActiveRecord::Migration[8.1]
  def change
    add_column :interview_session_messages, :coaching, :jsonb, null: false, default: {}
    add_column :interview_session_operations, :pending_response, :jsonb, null: false, default: {}
    add_column :interview_session_operations, :continued_at, :datetime
  end
end
