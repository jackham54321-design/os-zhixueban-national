from __future__ import annotations

import hashlib
import json
from collections.abc import Generator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import func, select

from os_agent_system.core.config import Settings
from os_agent_system.core.database import Base, Database
from os_agent_system.core.security import digest_access_token
from os_agent_system.main import create_app
from os_agent_system.modules import models as domain_models  # noqa: F401
from os_agent_system.modules.ai.gateway import ModelRequest, ModelResponse
from os_agent_system.modules.ai.models import AiCitation, AiInteraction
from os_agent_system.modules.content.approval import apply_teacher_approval
from os_agent_system.modules.content.importer import stage_content_package
from os_agent_system.modules.content.models import (
    ContentVersion,
    Course,
    CoursePathContentBinding,
    Enrollment,
    KnowledgePoint,
    LearningStage,
    LearningStageKnowledgePoint,
    Role,
    User,
    UserRole,
)
from os_agent_system.modules.identity.models import AccessToken
from os_agent_system.modules.learning.models import (
    LearningSession,
    MasteryState,
    QuestionAttempt,
    Recommendation,
    StageAttempt,
    WrongBookEntry,
)
from os_agent_system.modules.learning.navigation import (
    load_knowledge_point_navigation,
)
from os_agent_system.modules.pilot.models import PilotConsentEvent
from os_agent_system.modules.qa.evidence import build_evidence_packet
from os_agent_system.modules.qa.schemas import EvidencePacket

KG_ROOT = Path(__file__).resolve().parents[3]
V19_WORKBOOK = (
    KG_ROOT
    / "outputs"
    / "20260730-os-agent-retest-policy"
    / "操作系统课程智能体_教师审批修订版_v1.9.xlsx"
)
ASSETS = (
    KG_ROOT
    / "outputs"
    / "20260715-os-agent-data-cleaning"
    / "操作系统课程智能体_清洗数据_v1.7.assets"
)
V19_APPROVAL = (
    KG_ROOT
    / "outputs"
    / "20260730-os-agent-retest-policy"
    / "teacher-approval-v1.9.json"
)

EXPECTED_STAGE_POINT_COUNTS = {
    "STG-02-1": 11,
    "STG-02-2": 45,
    "STG-04-1": 2,
    "STG-04-2": 36,
    "STG-04-3": 4,
}
TEST_TOKEN = "osa_qa1_browser_0123456789abcdef0123456789abcdef"
TEST_PEPPER = "qa1-browser-pepper-0123456789abcdef0123456789abcdef"
CONSENT_DOCUMENT = "# QA-1 隔离测试知情同意\n\n仅用于本机自动化验收。\n"


class ScriptedGateway:
    """Offline model double; it cannot perform network I/O."""

    def __init__(self, responses: list[ModelResponse]) -> None:
        self.responses = list(responses)
        self.requests: list[ModelRequest] = []

    def generate(self, request: ModelRequest) -> ModelResponse:
        self.requests.append(request)
        return self.responses.pop(0)


@dataclass(frozen=True)
class RealQaContext:
    database: Database
    settings: Settings
    user_id: str
    course_id: str
    content_version_id: str
    course_path_binding_id: str
    stage_source_id: str
    point_source_id: str
    packet: EvidencePacket


def _response(raw_candidate: str, index: int) -> ModelResponse:
    return ModelResponse(
        text=raw_candidate,
        citations=(),
        no_hit=False,
        provider="scripted-fixture",
        model_name="scripted-fixture-model",
        finish_reason="stop",
        request_id=f"scripted-real-v19-{index}",
    )


def _candidate(
    result: str,
    *,
    fact_evidence_id: str,
    redirect_evidence_id: str,
) -> str:
    payload: dict[str, object] = {
        "schema_version": "qa-answer-v1",
        "result": result,
        "answer": None,
        "boundary_message": None,
        "clarification_prompt": None,
        "redirect_evidence_id": None,
        "citation_ids": [],
    }
    if result == "answered":
        payload["answer"] = "进程控制块保存操作系统管理进程所需的信息。"
        payload["citation_ids"] = [fact_evidence_id]
    elif result == "partial":
        payload["answer"] = "当前课程资料可以确认进程控制块用于保存进程管理信息。"
        payload["boundary_message"] = "当前资料不能确认特定内核的全部字段。"
        payload["citation_ids"] = [fact_evidence_id]
    elif result == "needs_clarification":
        payload["clarification_prompt"] = "你想了解它保存哪些信息，还是何时使用?"
    elif result == "redirected":
        payload["redirect_evidence_id"] = redirect_evidence_id
    elif result == "blocked":
        payload["boundary_message"] = "不能提供仍在正式测试池中的答案。"
    return json.dumps(payload, ensure_ascii=False)


