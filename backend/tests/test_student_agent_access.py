from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier

import pytest
from sqlalchemy import select
from test_course_agent_service import ask, key, response
from test_study_tools_api import PAGING, ROOT, record_counts, start_assessment
from test_study_tools_api import setup_agent as setup_agent
from test_study_tools_api import (
    test_prepare_returns_editable_conditions_without_running_or_remembering_them as check_prepare,
)

from os_agent_system.core.security import Principal, RoleAssignment
from os_agent_system.core.types import utc_now
from os_agent_system.modules.ai.models import AiInteraction
from os_agent_system.modules.content.models import (
    CoursePathContentBinding,
    Enrollment,
    Role,
    User,
    UserRole,
)
from os_agent_system.modules.identity.models import AccessToken, RateLimitWindow
from os_agent_system.modules.learning.models import LearningSession, StageAttempt
from os_agent_system.modules.pilot.models import PilotConsentEvent
from os_agent_system.modules.qa.course_agent_authority import CourseAgentError
from os_agent_system.modules.qa.course_agent_budget import reserve_site_budget
from os_agent_system.modules.qa.course_agent_notice import NOTICE_SHA256
from os_agent_system.modules.qa.course_agent_service import STATE


@pytest.fixture
def student(setup_agent):
    service, actor, page, gateway = setup_agent
    service.settings.global_qa_allowed_user_ids = []
    service.settings.global_qa_student_site_budget_yuan = 10
    return service, actor, page, gateway


def test_rollout_requires_positive_cap_and_global_enable(student):
    service, actor, page, gateway = student
    service.settings.global_qa_student_site_budget_yuan = 0
    with pytest.raises(CourseAgentError, match="not_enabled"):
        service.courses(actor)
    service.settings.global_qa_student_site_budget_yuan = 10
    service.settings.global_qa_enabled = False
    with pytest.raises(CourseAgentError, match="not_enabled"):
        service.answer(actor, ask(page), key())
    assert not gateway.requests


def test_new_enrollment_needs_both_choices_and_cannot_read_peer_history(student, database):
    service, first, page, gateway = student
    service.settings.global_qa_allowed_user_ids = [first.user_id]
    original = service.answer(first, ask(page), key())
    gateway.requests.clear()
    gateway.responses = [response()]
    with database.session_factory.begin() as session:
        user = User(display_name="New student")
        session.add(user)
        session.flush()
        role = session.scalar(select(Role).where(Role.code == "student"))
        token = AccessToken(
            user_id=user.id, label="fixture", token_digest="f" * 64,
            status="active", expires_at=utc_now() + timedelta(hours=1),
        )
        session.add_all([
            Enrollment(user_id=user.id, course_id=page.course_id),
            UserRole(
                user_id=user.id, role_id=role.id, scope_type="course", scope_id=page.course_id
            ),
            token,
        ])
        session.flush()
        new = Principal(
            user.id, token.id, frozenset({"student"}),
            (RoleAssignment("student", "course", page.course_id),),
        )
    with pytest.raises(CourseAgentError, match="pilot_consent_required"):
        service.policy(new, page)
    with database.session_factory.begin() as session:
        session.add(PilotConsentEvent(
            user_id=new.user_id, consent_version=service.settings.pilot_consent_version,
            policy_sha256=service.settings.pilot_consent_policy_sha256,
            decision="granted", adult_confirmed=True, recorded_via="synthetic",
        ))
    assert not service.policy(new, page)["consented"]
    with pytest.raises(CourseAgentError, match="global_qa_consent_required"):
        service.answer(new, ask(page), key())
    assert not gateway.requests
    service.consent(new, page, NOTICE_SHA256, True)
    with pytest.raises(CourseAgentError) as denied:
        service.conversation(new, page, original["conversation_id"])
    assert denied.value.status == 404
    assert service.answer(new, ask(page), key())["paragraphs"]
    assert service.settings.global_qa_allowed_user_ids == [first.user_id]


def test_student_can_prepare_problem_after_opt_in(student, client):
    check_prepare(student, client)


def test_revocation_during_dispatch_blocks_answer(student):
    service, actor, page, gateway = student
    gateway.on_generate = lambda: service.consent(actor, page, NOTICE_SHA256, False)
    with pytest.raises(CourseAgentError, match="consent_required"):
        service.answer(actor, ask(page), key())
    assert len(gateway.requests) == 1


def test_unlisted_student_answer_and_memory_share_budget_and_replay(student, database):
    service, actor, page, gateway = student
    assert [row["id"] for row in service.courses(actor)["items"]] == [page.course_id]
    before = record_counts(database)
    request, identifier = ask(page), key()
    answer = service.answer(actor, request, identifier)
    assert answer["paragraphs"]
    assert service.answer(actor, request, identifier) == answer
    assert len(gateway.requests) == 2
    with database.session_factory() as session:
        data = session.scalar(
            select(AiInteraction.structured_output).where(AiInteraction.purpose == STATE)
        )
        assert data["calls"] == 2
        assert session.scalar(
            select(RateLimitWindow.request_count).where(RateLimitWindow.scope == "qa.micro_yuan")
        ) == data["reserved_micro_yuan"] > 0
    after = record_counts(database)
    assert after[:3] == before[:3]  # attempts and learning events
    assert after[3] > before[3]  # the requested AI conversation was saved


