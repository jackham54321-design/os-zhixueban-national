"""Synthetic privacy regressions for derived conversation answers."""
from dataclasses import replace
import json
import shutil
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import select
from test_course_agent_service import ask, key, response
from test_course_agent_service import setup_agent as setup_agent

from os_agent_system.core.database import Database
from os_agent_system.core.security import Principal, RoleAssignment
from os_agent_system.core.types import utc_now
from os_agent_system.modules.ai.models import AiInteraction
from os_agent_system.modules.content.models import Course, CoursePathContentBinding, Enrollment, Role, User, UserRole
from os_agent_system.modules.identity.models import AccessToken
from os_agent_system.modules.learning.models import LearningSession, StageAttempt
from os_agent_system.modules.pilot.models import PilotConsentEvent
from os_agent_system.modules.qa.course_agent_authority import CourseAgentError
from os_agent_system.modules.qa.course_agent_service import CourseAgentService


@pytest.mark.parametrize("kind", ["memory", "conversation"])
def test_forget_status_and_replay_require_an_owned_exact_tombstone(setup_agent, kind):
    service, actor, page, gateway = setup_agent
    gateway.responses = [response(), response(memory="合成记忆")]
    answer = service.answer(actor, ask(page, "合成提问"), key())
    memory_id = service.memories(actor, page)["items"][0]["id"]
    target = memory_id if kind == "memory" else answer["conversation_id"]
    other = answer["conversation_id"] if kind == "memory" else memory_id
    assert service.privacy_forget_status(actor, page, target, kind) == {"confirmed": False}
    with pytest.raises(CourseAgentError) as wrong_kind:
        service.privacy_forget_status(actor, page, other, kind)
    assert wrong_kind.value.status == 404
    with pytest.raises(CourseAgentError):
        service.privacy_forget_status(actor, page.model_copy(update={"course_id": "wrong-course"}), target, kind)
    if kind == "memory":
        service.change_memory(actor, page, target, None)
    else:
        service.forget_conversation(actor, page, target)
    assert service.privacy_forget_status(actor, page, target, kind) == {"confirmed": True}
    old_page = page.model_copy(update={"content_version_id": "historical-version"})
    assert service.privacy_forget_status(actor, old_page, target, kind) == {"confirmed": True}
    head = service._journal().read(actor.user_id).head
    if kind == "memory":
        service.change_memory(actor, page, target, None)
    else:
        service.forget_conversation(actor, page, target)
    assert service._journal().read(actor.user_id).head == head


def test_forget_status_does_not_disclose_another_students_record(setup_agent, database):
    service, actor, page, gateway = setup_agent
    gateway.responses = [response(), response(memory="合成记忆")]
    service.answer(actor, ask(page), key())
    target = service.memories(actor, page)["items"][0]["id"]
    with database.session_factory.begin() as session:
        user = User(display_name="另一名合成学生")
        session.add(user)
        session.flush()
        role = session.scalar(select(Role).where(Role.code == "student"))
        assert role is not None
        session.add_all([
            Enrollment(user_id=user.id, course_id=page.course_id),
            UserRole(user_id=user.id, role_id=role.id, scope_type="course", scope_id=page.course_id),
            PilotConsentEvent(user_id=user.id, consent_version=service.settings.pilot_consent_version,
                              policy_sha256=service.settings.pilot_consent_policy_sha256,
                              decision="granted", adult_confirmed=True, recorded_via="synthetic"),
        ])
        token = AccessToken(user_id=user.id, label="synthetic", token_digest="f" * 64,
                            status="active", expires_at=utc_now() + timedelta(hours=1))
        session.add(token)
        session.flush()
        other = Principal(user.id, token.id, frozenset({"student"}),
                          (RoleAssignment("student", "course", page.course_id),))
    service.settings.global_qa_allowed_user_ids = [actor.user_id, other.user_id]
    recovery_statuses = []
    for identifier in (target, "00000000-0000-4000-8000-000000000000"):
        with pytest.raises(CourseAgentError) as caught:
            service.privacy_forget_status(other, page, identifier, "memory")
        assert caught.value.status == 404
        with pytest.raises(CourseAgentError) as caught:
            service.change_memory(other, page, identifier, None, historical_recovery=True)
        recovery_statuses.append(caught.value.status)
    assert recovery_statuses[0] == recovery_statuses[1]
    assert recovery_statuses[0] in (403, 404)
    assert service.privacy_forget_status(actor, page, target, "memory") == {"confirmed": False}
    service.settings.global_qa_memory_checkpoint_file = None
    for identifier in (target, "00000000-0000-4000-8000-000000000000"):
        with pytest.raises(CourseAgentError, match="global_qa_memory_not_configured"):
            service.privacy_forget_status(other, page, identifier, "memory")


