from __future__ import annotations

from uuid import uuid4

import pytest
from sqlalchemy import select
from test_course_agent_service import ask, key, response
from test_course_agent_service import setup_agent as setup_agent

from os_agent_system.core.types import utc_now
from os_agent_system.modules.ai.gateway import DisabledModelGateway
from os_agent_system.modules.content.models import Course, CoursePathContentBinding, User, UserRole
from os_agent_system.modules.identity.models import AccessToken
from os_agent_system.modules.learning.models import LearningSession, StageAttempt
from os_agent_system.modules.qa.course_agent_hybrid import (
    ScopedHybridRetriever,
    UnavailableRetriever,
)
from os_agent_system.modules.qa.course_agent_notice import NOTICE_SHA256

ROOT = "/api/v1/learning/global-qa"


@pytest.fixture
def wired(setup_agent, client):
    service, actor, page, gateway = setup_agent
    client.app.state.model_gateway = gateway
    return service, actor, page, gateway, client


def test_http_answer_recovery_and_same_key_replay(wired):
    _service, _actor, page, gateway, client = wired
    request_id = key()
    payload = ask(page).model_dump()
    result = client.post(ROOT + "/ask", json=payload, headers={"Idempotency-Key": request_id})
    assert result.status_code == 200, result.text
    replay = client.post(ROOT + "/ask", json=payload, headers={"Idempotency-Key": request_id})
    assert replay.json() == result.json()
    status = client.post(
        ROOT + f"/requests/{request_id.removeprefix('gqa:')}/read", json={"page": page.model_dump()}
    )
    assert status.status_code == 200, status.text
    assert status.json()["turn"]["response"] == result.json()
    assert len(gateway.requests) == 2


def test_http_answer_uses_the_configured_hybrid_retriever(wired):
    _service, _actor, page, gateway, client = wired

    class Encoder:
        def __init__(self):
            self.encoded_documents = []

        def encode(self, texts, *, query=False, batch_size=8):
            if not query:
                self.encoded_documents.extend(texts)
            return [(1.0, 0.0)] * len(texts)

    encoder = Encoder()
    client.app.state.course_agent_retriever = ScopedHybridRetriever(
        encoder, minimum_similarity=0.1
    )
    result = client.post(
        ROOT + "/ask", json=ask(page).model_dump(), headers={"Idempotency-Key": key()}
    )
    assert result.status_code == 200, result.text
    assert result.json()["citations"]
    assert any("KP-01-001" in text for text in encoder.encoded_documents)
    assert all("KP-99-001" not in text for text in encoder.encoded_documents)
    assert len(gateway.requests) == 2


def test_unavailable_retriever_does_not_break_context_or_fallback(wired):
    _service, _actor, page, gateway, client = wired
    client.app.state.course_agent_retriever = UnavailableRetriever()
    assert client.post(ROOT + "/context", json={"page": page.model_dump()}).status_code == 200
    result = client.post(
        ROOT + "/ask", json=ask(page).model_dump(), headers={"Idempotency-Key": key()}
    )
    assert result.status_code == 503
    assert result.json()["detail"]["code"] == "global_qa_temporarily_unavailable"
    assert gateway.requests == []


def test_disabled_feature_invalid_identity_and_new_notice_gate(wired):
    service, actor, page, gateway, client = wired
    body = {"page": page.model_dump()}
    assert (
        client.post(
            ROOT + "/context", json=body, headers={"Authorization": "Bearer invalid-fixture"}
        ).status_code
        == 401
    )
    service.settings.global_qa_enabled = False
    assert client.post(ROOT + "/context", json=body).status_code == 404
    service.settings.global_qa_enabled = True
    service.consent(actor, page, NOTICE_SHA256, False)
    assert not client.post(ROOT + "/context", json=body).json()["consented"]
    assert (
        client.post(
            ROOT + "/ask", json=ask(page).model_dump(), headers={"Idempotency-Key": key()}
        ).status_code
        == 403
    )
    assert (
        client.post(
            ROOT + "/consent", json={**body, "notice_sha256": "0" * 64, "granted": True}
        ).status_code
        == 409
    )
    assert gateway.requests == []


def test_disabled_provider_fails_safely_without_spending_or_creating_turn(wired):
    service, actor, page, _gateway, client = wired
    client.app.state.model_gateway = DisabledModelGateway()
    result = client.post(
        ROOT + "/ask", json=ask(page).model_dump(), headers={"Idempotency-Key": key()}
    )
    assert (
        result.status_code == 503
        and result.json()["detail"]["code"] == "global_qa_provider_not_configured"
    )
    assert service.conversations(actor, page)["items"] == []