@pytest.fixture(scope="module")
def real_qa_context(
    tmp_path_factory: pytest.TempPathFactory,
) -> Generator[RealQaContext, None, None]:
    if not V19_WORKBOOK.is_file() or not ASSETS.is_dir() or not V19_APPROVAL.is_file():
        pytest.skip("v1.9 adaptive package absent")

    root = tmp_path_factory.mktemp("real-v19-qa")
    database = Database(f"sqlite+pysqlite:///{root / 'qa.db'}")
    Base.metadata.create_all(database.engine)

    with database.session_factory.begin() as session:
        imported = stage_content_package(session, V19_WORKBOOK, ASSETS, "v1.9")
    with database.session_factory.begin() as session:
        apply_teacher_approval(session, V19_APPROVAL)
        content_version = session.get(ContentVersion, imported.content_version_id)
        assert content_version is not None
        content_version.status = "published"

        user = User(display_name="QA-1 隔离学生")
        course = Course(
            code="OS-QA1-V19",
            title="操作系统两章原型",
            current_content_version_id=content_version.id,
        )
        role = Role(code="student", name="学生")
        preview_role = Role(code="content_previewer", name="内容预览者")
        session.add_all([user, course, role, preview_role])
        session.flush()
        binding = CoursePathContentBinding(
            course_id=course.id,
            path_type="course_current",
            content_version_id=content_version.id,
            status="active",
        )
        session.add(binding)
        session.flush()
        session.add_all(
            [
                UserRole(
                    user_id=user.id,
                    role_id=role.id,
                    scope_type="course",
                    scope_id=course.id,
                ),
                UserRole(
                    user_id=user.id,
                    role_id=preview_role.id,
                    scope_type="content_version",
                    scope_id=content_version.id,
                ),
                Enrollment(
                    user_id=user.id,
                    course_id=course.id,
                    learning_goal="beginner",
                ),
                AccessToken(
                    user_id=user.id,
                    label="qa1-real-v19",
                    token_digest=digest_access_token(TEST_TOKEN, TEST_PEPPER),
                    expires_at=datetime.now(UTC) + timedelta(days=1),
                ),
            ]
        )

        point = session.scalar(
            select(KnowledgePoint).where(
                KnowledgePoint.content_version_id == imported.content_version_id,
                KnowledgePoint.name == "进程控制块",
                KnowledgePoint.review_status == "approved",
            )
        )
        assert point is not None
        stage_source_id = session.scalar(
            select(LearningStage.source_id)
            .join(
                LearningStageKnowledgePoint,
                LearningStageKnowledgePoint.stage_id == LearningStage.id,
            )
            .where(
                LearningStageKnowledgePoint.content_version_id
                == imported.content_version_id,
                LearningStageKnowledgePoint.knowledge_point_id == point.id,
                LearningStage.source_id.in_(EXPECTED_STAGE_POINT_COUNTS),
            )
        )
        assert stage_source_id is not None
        user_id = user.id
        course_id = course.id
        course_path_binding_id = binding.id
        point_source_id = point.source_id

    consent_file = root / "pilot-consent.md"
    consent_file.write_text(CONSENT_DOCUMENT, encoding="utf-8")
    policy_sha256 = hashlib.sha256(CONSENT_DOCUMENT.encode("utf-8")).hexdigest()
    with database.session_factory.begin() as session:
        session.add(
            PilotConsentEvent(
                user_id=user_id,
                consent_version="pilot-consent-v1",
                policy_sha256=policy_sha256,
                decision="granted",
                adult_confirmed=True,
                recorded_via="qa1_fixture",
            )
        )

    settings = Settings(
        environment="test",
        database_url=str(database.engine.url),
        cors_origins=["http://testserver"],
        content_workbook=V19_WORKBOOK,
        content_assets=ASSETS,
        auth_token_pepper=SecretStr(TEST_PEPPER),
        pilot_consent_document_file=consent_file,
        pilot_consent_policy_sha256=policy_sha256,
        beginner_stage_source_ids=list(EXPECTED_STAGE_POINT_COUNTS),
        api_rate_limit_per_minute=100,
        model_provider="disabled",
    )

    with database.session_factory() as session:
        navigation = load_knowledge_point_navigation(
            session,
            user_id=user_id,
            course_id=course_id,
            content_version_id=imported.content_version_id,
            course_path_binding_id=course_path_binding_id,
            stage_source_id=stage_source_id,
            point_source_id=point_source_id,
            stage_source_ids=tuple(EXPECTED_STAGE_POINT_COUNTS),
        )
        packet = build_evidence_packet(navigation)

    yield RealQaContext(
        database=database,
        settings=settings,
        user_id=user_id,
        course_id=course_id,
        content_version_id=imported.content_version_id,
        course_path_binding_id=course_path_binding_id,
        stage_source_id=stage_source_id,
        point_source_id=point_source_id,
        packet=packet,
    )
    database.engine.dispose()