def test_historical_recovery_rejects_revoked_token(setup_agent, database):
    service, actor, page, gateway = setup_agent
    gateway.responses = [response(), response(memory="合成记忆")]
    service.answer(actor, ask(page), key())
    target = service.memories(actor, page)["items"][0]["id"]
    with database.session_factory.begin() as session:
        session.get(AccessToken, actor.access_token_id).revoked_at = utc_now()
    with pytest.raises(CourseAgentError):
        service.privacy_forget_status(actor, page, target, "memory")
    with pytest.raises(CourseAgentError):
        service.change_memory(actor, page, target, None, historical_recovery=True)


@pytest.mark.parametrize("lost", ["row", "course_link"])
def test_authenticated_tombstone_confirms_forget_after_restored_row_is_missing(setup_agent, database, lost):
    service, actor, page, gateway = setup_agent
    gateway.responses = [response(), response(memory="合成记忆")]
    service.answer(actor, ask(page), key())
    target = service.memories(actor, page)["items"][0]["id"]
    service.change_memory(actor, page, target, None)
    with database.session_factory.begin() as session:
        row = session.get(AiInteraction, target)
        if lost == "row":
            session.delete(row)
        else:
            row.course_id = None
    assert service.privacy_forget_status(actor, page, target, "memory") == {"confirmed": True}


@pytest.mark.parametrize("kind", ["memory", "conversation"])
def test_historical_recovery_forgets_owned_items_after_a_path_is_disabled(setup_agent, kind):
    service, actor, page, gateway = setup_agent
    gateway.responses = [response(), response(memory="合成旧偏好")]
    answer = service.answer(actor, ask(page), key())
    memory = service.memories(actor, page)["items"][0]["id"]
    target = memory if kind == "memory" else answer["conversation_id"]
    historical = page.model_copy(update={"path_type": "final_review", "content_version_id": "old-version"})
    service.settings.school_final_local_bank_enabled = False
    service.settings.school_final_bank_enabled = False
    with pytest.raises(CourseAgentError):
        if kind == "memory":
            service.change_memory(actor, historical, target, None)
        else:
            service.forget_conversation(actor, historical, target)
    if kind == "memory":
        with pytest.raises(CourseAgentError):
            service.change_memory(actor, historical, target, "不得重发", historical_recovery=True)
        service.change_memory(actor, historical, target, None, historical_recovery=True)
    else:
        service.forget_conversation(actor, historical, target, historical_recovery=True)
    assert service.privacy_forget_status(actor, historical, target, kind) == {"confirmed": True}


def test_owner_can_recover_an_old_forget_after_global_assistant_is_disabled(setup_agent):
    service, actor, page, gateway = setup_agent
    gateway.responses = [response(), response(memory="合成旧偏好")]
    service.answer(actor, ask(page), key())
    target = service.memories(actor, page)["items"][0]["id"]
    service.settings.global_qa_enabled = False
    service.settings.global_qa_allowed_user_ids = []
    with pytest.raises(CourseAgentError, match="global_qa_not_enabled"):
        service.change_memory(actor, page, target, None)
    assert service.privacy_forget_status(actor, page, target, "memory") == {"confirmed": False}
    service.change_memory(actor, page, target, None, historical_recovery=True)
    assert service.privacy_forget_status(actor, page, target, "memory") == {"confirmed": True}


