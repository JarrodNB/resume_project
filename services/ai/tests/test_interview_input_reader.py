"""Exercise owned live-claim DB reads as ai_reader without provider calls."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from psycopg.types.json import Jsonb

from database.interview_inputs import read_interview_input
from interviews.client import FAKE_CONFIGURATION, REAL_CONFIGURATION, Claim
from tests import test_career_library_reader as library_reader_tests
from tests.test_career_library_reader import _insert, _insert_user

admin_connection = library_reader_tests.admin_connection

pytestmark = pytest.mark.db


def seed(connection, *, saved_job=False):
    owner = _insert_user(connection, summary="Current career evidence")
    job = (
        _insert(
            connection,
            "jobs",
            user_id=owner,
            title="Current vacancy",
            description="Current job description",
        )
        if saved_job
        else None
    )
    now = datetime.now(UTC)
    session = _insert(
        connection,
        "interview_sessions",
        user_id=owner,
        status="preparing",
        execution_mode="real",
        execution_config=Jsonb(REAL_CONFIGURATION.model_dump()),
        preparation_kind="saved_job" if saved_job else "fictional_role",
        job_id=job,
        career_focus="engineering",
        setup_config=Jsonb({"question_count": 8}),
        expires_at=now + timedelta(days=1),
    )
    attempt = uuid4()
    operation = _insert(
        connection,
        "interview_session_operations",
        interview_session_id=session,
        kind="preparation",
        status="running",
        attempt_id=attempt,
        claim_generation=1,
        lease_expires_at=now + timedelta(minutes=1),
        execution_deadline=now + timedelta(minutes=2),
    )
    claim = Claim(
        operation_id=str(operation),
        kind="preparation",
        execution_mode="real",
        execution_config=REAL_CONFIGURATION,
        attempt_id=str(attempt),
        claim_generation=1,
        lease_expires_at=now + timedelta(minutes=1),
        execution_deadline=now + timedelta(minutes=2),
        payload={
            "version": 1,
            "user_id": str(owner),
            "interview_id": str(session),
            "setup": {"question_count": 8},
        },
    )
    return claim, job


def read_as_reader(connection, claim):
    with connection.transaction():
        connection.execute("SET LOCAL ROLE ai_reader")
        result = read_interview_input(connection, claim)
        connection.execute("RESET ROLE")
        return result


def test_preparation_reads_current_job_library_preferences_once(admin_connection):
    claim, job = seed(admin_connection, saved_job=True)
    admin_connection.execute(
        "UPDATE jobs SET description = %s WHERE id = %s", ("Edited current description", job)
    )
    _insert(
        admin_connection,
        "avoided_interview_questions",
        user_id=claim.payload.user_id,
        question_text="Avoid this question?",
        text_digest="synthetic",
    )
    hydrated = read_as_reader(admin_connection, claim)
    context = hydrated.payload.preparation_context
    assert context["job"]["description"] == "Edited current description"
    assert context["sources"][0]["text"] == "Current career evidence"
    assert context["avoided_questions"] == ["Avoid this question?"]


@pytest.mark.parametrize("wrong", ["owner", "attempt", "generation", "kind", "expired"])
def test_reader_rejects_wrong_owner_or_stale_claim(admin_connection, wrong):
    claim, _ = seed(admin_connection)
    if wrong == "owner":
        claim = claim.model_copy(
            update={"payload": claim.payload.model_copy(update={"user_id": str(uuid4())})}
        )
    elif wrong == "attempt":
        claim = claim.model_copy(update={"attempt_id": str(uuid4())})
    elif wrong == "kind":
        claim = claim.model_copy(update={"kind": "speech"})
    elif wrong == "generation":
        claim = claim.model_copy(update={"claim_generation": 2})
    else:
        admin_connection.execute(
            "UPDATE interview_session_operations SET lease_expires_at = now() - interval '1 second' WHERE id = %s",
            (claim.operation_id,),
        )
    with pytest.raises(ValueError, match="stale"):
        read_as_reader(admin_connection, claim)


def test_pending_saved_job_preparation_fails_when_job_deleted(admin_connection):
    claim, job = seed(admin_connection, saved_job=True)
    admin_connection.execute("DELETE FROM jobs WHERE id = %s", (job,))
    with pytest.raises(ValueError, match="saved job"):
        read_as_reader(admin_connection, claim)


def test_turn_reads_prepared_question_and_public_dialogue_after_sources_deleted(admin_connection):
    claim, job = seed(admin_connection, saved_job=True)
    connection = admin_connection
    session = claim.payload.interview_id
    question = _insert(
        connection,
        "interview_session_questions",
        interview_session_id=session,
        position=0,
        content="Prepared question?",
    )
    _insert(
        connection,
        "interview_session_messages",
        interview_session_id=session,
        question_id=question,
        kind="opening",
        content="Prepared question?",
        position=0,
        semantic_key="opening",
    )
    connection.execute("UPDATE interview_sessions SET status = 'active' WHERE id = %s", (session,))
    connection.execute("DELETE FROM jobs WHERE id = %s", (job,))
    connection.execute("UPDATE users SET summary = NULL WHERE id = %s", (claim.payload.user_id,))
    connection.execute(
        "UPDATE interview_session_operations SET kind = 'turn', question_id = %s, expected_revision = 0, submission_key = 'typed', request_fingerprint = 'fingerprint', transcription_mode = 'typed', candidate_transcript = 'Accepted reviewed answer' WHERE id = %s",
        (question, claim.operation_id),
    )
    claim = claim.model_copy(update={"kind": "turn"})
    hydrated = read_as_reader(connection, claim)
    assert hydrated.payload.question == "Prepared question?"
    assert hydrated.payload.candidate_transcript == "Accepted reviewed answer"
    assert hydrated.payload.current_dialogue[0].content == "Prepared question?"
    assert not hydrated.payload.personal_evidence().get("sources")


def retry_claim(connection, *, target_kind="answer", later_message=False, follow_up=True):
    """Reserve a retry of the last accepted answer to an exact saved follow-up."""
    claim, _ = seed(connection)
    session = claim.payload.interview_id
    previous = _insert(connection, "interview_session_questions", interview_session_id=session,
        position=0, content="Earlier core question?")
    for position, (kind, content) in enumerate([
        ("opening", "Earlier core question?"), ("answer", "Earlier retained answer")]):
        _insert(connection, "interview_session_messages", interview_session_id=session,
            question_id=previous, position=position, kind=kind, content=content,
            semantic_key=f"earlier-message-{position}")
    question = _insert(connection, "interview_session_questions", interview_session_id=session,
        position=1, content="Describe a project?")
    dialogue = [("opening", "Describe a project?")]
    if follow_up:
        dialogue += [("answer", "I repaired the scheduler."), ("follow_up", "How did you check the result?")]
    dialogue.append((target_kind, "Replaced answer marker"))
    target = None
    for position, (kind, content) in enumerate(dialogue):
        target = _insert(connection, "interview_session_messages", interview_session_id=session,
            question_id=question, position=position + 2, kind=kind, content=content,
            semantic_key=f"retry-message-{position}",
            coaching=Jsonb({"example_answer": "Private coaching marker"}) if kind == "answer" else Jsonb({}))
    if later_message:
        _insert(connection, "interview_session_messages", interview_session_id=session,
            question_id=question, position=len(dialogue) + 2, kind="follow_up", content="A later prompt?", semantic_key="later-prompt")
    connection.execute("UPDATE interview_sessions SET status='active', revision=3, current_question_position=1 WHERE id=%s", (session,))
    connection.execute(
        """UPDATE interview_session_operations SET kind='turn', question_id=%s, message_id=%s,
        expected_revision=3, submission_key='retry', request_fingerprint='retry-fingerprint',
        transcription_mode='typed', candidate_transcript='Replacement answer marker' WHERE id=%s""",
        (question, target, claim.operation_id))
    return claim.model_copy(update={"kind": "turn"})


@pytest.mark.parametrize("follow_up", [False, True])
def test_retry_reads_exact_prompt_without_the_answer_being_replaced(admin_connection, follow_up):
    hydrated = read_as_reader(admin_connection, retry_claim(admin_connection, follow_up=follow_up))
    expected = [("opening", "Describe a project?")]
    if follow_up:
        expected += [("answer", "I repaired the scheduler."), ("follow_up", "How did you check the result?")]
    assert [(message.kind, message.content) for message in hydrated.payload.current_dialogue] == expected
    assert [message.content for message in hydrated.payload.earlier_dialogue.groups[0].messages] == [
        "Earlier core question?", "Earlier retained answer"]
    assert hydrated.payload.candidate_transcript == "Replacement answer marker"


@pytest.mark.parametrize("follow_up,accepted_answers,answer_cap,final_answer", [
    (False, 1, 2, False),
    (True, 2, 3, False),
    (True, 2, 2, True),
])
def test_retry_preserves_the_answer_slot_when_computing_final_answer(
    admin_connection, follow_up, accepted_answers, answer_cap, final_answer,
):
    claim = retry_claim(admin_connection, follow_up=follow_up)
    admin_connection.execute("UPDATE interview_sessions SET answer_cap=%s WHERE id=%s",
        (answer_cap, claim.payload.interview_id))
    admin_connection.execute("UPDATE interview_session_questions SET accepted_answer_count=%s WHERE interview_session_id=%s AND position=1",
        (accepted_answers, claim.payload.interview_id))
    hydrated = read_as_reader(admin_connection, claim)
    assert hydrated.payload.final_answer is final_answer
    assert "Replaced answer marker" not in str(hydrated.payload)
    assert "Private coaching marker" not in str(hydrated.payload)


@pytest.mark.parametrize("target_kind,later_message", [("follow_up", False), ("answer", True)])
def test_retry_rejects_nonanswer_or_no_longer_current_targets(admin_connection, target_kind, later_message):
    claim = retry_claim(admin_connection, target_kind=target_kind, later_message=later_message)
    with pytest.raises(ValueError, match="Retry answer unavailable"):
        read_as_reader(admin_connection, claim)


def test_speech_reads_only_its_exact_saved_message(admin_connection):
    claim, _ = seed(admin_connection)
    session = claim.payload.interview_id
    question = _insert(
        admin_connection,
        "interview_session_questions",
        interview_session_id=session,
        position=0,
        content="Main question?",
    )
    message = _insert(
        admin_connection,
        "interview_session_messages",
        interview_session_id=session,
        question_id=question,
        kind="follow_up",
        content="Exact follow-up?",
        acknowledgement="A grounded acknowledgement.",
        position=0,
        semantic_key="speech",
    )
    admin_connection.execute(
        "UPDATE interview_session_operations SET kind='speech', question_id=%s, message_id=%s WHERE id=%s",
        (question, message, claim.operation_id),
    )
    result = read_as_reader(admin_connection, claim.model_copy(update={"kind": "speech"}))
    assert result.payload.text == "A grounded acknowledgement.\n\nExact follow-up?"
    assert result.payload.message_id == str(message)


def test_reader_rejects_changed_saved_settings(admin_connection):
    claim, _ = seed(admin_connection)
    changed = claim.payload.setup.model_copy(update={"question_count": 12})
    with pytest.raises(ValueError, match="settings"):
        read_as_reader(
            admin_connection,
            claim.model_copy(
                update={"payload": claim.payload.model_copy(update={"setup": changed})}
            ),
        )


def test_turn_keeps_recent_whole_dialogue_groups_under_exact_budget(admin_connection):
    claim, _ = seed(admin_connection)
    session = claim.payload.interview_id
    questions = [
        _insert(
            admin_connection,
            "interview_session_questions",
            interview_session_id=session,
            position=index,
            content=title,
        )
        for index, title in enumerate(["Old?", "Recent?", "Current?"])
    ]
    for index, (question, title, answer) in enumerate(
        [
            (questions[0], "Old?", "x" * 12000),
            (questions[1], "Recent?", "y" * (12000 - len("Recent?"))),
        ]
    ):
        _insert(
            admin_connection,
            "interview_session_messages",
            interview_session_id=session,
            question_id=question,
            position=index * 2,
            kind="opening",
            content=title,
            semantic_key=f"opening-{index}",
        )
        _insert(
            admin_connection,
            "interview_session_messages",
            interview_session_id=session,
            question_id=question,
            position=index * 2 + 1,
            kind="answer",
            content=answer,
            semantic_key=f"answer-{index}",
        )
    _insert(
        admin_connection,
        "interview_session_messages",
        interview_session_id=session,
        question_id=questions[2],
        position=4,
        kind="opening",
        content="Current?",
        semantic_key="current",
    )
    admin_connection.execute(
        "UPDATE interview_sessions SET status='active', current_question_position=2 WHERE id=%s",
        (session,),
    )
    admin_connection.execute(
        "UPDATE interview_session_operations SET kind='turn', question_id=%s, expected_revision=0, submission_key='bounded', request_fingerprint='fingerprint', transcription_mode='typed', candidate_transcript='Current answer' WHERE id=%s",
        (questions[2], claim.operation_id),
    )
    result = read_as_reader(admin_connection, claim.model_copy(update={"kind": "turn"}))
    dialogue = result.payload.earlier_dialogue
    assert [group.question_position for group in dialogue.groups] == [1]
    assert dialogue.omitted_question_positions == [0]
    assert (
        sum(len(message.content) for group in dialogue.groups for message in group.messages)
        == 12000
    )


@pytest.mark.parametrize("skipped_followup", [False, True])
def test_reader_restores_public_groups_for_retained_twelve_question_sessions(
    admin_connection, skipped_followup
):
    claim, _ = seed(admin_connection)
    session = claim.payload.interview_id
    questions = [
        _insert(
            admin_connection,
            "interview_session_questions",
            interview_session_id=session,
            position=index,
            content=f"Prepared question {index}?",
            skipped_at=datetime.now(UTC) if skipped_followup and index == 0 else None,
        )
        for index in range(12)
    ]
    position = 0
    for index, question in enumerate(questions):
        _insert(
            admin_connection,
            "interview_session_messages",
            interview_session_id=session,
            question_id=question,
            position=position,
            kind="opening",
            content=f"Prepared question {index}?",
            semantic_key=f"opening-{index}",
        )
        position += 1
        if index < 11:
            _insert(
                admin_connection,
                "interview_session_messages",
                interview_session_id=session,
                question_id=question,
                position=position,
                kind="answer",
                content=f"Accepted answer {index}.",
                semantic_key=f"answer-{index}",
            )
            position += 1
        if skipped_followup and index == 0:
            _insert(
                admin_connection,
                "interview_session_messages",
                interview_session_id=session,
                question_id=question,
                position=position,
                kind="follow_up",
                content="Skipped unanswered follow-up?",
                semantic_key="skipped",
            )
            position += 1
    admin_connection.execute(
        "UPDATE interview_sessions SET status='active', current_question_position=11, setup_config=%s WHERE id=%s",
        (Jsonb({"question_count": 12}), session),
    )
    admin_connection.execute(
        "UPDATE interview_session_operations SET kind='turn', question_id=%s, expected_revision=0, submission_key='last-of-twelve', request_fingerprint='fingerprint', transcription_mode='typed', candidate_transcript='Last reviewed answer' WHERE id=%s",
        (questions[-1], claim.operation_id),
    )
    claim = claim.model_copy(
        update={
            "kind": "turn",
            "payload": claim.payload.model_copy(
                update={"setup": claim.payload.setup.model_copy(update={"question_count": 12})}
            ),
        }
    )
    result = read_as_reader(admin_connection, claim)
    assert result.payload.question == "Prepared question 11?"
    assert [group.question_position for group in result.payload.earlier_dialogue.groups] == list(
        range(11)
    )
    assert result.payload.earlier_dialogue.omitted_question_positions == []
    for index, group in enumerate(result.payload.earlier_dialogue.groups):
        assert [(m.kind, m.content) for m in group.messages] == [
            ("opening", f"Prepared question {index}?"),
            ("answer", f"Accepted answer {index}."),
        ]
    assert "Skipped unanswered follow-up?" not in str(result.payload)
    assert "not dialogue" not in str(result.payload)
    if skipped_followup:
        assert (
            admin_connection.execute(
                "SELECT content FROM interview_session_messages WHERE semantic_key='skipped' AND interview_session_id=%s",
                (session,),
            ).fetchone()["content"]
            == "Skipped unanswered follow-up?"
        )


def prior_questions(connection, claim, texts, *, job_id=None, preparation_kind=None, **overrides):
    """Save another session's prepared main questions without answers or provider work."""
    values = {
        "user_id": claim.payload.user_id, "status": "ready", "execution_mode": "real",
        "execution_config": Jsonb(REAL_CONFIGURATION.model_dump()),
        "preparation_kind": preparation_kind or ("saved_job" if job_id else "fictional_role"),
        "job_id": job_id, "expires_at": datetime.now(UTC) + timedelta(days=1),
    }
    values.update(overrides)
    session = _insert(connection, "interview_sessions", **values)
    questions = [_insert(connection, "interview_session_questions", interview_session_id=session,
        position=index, content=text) for index, text in enumerate(texts)]
    return session, questions