def test_real_v19_process_control_block_builds_stable_safe_evidence(
    real_qa_context: RealQaContext,
) -> None:
    context = real_qa_context
    with context.database.session_factory() as session:
        actual_counts = dict(
            session.execute(
                select(LearningStage.source_id, func.count(KnowledgePoint.id))
                .join(
                    LearningStageKnowledgePoint,
                    LearningStageKnowledgePoint.stage_id == LearningStage.id,
                )
                .join(
                    KnowledgePoint,
                    KnowledgePoint.id
                    == LearningStageKnowledgePoint.knowledge_point_id,
                )
                .where(
                    LearningStage.content_version_id == context.content_version_id,
                    LearningStage.source_id.in_(EXPECTED_STAGE_POINT_COUNTS),
                    KnowledgePoint.review_status == "approved",
                )
                .group_by(LearningStage.source_id)
            ).tuples().all()
        )
        navigation = load_knowledge_point_navigation(
            session,
            user_id=context.user_id,
            course_id=context.course_id,
            content_version_id=context.content_version_id,
            course_path_binding_id=context.course_path_binding_id,
            stage_source_id=context.stage_source_id,
            point_source_id=context.point_source_id,
            stage_source_ids=tuple(EXPECTED_STAGE_POINT_COUNTS),
        )
        repeated = build_evidence_packet(navigation)

    assert actual_counts == EXPECTED_STAGE_POINT_COUNTS
    assert sum(actual_counts.values()) == 98
    assert context.packet.point_name == "进程控制块"
    assert [item.evidence_id for item in context.packet.items] == [
        item.evidence_id for item in repeated.items
    ]
    assert [item.content_sha256 for item in context.packet.items] == [
        item.content_sha256 for item in repeated.items
    ]
    assert {item.content_version_id for item in context.packet.items} == {
        context.content_version_id
    }
    assert {
        "identity",
        "learning_objective",
        "beginner_explanation",
        "reinforcement_explanation",
        "provenance",
    }.issubset({item.kind for item in context.packet.items})
    assert all(
        set(item) <= {"evidence_id", "kind", "text", "redirect_name"}
        for item in context.packet.prompt_payload()
    )
    serialized = json.dumps(context.packet.prompt_payload(), ensure_ascii=False)
    assert "standard_answer" not in serialized
    assert "QuestionGovernance" not in serialized
    assert "答案解析" not in serialized
    assert "/Users/" not in serialized