def test_owner_can_recover_own_privacy_request_after_course_archival(setup_agent, database):
    service, actor, page, gateway = setup_agent
    gateway.responses = [response(), response(memory="合成旧偏好")]
    service.answer(actor, ask(page), key())
    target = service.memories(actor, page)["items"][0]["id"]
    with database.session_factory.begin() as session:
        session.get(Course, page.course_id).status = "archived"
        enrollment = session.scalar(select(Enrollment).where(
            Enrollment.course_id == page.course_id, Enrollment.user_id == actor.user_id
        ))
        enrollment.status = "inactive"
    with pytest.raises(CourseAgentError):
        service.change_memory(actor, page, target, None)
    assert service.privacy_forget_status(actor, page, target, "memory") == {"confirmed": False}
    service.change_memory(actor, page, target, None, historical_recovery=True)
    assert service.privacy_forget_status(actor, page, target, "memory") == {"confirmed": True}


@pytest.mark.parametrize("forget_kind", ["conversation", "memory"])
@pytest.mark.parametrize("restore_database", [False, True])
def test_forgotten_context_cannot_reappear_via_other_conversation_or_request(
    setup_agent, database, tmp_path, forget_kind, restore_database,
):
    service, actor, page, gateway = setup_agent
    marker = "SYNTHETIC_FORGOTTEN_PRIVATE_CONTEXT"
    echoed = json.loads(response().text)
    echoed["paragraphs"][1]["text"] = marker
    gateway.responses = [
        response(), response(memory=f"合成记忆 {marker}"),
        replace(response(), text=json.dumps(echoed)),
    ]
    first = service.answer(actor, ask(page, "合成偏好"), key())
    later_key = key()
    later = service.answer(actor, ask(page, "合成追问"), later_key)
    assert later["conversation_id"] != first["conversation_id"]
    assert marker in str(service.conversation(actor, page, later["conversation_id"]))
    assert marker in str(service.request_status(actor, page, later_key))
    memory_id = service.memories(actor, page)["items"][0]["id"]
    backup = tmp_path / "before-context-forget.sqlite"
    database.engine.dispose()
    shutil.copyfile(Path(database.engine.url.database), backup)
    if forget_kind == "conversation":
        service.forget_conversation(actor, page, first["conversation_id"])
    else:
        service.change_memory(actor, page, memory_id, None)
    restored = None
    try:
        if restore_database:
            restored = Database(f"sqlite+pysqlite:///{backup}")
            service = CourseAgentService(restored.session_factory, gateway, service.settings)
        assert marker not in str(service.conversation(actor, page, later["conversation_id"]))
        assert marker not in str(service.request_status(actor, page, later_key))
        gateway.responses = [response()]
        fresh_key = key()
        fresh = service.answer(actor, ask(page, "新的独立问题"), fresh_key)
        assert service.request_status(actor, page, fresh_key)["status"] == "completed"
        assert service.conversation(actor, page, fresh["conversation_id"])["turns"]
    finally:
        if restored:
            restored.engine.dispose()


def test_forgetting_one_memory_keeps_its_original_source_turn_readable(setup_agent):
    service, actor, page, gateway = setup_agent
    gateway.responses = [response(), response(memory="合成偏好")]
    identifier = key()
    source = service.answer(actor, ask(page, "合成原始提问"), identifier)
    memory_id = service.memories(actor, page)["items"][0]["id"]
    service.change_memory(actor, page, memory_id, None)
    turns = service.conversation(actor, page, source["conversation_id"])["turns"]
    assert len(turns) == 1 and turns[0]["question"] == "合成原始提问"
    assert turns[0]["response"] is not None
    assert service.request_status(actor, page, identifier)["status"] == "completed"
    # A later, unrelated forget makes the old answer unverifiable again.
    service._journal().forget(actor.user_id, records=("different-memory",))
    assert service.conversation(actor, page, source["conversation_id"])["turns"] == []