def test_preparation_receives_earlier_generic_main_questions(admin_connection):
    claim, _ = seed(admin_connection)
    prior_questions(admin_connection, claim, ["Earlier generic question?"])
    context = read_as_reader(admin_connection, claim).payload.preparation_context
    assert context["recent_questions"] == ["Earlier generic question?"]


@pytest.mark.parametrize("saved_job", [False, True])
def test_recent_history_is_owned_and_spans_every_job_and_role(admin_connection, saved_job):
    # Questions from other jobs and fictional roles count, so a new job does not repeat the same opener.
    claim, job = seed(admin_connection, saved_job=saved_job)
    prior_questions(admin_connection, claim, ["Same job?"], job_id=job,
        career_focus="A different focus", setup_config=Jsonb({"question_format": "screening"}))
    other_owner = _insert_user(admin_connection)
    prior_questions(admin_connection, claim, ["Other user?"], job_id=job, user_id=other_owner)
    other_job = _insert(admin_connection, "jobs", user_id=claim.payload.user_id, title="Other job")
    prior_questions(admin_connection, claim, ["Other job?"], job_id=other_job)
    prior_questions(admin_connection, claim, ["Deleted job?"], preparation_kind="saved_job")
    prior_questions(admin_connection, claim, ["Fictional role?"])
    _insert(admin_connection, "interview_session_questions",
        interview_session_id=claim.payload.interview_id, position=0, content="Current session?")
    prior_questions(admin_connection, claim, ["Purged content?"], job_id=job,
        content_purged_at=datetime.now(UTC))
    prior_questions(admin_connection, claim, ["Fixture content?"], job_id=job,
        execution_mode="fake", execution_config=Jsonb(FAKE_CONFIGURATION.model_dump()))
    recent = read_as_reader(admin_connection, claim).payload.preparation_context["recent_questions"]
    assert sorted(recent) == ["Deleted job?", "Fictional role?", "Other job?", "Same job?"]