@pytest.mark.parametrize("removed", ["scope", "enrollment", "teacher_only", "dual_role"])
def test_unlisted_user_cannot_bypass_enrollment_or_scope(student, database, removed):
    service, actor, page, gateway = student
    with database.session_factory.begin() as session:
        if removed == "scope":
            session.scalar(select(UserRole)).scope_id = "elsewhere"
        if removed in ("enrollment", "dual_role"):
            session.scalar(select(Enrollment)).status = "inactive"
        if removed == "teacher_only":
            session.scalar(select(Role)).code = "teacher"
        if removed == "dual_role":
            teacher = Role(code="teacher", name="teacher")
            session.add(teacher)
            session.flush()
            session.add(UserRole(user_id=actor.user_id, role_id=teacher.id, scope_type="system"))
    assert service.courses(actor)["items"] == []
    with pytest.raises(CourseAgentError, match=r"role_scope_required|active_enrollment_required"):
        service.answer(actor, ask(page), key())
    assert not gateway.requests


def test_assessment_blocks_full_answers_and_tools_across_course_paths(student, database):
    service, actor, page, gateway = student
    old = service.answer(actor, ask(page), key())
    gateway.requests.clear()
    start_assessment(database, actor, page)
    with database.session_factory.begin() as session:
        binding = CoursePathContentBinding(
            course_id=page.course_id, content_version_id=page.content_version_id,
            path_type="exam_408", status="active",
        )
        session.add(binding)
        session.flush()
        session.scalar(select(LearningSession)).course_path_binding_id = binding.id
        attempt = session.scalar(select(StageAttempt))
        attempt.course_path_binding_id = binding.id
        attempt.path_type = "exam_408"
    assert not service.policy(actor, page)["tools_available"]
    history = service.conversation(actor, page, old["conversation_id"])["turns"]
    assert history[0]["status"] == "assessment_restricted"
    assert history[0]["response"] is None
    with pytest.raises(CourseAgentError, match="assessment_hints_only"):
        service.solve_problem(actor, page, PAGING)
    for request in (ask(page, explanation="full"), ask(page, prepare_problem=True)):
        with pytest.raises(CourseAgentError, match="assessment_hints_only"):
            service.answer(actor, request, key())
    assert not gateway.requests
    with database.session_factory.begin() as session:
        session.scalar(select(StageAttempt)).completed_at = utc_now()
    assert service.policy(actor, page)["tools_available"]
    restored = service.conversation(actor, page, old["conversation_id"])["turns"]
    assert restored[0]["response"]["paragraphs"] == old["paragraphs"]


def test_consent_and_personal_quota_still_required(student):
    service, actor, page, gateway = student
    service.consent(actor, page, NOTICE_SHA256, False)
    with pytest.raises(CourseAgentError, match="consent_required"):
        service.answer(actor, ask(page), key())
    service.consent(actor, page, NOTICE_SHA256, True)
    service.settings.global_qa_daily_request_limit = 0
    with pytest.raises(CourseAgentError, match="budget_exhausted"):
        service.answer(actor, ask(page), key())
    assert not gateway.requests


def test_midday_rollout_counts_prior_usage_and_preserves_free_tools(student, database, client):
    service, actor, page, gateway = student
    with database.session_factory.begin() as session:
        row = session.scalar(select(AiInteraction).where(AiInteraction.purpose == STATE))
        row.structured_output = {
            **row.structured_output,
            "budget_day": utc_now().date().isoformat(),
            "reserved_micro_yuan": 990_000,
        }
    service.settings.global_qa_student_site_budget_yuan = 1
    client.app.state.model_gateway = gateway
    with pytest.raises(CourseAgentError, match="budget_exhausted") as exc:
        service.answer(actor, ask(page), key())
    assert exc.value.status == 429
    result = client.post(ROOT + "/tools/solve", json={"page": page.model_dump(), "problem": PAGING})
    assert result.status_code == 200
    assert result.json()["facts"]["physical_address"] == 15361
    assert not gateway.requests


def test_concurrent_site_reservations_do_not_overspend(database):
    now = datetime(2026, 12, 13, 23, 59, tzinfo=UTC)
    barrier = Barrier(4)

    def reserve(_):
        barrier.wait(timeout=10)
        try:
            with database.session_factory.begin() as session:
                reserve_site_budget(session, now, 500_000, 1, STATE)
            return True
        except CourseAgentError as error:
            assert error.status == 429
            return False

    with ThreadPoolExecutor(max_workers=4) as pool:
        assert sum(pool.map(reserve, range(4))) == 2
    with database.session_factory.begin() as session:
        assert session.scalar(select(RateLimitWindow.request_count)) == 1_000_000
        reserve_site_budget(session, now + timedelta(minutes=1), 500_000, 1, STATE)