def test_a_retried_source_turn_is_not_treated_as_the_original_answer(setup_agent):
    service, actor, page, gateway = setup_agent
    gateway.responses = [response(), response(memory="合成偏好")]
    source = service.answer(actor, ask(page, "合成原始提问"), key())
    memory_id = service.memories(actor, page)["items"][0]["id"]
    # A failed first attempt can create memory before retrying the same turn ID.
    with service.sessions.begin() as session:
        row = session.get(AiInteraction, source["turn_id"])
        row.attempt_count = 2
    service.change_memory(actor, page, memory_id, None)
    assert service.conversation(actor, page, source["conversation_id"])["turns"] == []


def test_forgetting_context_hides_old_derived_memory_and_prevents_resummarizing(setup_agent):
    service, actor, page, gateway = setup_agent
    marker = "SYNTHETIC_FORGOTTEN_DERIVED_MEMORY"
    gateway.responses = [response(), response(memory=f"合成记忆 {marker}"),
                         response(), response(memory=f"再次提及 {marker}")]
    source = service.answer(actor, ask(page, "原始合成问题"), key())
    derived = service.answer(actor, ask(page, f"引用了 {marker}"), key())
    assert marker in str(service.memories(actor, page))
    service.forget_conversation(actor, page, source["conversation_id"])
    assert marker not in str(service.memories(actor, page))
    before = len(gateway.requests)
    with pytest.raises(CourseAgentError, match="memory_changed"):
        service.summarize_memory(actor, page, derived["turn_id"])
    assert len(gateway.requests) == before


def test_stale_editor_cannot_restore_a_hidden_derived_memory(setup_agent):
    service, actor, page, gateway = setup_agent
    marker = "SYNTHETIC_STALE_EDITOR_PRIVATE_TEXT"
    gateway.responses = [response(), response(memory="合成源记忆"),
                         response(), response(memory=marker)]
    source = service.answer(actor, ask(page, "源问题"), key())
    service.answer(actor, ask(page, "可能引用源的问题"), key())
    hidden_id = next(item["id"] for item in service.memories(actor, page)["items"] if item["text"] == marker)
    service.forget_conversation(actor, page, source["conversation_id"])
    assert marker not in str(service.memories(actor, page))
    with pytest.raises(CourseAgentError, match="memory_changed"):
        service.change_memory(actor, page, hidden_id, marker)
    assert marker not in str(service.memories(actor, page))


def test_other_active_formal_path_blocks_full_answer_and_personal_memory(
    setup_agent, database, seeded_ids,
):
    service, actor, page, gateway = setup_agent
    gateway.responses = [response(), response(memory="合成测评前记忆"), response()]
    service.answer(actor, ask(page, "合成偏好"), key())
    with database.session_factory.begin() as session:
        binding = CoursePathContentBinding(course_id=page.course_id, path_type="exam_408", status="active",
                                           content_version_id=page.content_version_id)
        session.add(binding)
        session.flush()
        learning = LearningSession(user_id=actor.user_id, course_id=page.course_id,
                                   content_version_id=page.content_version_id, course_path_binding_id=binding.id)
        session.add(learning)
        session.flush()
        session.add(StageAttempt(session_id=learning.id, user_id=actor.user_id, course_id=page.course_id,
            content_version_id=page.content_version_id, course_path_binding_id=binding.id, path_type="exam_408",
            stage_source_id="SYNTHETIC", blueprint_source_id="SYNTHETIC", attempt_number=1,
            random_seed=1, question_source_ids=[]))
    calls = len(gateway.requests)
    with pytest.raises(CourseAgentError, match="assessment_hints_only"):
        service.answer(actor, ask(page, "给出完整解答", explanation="full"), key())
    with pytest.raises(CourseAgentError, match="assessment_hints_only"):
        service.memories(actor, page)
    assert len(gateway.requests) == calls