def test_recent_history_limits_questions_and_orders_by_creation_with_stable_ties(admin_connection):
    claim, _ = seed(admin_connection)
    # Explicit ages order question batches; cap questions, not sessions.
    _, older = prior_questions(admin_connection, claim, [f"Old {i}?" for i in range(12)])
    _, newer = prior_questions(admin_connection, claim, [f"Recent {i}?" for i in range(12)])
    for ids, age in [(older, 2), (newer, 1)]:
        admin_connection.execute(
            "UPDATE interview_session_questions SET created_at = CURRENT_TIMESTAMP - %s * INTERVAL '1 day' WHERE id = ANY(%s)",
            (age, ids),
        )
    admin_connection.execute(
        "UPDATE interview_session_questions SET skipped_at=CURRENT_TIMESTAMP WHERE id=%s", (newer[0],)
    )
    expected = [f"Recent {i}?" for i in range(12)] + [f"Old {i}?" for i in range(8)]
    assert read_as_reader(admin_connection, claim).payload.preparation_context["recent_questions"] == expected
    assert read_as_reader(admin_connection, claim).payload.preparation_context["recent_questions"] == expected


def test_recent_history_keeps_expired_but_retained_prepared_questions(admin_connection):
    claim, _ = seed(admin_connection)
    prior_questions(admin_connection, claim, ["Still retained?"], status="expired",
        expires_at=datetime.now(UTC) - timedelta(days=1))
    assert read_as_reader(admin_connection, claim).payload.preparation_context["recent_questions"] == [
        "Still retained?"
    ]