def test_shared_body_without_opt_in_is_rejected_before_provider(wired):
    _, _, page, gateway, client = wired
    payload = {**ask(page).model_dump(), "shared_answer": "PRIVATE_BODY"}
    assert (
        client.post(ROOT + "/ask", json=payload, headers={"Idempotency-Key": key()}).status_code
        == 422
    )
    assert gateway.requests == []


def test_ongoing_formal_assessment_is_server_derived(wired, database):
    _service, actor, page, gateway, client = wired
    with database.session_factory.begin() as db:
        session = LearningSession(
            user_id=actor.user_id,
            course_id=page.course_id,
            content_version_id=page.content_version_id,
        )
        db.add(session)
        db.flush()
        binding = db.scalar(
            select(CoursePathContentBinding.id).where(
                CoursePathContentBinding.course_id == page.course_id
            )
        )
        db.add(
            StageAttempt(
                session_id=session.id,
                user_id=actor.user_id,
                course_id=page.course_id,
                content_version_id=page.content_version_id,
                course_path_binding_id=binding,
                path_type="beginner",
                stage_source_id=page.stage_source_id,
                blueprint_source_id="TB-01-1",
                attempt_number=1,
                random_seed=1,
                question_source_ids=["Q-0001"],
                composition_snapshot={},
            )
        )
    # Client says this is an ordinary page; the live server attempt still constrains full answers.
    result = client.post(
        ROOT + "/ask",
        json=ask(page, explanation="full").model_dump(),
        headers={"Idempotency-Key": key()},
    )
    assert (
        result.status_code == 403
        and result.json()["detail"]["code"] == "global_qa_assessment_hints_only"
    )
    assert gateway.requests == []


def test_context_revision_tracks_forget_consent_and_remote_assessment(wired, database):
    service, actor, page, gateway, client = wired

    def revision():
        result = client.post(ROOT + "/context", json={"page": page.model_dump()})
        assert result.status_code == 200
        value = result.json()["visibility_revision"]
        assert len(value) == 64 and all(c in "0123456789abcdef" for c in value)
        return value

    initial = revision()
    assert revision() == initial
    first = service.answer(actor, ask(page), key())
    before_forget = revision()
    service.forget_conversation(actor, page, first["conversation_id"])
    forgotten = revision()
    assert forgotten != before_forget
    service.consent(actor, page, NOTICE_SHA256, False)
    assert revision() != forgotten
    service.consent(actor, page, NOTICE_SHA256, True)
    before_attempt = revision()
    with database.session_factory.begin() as db:
        learning = LearningSession(
            user_id=actor.user_id, course_id=page.course_id,
            content_version_id=page.content_version_id,
        )
        db.add(learning)
        db.flush()
        binding = db.scalar(select(CoursePathContentBinding.id).where(
            CoursePathContentBinding.course_id == page.course_id
        ))
        attempt = StageAttempt(
            session_id=learning.id, user_id=actor.user_id, course_id=page.course_id,
            content_version_id=page.content_version_id, course_path_binding_id=binding,
            path_type="beginner", stage_source_id=page.stage_source_id,
            blueprint_source_id="TB-01-1", attempt_number=1, random_seed=1,
            question_source_ids=["Q-0001"], composition_snapshot={},
        )
        db.add(attempt)
        db.flush()
        attempt_id = attempt.id
    active = revision()
    assert active != before_attempt
    with database.session_factory.begin() as db:
        db.get(StageAttempt, attempt_id).completed_at = utc_now()
    assert revision() == before_attempt
    assert len(gateway.requests) == 2


