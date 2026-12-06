# Retry turns may refer to the answer they replace through the existing owned-message key.
# Every other operation input condition and the composite ownership foreign key stay intact.
class AllowInterviewAnswerReplacement < ActiveRecord::Migration[8.1]
  PREPARATION = "(kind = 'preparation' AND question_id IS NULL AND message_id IS NULL AND recording_id IS NULL AND submission_key IS NULL)".freeze
  TURN = "(kind = 'turn' AND question_id IS NOT NULL AND submission_key IS NOT NULL AND request_fingerprint IS NOT NULL AND (recording_id IS NOT NULL OR transcription_mode = 'typed') AND expected_revision IS NOT NULL AND expected_revision >= 0)".freeze
  SPEECH = "(kind = 'speech' AND question_id IS NOT NULL AND message_id IS NOT NULL AND submission_key IS NULL)".freeze
  TRANSCRIPTION = "(kind = 'transcription' AND question_id IS NOT NULL AND recording_id IS NOT NULL AND expected_revision IS NOT NULL AND expected_revision >= 0 AND message_id IS NULL AND submission_key IS NULL)".freeze

  def up
    replace_constraint(TURN)
  end

  def down
    # Existing replacement turns require the expanded form and must not be erased by rollback.
    raise ActiveRecord::IrreversibleMigration if select_value("SELECT EXISTS (SELECT 1 FROM interview_session_operations WHERE kind = 'turn' AND message_id IS NOT NULL)")

    replace_constraint(TURN.sub(/\)\z/, " AND message_id IS NULL)"))
  end

  private

  def replace_constraint(turn)
    remove_check_constraint :interview_session_operations, name: "interview_session_operation_inputs"
    add_check_constraint :interview_session_operations, [ PREPARATION, turn, SPEECH, TRANSCRIPTION ].join(" OR "),
      name: "interview_session_operation_inputs"
  end
end