def test_recent_history_is_empty_on_first_preparation(admin_connection):
    claim, _ = seed(admin_connection)
    assert read_as_reader(admin_connection, claim).payload.preparation_context["recent_questions"] == []


# The same cases as services/api/spec/services/interviews/final_answer_spec.rb, so both rules stay in step.
@pytest.mark.parametrize("accepted_answers,answer_cap,final_answer", [(0, 2, False), (1, 2, True), (1, 3, False), (2, 3, True)])
def test_turn_says_whether_this_answer_is_the_final_one_allowed(admin_connection, accepted_answers, answer_cap, final_answer):
    claim, _ = seed(admin_connection)
    connection = admin_connection
    session = claim.payload.interview_id
    question = _insert(connection, "interview_session_questions", interview_session_id=session, position=0,
                       content="Prepared question?", accepted_answer_count=accepted_answers)
    connection.execute("UPDATE interview_sessions SET status = 'active', answer_cap = %s WHERE id = %s", (answer_cap, session))
    connection.execute(
        "UPDATE interview_session_operations SET kind = 'turn', question_id = %s, expected_revision = 0, submission_key = 'typed', request_fingerprint = 'fingerprint', transcription_mode = 'typed', candidate_transcript = 'Reviewed answer' WHERE id = %s",
        (question, claim.operation_id),
    )
    hydrated = read_as_reader(connection, claim.model_copy(update={"kind": "turn"}))
    assert hydrated.payload.final_answer is final_answer