def test_context_revision_tracks_all_active_bindings_only_for_this_student_and_course(
    wired, database
):
    _service, actor, page, _gateway, client = wired

    def revision():
        result = client.post(ROOT + "/context", json={"page": page.model_dump()})
        assert result.status_code == 200
        return result.json()["visibility_revision"]

    def add_attempt(db, user_id, course_id, binding_id, path_type, number):
        learning = LearningSession(
            user_id=user_id, course_id=course_id, content_version_id=page.content_version_id,
            course_path_binding_id=binding_id,
        )
        db.add(learning)
        db.flush()
        attempt = StageAttempt(
            session_id=learning.id, user_id=user_id, course_id=course_id,
            content_version_id=page.content_version_id, course_path_binding_id=binding_id,
            path_type=path_type, stage_source_id="STG-01-1", blueprint_source_id="TB-01-1",
            attempt_number=number, random_seed=1, question_source_ids=["Q-0001"],
            composition_snapshot={},
        )
        db.add(attempt)
        db.flush()
        return attempt.id

    initial = revision()
    with database.session_factory.begin() as db:
        current = db.scalar(select(CoursePathContentBinding).where(
            CoursePathContentBinding.course_id == page.course_id,
            CoursePathContentBinding.path_type == "course_current",
            CoursePathContentBinding.status == "active",
        ))
        other = CoursePathContentBinding(
            course_id=page.course_id, path_type="exam_408",
            content_version_id=page.content_version_id, status="active",
        )
        other_user = User(display_name="另一个合成学生")
        other_course = Course(code="OTHER-SYNTHETIC", title="另一个合成课程")
        db.add_all([other, other_user, other_course])
        db.flush()
        current_id, other_id = current.id, other.id
        add_attempt(db, other_user.id, page.course_id, other_id, "exam_408", 1)
        add_attempt(db, actor.user_id, other_course.id, None, "beginner", 1)
    assert revision() == initial

    with database.session_factory.begin() as db:
        active_current = add_attempt(db, actor.user_id, page.course_id, current_id, "beginner", 1)
    only_current = revision()
    assert only_current != initial
    with database.session_factory.begin() as db:
        active_other = add_attempt(db, actor.user_id, page.course_id, other_id, "exam_408", 1)
    both_bindings = revision()
    assert both_bindings != only_current
    with database.session_factory.begin() as db:
        duplicate_other = add_attempt(db, actor.user_id, page.course_id, other_id, "exam_408", 2)
    assert revision() == both_bindings
    with database.session_factory.begin() as db:
        db.get(StageAttempt, active_other).completed_at = utc_now()
    assert revision() == both_bindings
    with database.session_factory.begin() as db:
        db.get(StageAttempt, duplicate_other).completed_at = utc_now()
        legacy = add_attempt(db, actor.user_id, page.course_id, None, "final_review", 1)
    both_with_legacy = revision()
    assert both_with_legacy != both_bindings
    with database.session_factory.begin() as db:
        db.get(StageAttempt, legacy).completed_at = utc_now()
    assert revision() == only_current
    with database.session_factory.begin() as db:
        db.get(StageAttempt, active_current).completed_at = utc_now()
    assert revision() == initial


def test_late_model_response_is_not_returned_after_token_revocation(wired, database):
    _, actor, page, gateway, client = wired

    def revoke():
        with database.session_factory.begin() as db:
            db.get(AccessToken, actor.access_token_id).revoked_at = utc_now()

    gateway.on_generate = revoke
    result = client.post(
        ROOT + "/ask", json=ask(page).model_dump(), headers={"Idempotency-Key": key()}
    )
    assert result.status_code == 401
    assert "依据当前课程" not in result.text


def test_role_scope_is_loaded_fresh_instead_of_trusting_cached_principal(wired, database):
    _service, actor, page, _gateway, client = wired
    with database.session_factory.begin() as db:
        assignment = db.scalar(select(UserRole).where(UserRole.user_id == actor.user_id))
        assignment.scope_id = str(uuid4())
    assert client.post(ROOT + "/context", json={"page": page.model_dump()}).status_code == 403
    assert client.post(ROOT + "/courses", json={}).json()["items"] == []


def test_school_binding_and_legacy_bank_fail_closed(wired):
    service, _actor, page, gateway, client = wired
    final = {
        "course_id": page.course_id,
        "path_type": "final_review",
        "school_topic": "essential:os-functions",
    }
    service.settings.school_final_bank_enabled = True
    service.settings.school_final_course_id = page.course_id
    service.settings.school_final_bank_sha256 = "0" * 64
    assert client.post(ROOT + "/context", json={"page": final}).status_code == 503
    from os_agent_system.modules.learning.school_final_bank import BANK_SHA256

    service.settings.school_final_bank_sha256 = BANK_SHA256
    assert client.post(ROOT + "/context", json={"page": final}).status_code == 200
    final["school_question_id"] = "Q-0001"
    result = client.post(
        ROOT + "/ask",
        json={**ask(page).model_dump(), "page": final},
        headers={"Idempotency-Key": key()},
    )
    assert result.status_code == 422 and not gateway.requests


def test_manage_existing_records_after_switching_agent_off(wired):
    service, actor, page, gateway, client = wired
    gateway.responses = [response(), response(memory="偏好举例")]
    answered = service.answer(actor, ask(page), key())
    service.consent(actor, page, NOTICE_SHA256, False)
    body = {"page": page.model_dump()}
    assert client.post(ROOT + "/memories/list", json=body).status_code == 200
    assert client.post(ROOT + "/conversations/list", json=body).status_code == 200
    assert (
        client.post(
            ROOT + f"/conversations/{answered['conversation_id']}/forget", json=body
        ).status_code
        == 200
    )
    assert service.memories(actor, page)["items"] == []