def test_real_v19_fake_model_chain_accepts_five_results_without_assessment_writes(
    real_qa_context: RealQaContext,
) -> None:
    context = real_qa_context
    fact_item = next(
        item
        for item in context.packet.items
        if item.kind in {"identity", "learning_objective", "beginner_explanation"}
    )
    redirect_item = next(
        item for item in context.packet.items if item.redirect_source_id is not None
    )
    result_types = [
        "answered",
        "partial",
        "needs_clarification",
        "redirected",
        "blocked",
    ]
    gateway = ScriptedGateway(
        [
            _response(
                _candidate(
                    result,
                    fact_evidence_id=fact_item.evidence_id,
                    redirect_evidence_id=redirect_item.evidence_id,
                ),
                index,
            )
            for index, result in enumerate(result_types, start=1)
        ]
    )
    app = create_app(settings=context.settings, database=context.database)
    app.state.model_gateway = gateway

    with TestClient(app) as client:
        client.headers["Authorization"] = f"Bearer {TEST_TOKEN}"
        for index, expected_result in enumerate(result_types, start=1):
            response = client.post(
                f"/api/v1/learning/knowledge-points/{context.point_source_id}/qa",
                headers={
                    "Idempotency-Key": (
                        f"qa:00000000-0000-4000-8000-{index:012d}"
                    )
                },
                json={
                    "course_id": context.course_id,
                    "content_version_id": context.content_version_id,
                    "stage_source_id": context.stage_source_id,
                    "question": f"真实 v1.9 脚本问题 {index}",
                },
            )
            assert response.status_code == 200
            assert response.json()["result"] == expected_result

    with context.database.session_factory() as session:
        assert session.scalar(select(func.count(AiInteraction.id))) == 5
        assert session.scalar(select(func.count(AiCitation.id))) == 2
        for model in (
            LearningSession,
            StageAttempt,
            QuestionAttempt,
            MasteryState,
            WrongBookEntry,
            Recommendation,
        ):
            assert session.scalar(select(func.count(model.id))) == 0
    assert len(gateway.requests) == 5


def test_real_v19_short_follow_up_replays_only_the_same_point_context(
    real_qa_context: RealQaContext,
) -> None:
    context = real_qa_context
    fact_item = next(
        item
        for item in context.packet.items
        if item.kind in {"identity", "learning_objective", "beginner_explanation"}
    )
    redirect_item = next(
        item for item in context.packet.items if item.redirect_source_id is not None
    )
    first_request_id = "qa:00000000-0000-4000-8000-000000000201"
    follow_up_request_id = "qa:00000000-0000-4000-8000-000000000202"
    first_question = "进程控制块保存什么信息?"
    gateway = ScriptedGateway(
        [
            _response(
                _candidate(
                    "answered",
                    fact_evidence_id=fact_item.evidence_id,
                    redirect_evidence_id=redirect_item.evidence_id,
                ),
                201,
            ),
            _response(
                _candidate(
                    "answered",
                    fact_evidence_id=fact_item.evidence_id,
                    redirect_evidence_id=redirect_item.evidence_id,
                ),
                202,
            ),
        ]
    )
    app = create_app(settings=context.settings, database=context.database)
    app.state.model_gateway = gateway
    with context.database.session_factory() as session:
        before_interactions = int(
            session.scalar(select(func.count(AiInteraction.id))) or 0
        )

    with TestClient(app) as client:
        client.headers["Authorization"] = f"Bearer {TEST_TOKEN}"
        first = client.post(
            f"/api/v1/learning/knowledge-points/{context.point_source_id}/qa",
            headers={"Idempotency-Key": first_request_id},
            json={
                "course_id": context.course_id,
                "content_version_id": context.content_version_id,
                "stage_source_id": context.stage_source_id,
                "question": first_question,
            },
        )
        follow_up = client.post(
            f"/api/v1/learning/knowledge-points/{context.point_source_id}/qa",
            headers={"Idempotency-Key": follow_up_request_id},
            json={
                "course_id": context.course_id,
                "content_version_id": context.content_version_id,
                "stage_source_id": context.stage_source_id,
                "question": "为什么这些信息必须由操作系统保存?",
                "previous_turns": [
                    {
                        "client_request_id": first_request_id,
                        "question": first_question,
                    }
                ],
            },
        )

    assert first.status_code == 200
    assert follow_up.status_code == 200
    assert len(gateway.requests) == 2
    assert gateway.requests[1].prompt_version == "qa-answer-v4-current-point-first"
    assert first_question in gateway.requests[1].input_text
    assert "进程控制块保存操作系统管理进程所需的信息" in (
        gateway.requests[1].input_text
    )
    with context.database.session_factory() as session:
        assert session.scalar(select(func.count(AiInteraction.id))) == (
            before_interactions + 2
        )
        for model in (
            LearningSession,
            StageAttempt,
            QuestionAttempt,
            MasteryState,
            WrongBookEntry,
            Recommendation,
        ):
            assert session.scalar(select(func.count(model.id))) == 0
