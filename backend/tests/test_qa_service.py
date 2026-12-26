from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import pytest
from conftest import FIXTURE_CONSENT_POLICY_SHA256, FIXTURE_PEPPER
from pydantic import SecretStr
from sqlalchemy import event, func, select

import os_agent_system.modules.qa.service as qa_service_module
from os_agent_system.core.config import Settings
from os_agent_system.core.database import Database
from os_agent_system.modules.ai.gateway import ModelRequest, ModelResponse
from os_agent_system.modules.ai.models import AiCitation, AiInteraction
from os_agent_system.modules.ai.qwen import ModelGatewayError
from os_agent_system.modules.content.models import (
    ContentVersion,
    CoursePathContentBinding,
    KnowledgePoint,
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
from os_agent_system.modules.qa.schemas import QaAnswerRead, QaCommand, QaPreviousTurn
from os_agent_system.modules.qa.service import QaService, QaServiceError
from os_agent_system.modules.qa.source_retrieval import SOURCE_MATERIAL_RAW_KEY


class ScriptedGateway:
    """Deterministic model double; only the external provider call is replaced."""

    def __init__(self, responses: list[ModelResponse | Exception]) -> None:
        self.responses = list(responses)
        self.requests: list[ModelRequest] = []
        self.on_generate: Callable[[int], None] | None = None

    def generate(self, request: ModelRequest) -> ModelResponse:
        self.requests.append(request)
        if self.on_generate is not None:
            self.on_generate(len(self.requests))
        outcome = self.responses.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


@dataclass
class PoolTracker:
    active: int = 0
    peak: int = 0

    def checkout(self, *args: object) -> None:
        del args
        self.active += 1
        self.peak = max(self.peak, self.active)

    def checkin(self, *args: object) -> None:
        del args
        self.active -= 1


def _track_pool(database: Database) -> PoolTracker:
    tracker = PoolTracker()
    event.listen(database.engine, "checkout", tracker.checkout)
    event.listen(database.engine, "checkin", tracker.checkin)
    return tracker


def _settings(database: Database) -> Settings:
    return Settings(
        environment="test",
        database_url=str(database.engine.url),
        auth_token_pepper=SecretStr(FIXTURE_PEPPER),
        pilot_consent_version="pilot-consent-v1",
        pilot_consent_policy_sha256=FIXTURE_CONSENT_POLICY_SHA256,
        beginner_stage_source_ids=["STG-01-1", "STG-01-2"],
        model_timeout_seconds=10,
    )


def _identity(database: Database) -> tuple[str, str]:
    with database.session_factory() as session:
        row = session.execute(
            select(User.id, AccessToken.id)
            .join(AccessToken, AccessToken.user_id == User.id)
            .order_by(User.created_at, AccessToken.created_at)
        ).one()
    return row._tuple()


def _command(
    database: Database,
    seeded_ids: dict[str, str],
    *,
    request_id: str = "qa:00000000-0000-4000-8000-000000000101",
    question: str = "为什么操作系统需要进程控制块\uFF1F",
    previous_turns: tuple[QaPreviousTurn, ...] = (),
    point_source_id: str = "KP-01-001",
    path_type: str = "beginner",
) -> QaCommand:
    user_id, access_token_id = _identity(database)
    return QaCommand(
        user_id=user_id,
        access_token_id=access_token_id,
        client_request_id=request_id,
        course_id=seeded_ids["course_id"],
        content_version_id=seeded_ids["content_version_id"],
        stage_source_id="STG-01-1",
        point_source_id=point_source_id,
        question=question,
        path_type=path_type,  # type: ignore[arg-type]
        previous_turns=previous_turns,
    )


def _candidate(
    *,
    result: str = "answered",
    answer: str | None = "操作系统用进程控制块保存管理进程所需的信息。",
    boundary_message: str | None = None,
    clarification_prompt: str | None = None,
    redirect_evidence_id: str | None = None,
    citation_ids: list[str] | None = None,
) -> str:
    return json.dumps(
        {
            "schema_version": "qa-answer-v1",
            "result": result,
            "answer": answer,
            "boundary_message": boundary_message,
            "clarification_prompt": clarification_prompt,
            "redirect_evidence_id": redirect_evidence_id,
            "citation_ids": citation_ids if citation_ids is not None else ["E01"],
        },
        ensure_ascii=False,
    )


def _response(
    text: str | None = None,
    *,
    request_id: str = "provider-request-1",
) -> ModelResponse:
    return ModelResponse(
        text=text if text is not None else _candidate(),
        citations=(),
        no_hit=False,
        provider="fixture-provider",
        model_name="fixture-model",
        finish_reason="stop",
        request_id=request_id,
    )


def _service(database: Database, gateway: ScriptedGateway) -> QaService:
    return QaService(
        session_factory=database.session_factory,
        gateway=gateway,
        settings=_settings(database),
    )


def _interaction(
    database: Database,
    command: QaCommand,
) -> AiInteraction:
    with database.session_factory() as session:
        interaction = session.scalar(
            select(AiInteraction).where(
                AiInteraction.user_id == command.user_id,
                AiInteraction.client_request_id == command.client_request_id,
            )
        )
        assert interaction is not None
        session.expunge(interaction)
    return interaction


def _learning_side_effect_counts(database: Database) -> dict[str, int]:
    models = {
        "sessions": LearningSession,
        "stage_attempts": StageAttempt,
        "question_attempts": QuestionAttempt,
        "mastery": MasteryState,
        "wrong_book": WrongBookEntry,
        "recommendations": Recommendation,
    }
    with database.session_factory() as session:
        return {
            name: int(session.scalar(select(func.count(model.id))) or 0)
            for name, model in models.items()
        }


def test_first_valid_candidate_completes_once_without_learning_side_effects(
    database: Database,
    seeded_ids: dict[str, str],
    normal_privacy_consent: None,
) -> None:
    gateway = ScriptedGateway([_response()])
    command = _command(database, seeded_ids)
    before = _learning_side_effect_counts(database)

    answer = _service(database, gateway).answer(command)

    assert answer.result == "answered"
    assert answer.answer == "操作系统用进程控制块保存管理进程所需的信息。"
    assert [citation.evidence_id for citation in answer.citations] == ["E01"]
    assert len(gateway.requests) == 1
    assert gateway.requests[0].purpose == "course_qa"
    assert _learning_side_effect_counts(database) == before
    interaction = _interaction(database, command)
    assert interaction.processing_status == "completed"
    assert interaction.attempt_count == 1
    assert interaction.provider_request_ids == ["provider-request-1"]
    with database.session_factory() as session:
        citation_count = session.scalar(
            select(func.count(AiCitation.id)).where(
                AiCitation.interaction_id == interaction.id
            )
        )
    assert citation_count == 1


def test_finish_authority_locks_token_before_path_and_rechecks_content(
    database: Database,
    seeded_ids: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    gateway = ScriptedGateway([_response()])
    command = _command(database, seeded_ids)
    after_gateway = False
    events: list[str] = []

    def mark_gateway_return(_call_count: int) -> None:
        nonlocal after_gateway
        after_gateway = True

    original_require_actor = QaService._require_memory_actor

    def require_actor_spy(self: QaService, *args: object, **kwargs: object) -> None:
        if after_gateway:
            events.append("token")
        original_require_actor(self, *args, **kwargs)  # type: ignore[arg-type]

    original_generation_authority = qa_service_module.require_course_current_write_authority

    def generation_authority_spy(*args: object, **kwargs: object) -> object:
        if after_gateway:
            events.append("path")
        return original_generation_authority(*args, **kwargs)  # type: ignore[arg-type]

    original_content_lookup = qa_service_module.content_version_for_learning_path

    def content_lookup_spy(*args: object, **kwargs: object) -> ContentVersion | None:
        if after_gateway:
            events.append("content")
        return original_content_lookup(*args, **kwargs)  # type: ignore[arg-type]

    gateway.on_generate = mark_gateway_return
    monkeypatch.setattr(QaService, "_require_memory_actor", require_actor_spy)
    monkeypatch.setattr(
        qa_service_module,
        "require_course_current_write_authority",
        generation_authority_spy,
    )
    monkeypatch.setattr(
        qa_service_module,
        "content_version_for_learning_path",
        content_lookup_spy,
    )

    answer = _service(database, gateway).answer(command)

    assert answer.result == "answered"
    assert events[0] == "token"
    assert events.index("token") < events.index("path")
    assert events[-1] == "content"
    assert events.index("path") < len(events) - 1


def test_current_point_source_excerpt_enters_prompt_and_verified_citation(
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    with database.session_factory.begin() as session:
        point = session.scalar(
            select(KnowledgePoint).where(KnowledgePoint.source_id == "KP-01-001")
        )
        assert point is not None
        source_reference = "OS2第二章 进程的描述与控制 · 全文关键词定位，第65行"
        source_texts = [
            "进程控制块用于描述进程。",
            "系统利用进程控制块控制和管理进程。",
            "进程控制块还保存进程恢复运行所需的现场。",
        ]
        point.raw_data = {
            "来源文件": "/private/course/OS2第二章 进程的描述与控制.txt",
            "来源位置": "全文关键词定位，第65行",
            SOURCE_MATERIAL_RAW_KEY: {
                "schema_version": "qa-source-material-v1",
                "source_file_sha256": "c" * 64,
                "start_line": 65,
                "end_line": 65,
                "excerpts": [
                    {
                        "chunk_index": index,
                        "text": text,
                        "source_reference": source_reference,
                        "content_sha256": hashlib.sha256(
                            text.encode("utf-8")
                        ).hexdigest(),
                    }
                    for index, text in enumerate(source_texts, start=1)
                ],
            },
        }
    gateway = ScriptedGateway(
        [
            _response(
                _candidate(
                    answer="系统利用进程控制块控制和管理进程。",
                    citation_ids=["E02"],
                )
            )
        ]
    )

    answer = _service(database, gateway).answer(_command(database, seeded_ids))

    assert "系统利用进程控制块控制和管理进程" in gateway.requests[0].input_text
    assert "进程恢复运行所需的现场" in gateway.requests[0].input_text
    assert "/private/" not in gateway.requests[0].input_text
    assert gateway.requests[0].prompt_version == "qa-answer-v4-current-point-first"
    assert [citation.evidence_id for citation in answer.citations] == ["E02"]
    assert answer.citations[0].label == "当前知识点: 审核原文片段 2"
    assert answer.citations[0].source_reference == (
        "OS2第二章 进程的描述与控制 · 全文关键词定位，第65行"
    )
    with database.session_factory() as session:
        stored = session.scalar(
            select(AiCitation).where(AiCitation.evidence_id == "E02")
        )
        assert stored is not None
        assert stored.source_type == "source_excerpt"
        assert stored.source_id == "KP-01-001"
        assert stored.excerpt is None


def test_peer_concept_follow_up_keeps_approved_evidence_from_verified_question(
    database: Database, seeded_ids: dict[str, str],
) -> None:
    from os_agent_system.modules.content.models import LayeredContent

    marker = "VERIFIED-PEER-ONLY-EVIDENCE-MARKER"
    with database.session_factory.begin() as session:
        point = session.scalar(select(KnowledgePoint).where(
            KnowledgePoint.source_id == "KP-01-001"))
        peer = session.scalar(select(KnowledgePoint).where(
            KnowledgePoint.source_id == "KP-01-002"))
        assert point is not None and peer is not None
        point.name = "操作系统"
        peer.name = "进程控制\uFF1A创建、终止、阻塞与唤醒"
        session.add_all([
            LayeredContent(content_version_id=seeded_ids["content_version_id"],
                source_id="LC-INTRO", knowledge_point_id=point.id,
                beginner_explanation="操作系统管理计算机资源。", review_status="approved"),
            LayeredContent(content_version_id=seeded_ids["content_version_id"],
                source_id="LC-PEER", knowledge_point_id=peer.id,
                beginner_explanation=marker + " 阻塞时停止运行，唤醒后回到就绪而非立刻运行。",
                review_status="approved"),
        ])
    gateway = ScriptedGateway([
        _response(_candidate(answer="阻塞等待条件，唤醒后仍需等待CPU。")),
        _response(_candidate(answer="唤醒后进入就绪，由调度器决定何时运行。")),
    ])
    service = _service(database, gateway)
    first_id = "qa:00000000-0000-4000-8000-000000000183"
    question = "阻塞和唤醒有什么区别?"
    service.answer(_command(database, seeded_ids, request_id=first_id, question=question))
    service.answer(_command(database, seeded_ids,
        request_id="qa:00000000-0000-4000-8000-000000000184",
        question="那它们会立即运行吗?",
        previous_turns=(QaPreviousTurn(client_request_id=first_id, question=question),)))
    prompt_data = json.loads(gateway.requests[1].input_text.split("输入数据 JSON:\n", 1)[1])
    assert marker in json.dumps(prompt_data["evidence"], ensure_ascii=False)


def test_source_retrieval_never_reads_another_knowledge_point(
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    with database.session_factory.begin() as session:
        current = session.scalar(
            select(KnowledgePoint).where(KnowledgePoint.source_id == "KP-01-001")
        )
        other = session.scalar(
            select(KnowledgePoint).where(KnowledgePoint.source_id == "KP-01-002")
        )
        assert current is not None and other is not None
        current.raw_data = {
            "规范说明": "进程控制块用于描述进程。",
            "来源文件": "/private/course/current.txt",
            "来源位置": "第1行",
        }
        other.raw_data = {
            "规范说明": "磁盘寻道算法按照磁头移动距离选择请求。",
            "来源文件": "/private/course/other.txt",
            "来源位置": "第9行",
        }
    gateway = ScriptedGateway([_response()])

    _service(database, gateway).answer(
        _command(database, seeded_ids, question="磁盘寻道算法如何选择请求?")
    )

    assert "磁盘寻道算法按照磁头移动距离" not in gateway.requests[0].input_text
    assert "/private/" not in gateway.requests[0].input_text


def test_approved_content_requires_an_exact_preview_binding_before_qa(
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    gateway = ScriptedGateway([_response()])
    command = _command(database, seeded_ids)
    with database.session_factory.begin() as session:
        version = session.get(ContentVersion, seeded_ids["content_version_id"])
        assert version is not None
        version.status = "approved"
        version.teacher_approved = False

    with pytest.raises(QaServiceError, match="content_generation_changed"):
        _service(database, gateway).answer(command)

    assert gateway.requests == []


def test_exact_preview_binding_is_read_only_for_approved_content(
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    gateway = ScriptedGateway([_response()])
    command = _command(database, seeded_ids)
    with database.session_factory.begin() as session:
        version = session.get(ContentVersion, seeded_ids["content_version_id"])
        assert version is not None
        version.status = "approved"
        version.teacher_approved = False
        active_binding = session.scalar(
            select(CoursePathContentBinding).where(
                CoursePathContentBinding.course_id == command.course_id,
                CoursePathContentBinding.path_type == "course_current",
                CoursePathContentBinding.status == "active",
            )
        )
        assert active_binding is not None
        active_binding.status = "retired"
        session.add(
            CoursePathContentBinding(
                course_id=command.course_id,
                path_type="course_current",
                content_version_id=version.id,
                status="draft",
            )
        )
        role = Role(code="content_previewer", name="内容预览者")
        session.add(role)
        session.flush()
        session.add(
            UserRole(
                user_id=command.user_id,
                role_id=role.id,
                scope_type="content_version",
                scope_id=version.id,
            )
        )

    with pytest.raises(QaServiceError, match="teacher_review_read_only"):
        _service(database, gateway).answer(command)

    assert gateway.requests == []


def test_repairable_candidate_is_repaired_once_without_holding_a_connection(
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    tracker = _track_pool(database)
    gateway = ScriptedGateway(
        [
            _response("not-json", request_id="provider-invalid"),
            _response(request_id="provider-repaired"),
        ]
    )
    gateway.on_generate = lambda call_number: (
        tracker.active == 0
        or pytest.fail(
            f"model call {call_number} held {tracker.active} database connection(s)"
        )
    )

    answer = _service(database, gateway).answer(_command(database, seeded_ids))

    assert answer.result == "answered"
    assert len(gateway.requests) == 2
    assert (
        gateway.requests[1].prompt_version
        == "qa-answer-v3-short-context-repair"
    )
    assert tracker.active == 0
    assert tracker.peak >= 1


def test_two_invalid_candidates_fail_safely_without_persisting_raw_output(
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    first_raw = "first-invalid-candidate-6d540f"
    second_raw = "second-invalid-candidate-f18c34"
    gateway = ScriptedGateway(
        [
            _response(first_raw, request_id="provider-invalid-1"),
            _response(second_raw, request_id="provider-invalid-2"),
        ]
    )
    command = _command(database, seeded_ids)

    with pytest.raises(QaServiceError, match="qa_model_response_invalid"):
        _service(database, gateway).answer(command)

    assert len(gateway.requests) == 2
    interaction = _interaction(database, command)
    assert interaction.processing_status == "retryable_failed"
    assert interaction.error_code == "qa_model_response_invalid"
    assert interaction.structured_output is None
    assert interaction.output_text is None
    stored = json.dumps(
        {
            column.name: getattr(interaction, column.name)
            for column in AiInteraction.__table__.columns
        },
        ensure_ascii=False,
        default=str,
    )
    assert first_raw not in stored
    assert second_raw not in stored


def test_high_risk_candidate_is_not_sent_back_for_repair(
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    unsafe = _candidate(answer="<script>alert('x')</script>")
    gateway = ScriptedGateway([_response(unsafe, request_id="provider-unsafe")])
    command = _command(database, seeded_ids)

    with pytest.raises(QaServiceError, match="qa_model_response_invalid"):
        _service(database, gateway).answer(command)

    assert len(gateway.requests) == 1
    interaction = _interaction(database, command)
    assert interaction.processing_status == "retryable_failed"
    assert interaction.structured_output is None


def test_completed_same_request_is_replayed_without_another_model_call(
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    gateway = ScriptedGateway([_response()])
    service = _service(database, gateway)
    command = _command(database, seeded_ids)

    first = service.answer(command)
    replayed = service.answer(command)

    assert replayed == first
    assert len(gateway.requests) == 1
    interaction = _interaction(database, command)
    assert interaction.attempt_count == 1
    with database.session_factory() as session:
        assert session.scalar(select(func.count(AiInteraction.id))) == 1
        assert session.scalar(select(func.count(AiCitation.id))) == 1


def test_follow_up_uses_only_verified_same_point_short_conversation(
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    tracker = _track_pool(database)
    first_request_id = "qa:00000000-0000-4000-8000-000000000181"
    follow_up_request_id = "qa:00000000-0000-4000-8000-000000000182"
    first_question = "进程是什么?"
    gateway = ScriptedGateway(
        [
            _response(
                _candidate(answer="进程是程序的一次动态执行。"),
                request_id="provider-short-context-1",
            ),
            _response(
                _candidate(answer="动态表示它有创建、运行和结束的过程。"),
                request_id="provider-short-context-2",
            ),
        ]
    )
    gateway.on_generate = lambda call_number: (
        tracker.active == 0
        or pytest.fail(
            f"short-context model call {call_number} held a database connection"
        )
    )
    service = _service(database, gateway)
    first = _command(
        database,
        seeded_ids,
        request_id=first_request_id,
        question=first_question,
    )
    service.answer(first)

    follow_up = _command(
        database,
        seeded_ids,
        request_id=follow_up_request_id,
        question="为什么说它是动态的?",
        previous_turns=(
            QaPreviousTurn(
                client_request_id=first_request_id,
                question=first_question,
            ),
        ),
    )
    answer = service.answer(follow_up)

    assert answer.answer == "动态表示它有创建、运行和结束的过程。"
    assert len(gateway.requests) == 2
    follow_up_prompt = gateway.requests[1].input_text
    assert gateway.requests[1].prompt_version == "qa-answer-v4-current-point-first"
    assert "进程是什么?" in follow_up_prompt
    assert "进程是程序的一次动态执行。" in follow_up_prompt
    assert first_request_id not in follow_up_prompt
    assert "conversation_context" in follow_up_prompt
    assert tracker.active == 0
    with database.session_factory() as session:
        interactions = list(
            session.scalars(
                select(AiInteraction).order_by(AiInteraction.created_at)
            )
        )
    assert len(interactions) == 2
    stored = json.dumps(
        [
            {
                column.name: getattr(interaction, column.name)
                for column in AiInteraction.__table__.columns
            }
            for interaction in interactions
        ],
        ensure_ascii=False,
        default=str,
    )
    assert first_question not in stored
    assert "为什么说它是动态的" not in stored


def test_same_current_request_with_changed_context_conflicts(
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    gateway = ScriptedGateway([_response(), _response()])
    service = _service(database, gateway)
    first_id = "qa:00000000-0000-4000-8000-000000000183"
    current_id = "qa:00000000-0000-4000-8000-000000000184"
    first_question = "进程是什么?"
    service.answer(
        _command(
            database,
            seeded_ids,
            request_id=first_id,
            question=first_question,
        )
    )
    current = _command(
        database,
        seeded_ids,
        request_id=current_id,
        question="为什么?",
        previous_turns=(
            QaPreviousTurn(
                client_request_id=first_id,
                question=first_question,
            ),
        ),
    )
    service.answer(current)
    changed_context = _command(
        database,
        seeded_ids,
        request_id=current_id,
        question="为什么?",
        previous_turns=(
            QaPreviousTurn(
                client_request_id=first_id,
                question="线程是什么?",
            ),
        ),
    )

    with pytest.raises(QaServiceError, match="client_request_id_conflict"):
        service.answer(changed_context)

    assert len(gateway.requests) == 2


@pytest.mark.parametrize(
    "previous_turns",
    [
        tuple(
            QaPreviousTurn(
                client_request_id=(
                    f"qa:00000000-0000-4000-8000-{index:012d}"
                ),
                question="问题",
            )
            for index in range(1, 5)
        ),
        (
            QaPreviousTurn(
                client_request_id="qa:00000000-0000-4000-8000-000000000191",
                question="问" * 1000,
            ),
            QaPreviousTurn(
                client_request_id="qa:00000000-0000-4000-8000-000000000192",
                question="问" * 1001,
            ),
        ),
        (
            QaPreviousTurn(
                client_request_id="qa:00000000-0000-4000-8000-000000000193",
                question="进程是什么?",
            ),
            QaPreviousTurn(
                client_request_id="qa:00000000-0000-4000-8000-000000000193",
                question="进程是什么?",
            ),
        ),
    ],
)
def test_short_conversation_bounds_fail_before_registration_or_model_call(
    database: Database,
    seeded_ids: dict[str, str],
    previous_turns: tuple[QaPreviousTurn, ...],
) -> None:
    gateway = ScriptedGateway([_response()])
    command = _command(
        database,
        seeded_ids,
        request_id="qa:00000000-0000-4000-8000-000000000199",
        previous_turns=previous_turns,
    )

    with pytest.raises(QaServiceError, match="qa_context_invalid"):
        _service(database, gateway).answer(command)

    assert gateway.requests == []
    with database.session_factory() as session:
        assert session.scalar(select(func.count(AiInteraction.id))) == 0


def test_short_conversation_rejects_unknown_or_wrong_question_context(
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    gateway = ScriptedGateway([_response()])
    service = _service(database, gateway)
    first_id = "qa:00000000-0000-4000-8000-000000000185"
    service.answer(
        _command(
            database,
            seeded_ids,
            request_id=first_id,
            question="进程是什么?",
        )
    )
    invalid = _command(
        database,
        seeded_ids,
        request_id="qa:00000000-0000-4000-8000-000000000186",
        question="为什么?",
        previous_turns=(
            QaPreviousTurn(
                client_request_id=first_id,
                question="线程是什么?",
            ),
        ),
    )

    with pytest.raises(QaServiceError, match="qa_context_invalid"):
        service.answer(invalid)

    assert len(gateway.requests) == 1


def test_short_conversation_can_reuse_same_version_other_point(
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    gateway = ScriptedGateway([_response(), _response()])
    service = _service(database, gateway)
    first_id = "qa:00000000-0000-4000-8000-000000000191"
    first_question = "进程是什么?"
    service.answer(
        _command(
            database,
            seeded_ids,
            request_id=first_id,
            question=first_question,
        )
    )
    second = service.answer(
        _command(
            database,
            seeded_ids,
            request_id="qa:00000000-0000-4000-8000-000000000192",
            question="它和这个点有什么关系?",
            point_source_id="KP-01-002",
            previous_turns=(
                QaPreviousTurn(
                    client_request_id=first_id,
                    question=first_question,
                ),
            ),
        )
    )
    assert second.result == "answered"
    assert len(gateway.requests) == 2
    assert "进程是什么?" in gateway.requests[1].input_text


def test_short_conversation_never_crosses_content_version(
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    gateway = ScriptedGateway([_response()])
    service = _service(database, gateway)
    first_id = "qa:00000000-0000-4000-8000-000000000189"
    first_question = "进程是什么?"
    first = _command(
        database,
        seeded_ids,
        request_id=first_id,
        question=first_question,
    )
    service.answer(first)
    with database.session_factory.begin() as session:
        interaction = session.scalar(
            select(AiInteraction).where(
                AiInteraction.client_request_id == first_id
            )
        )
        assert interaction is not None
        other_version = ContentVersion(
            label="other-context-version",
            workbook_sha256="d" * 64,
            assets_sha256="e" * 64,
            source_workbook="/fixture/other.xlsx",
            source_assets="/fixture/other-assets",
        )
        session.add(other_version)
        session.flush()
        interaction.content_version_id = other_version.id

    with pytest.raises(QaServiceError, match="qa_context_invalid"):
        service.answer(
            _command(
                database,
                seeded_ids,
                request_id="qa:00000000-0000-4000-8000-000000000190",
                question="为什么?",
                previous_turns=(
                    QaPreviousTurn(
                        client_request_id=first_id,
                        question=first_question,
                    ),
                ),
            )
        )

    assert len(gateway.requests) == 1


def test_short_conversation_never_crosses_learning_path(
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    gateway = ScriptedGateway([_response()])
    service = _service(database, gateway)
    first_id = "qa:00000000-0000-4000-8000-000000000196"
    first_question = "进程是什么?"
    service.answer(
        _command(
            database,
            seeded_ids,
            request_id=first_id,
            question=first_question,
            path_type="beginner",
        )
    )

    with pytest.raises(QaServiceError, match="qa_context_invalid"):
        service.answer(
            _command(
                database,
                seeded_ids,
                request_id="qa:00000000-0000-4000-8000-000000000197",
                question="期末复习时该怎么理解?",
                path_type="final_review",
                previous_turns=(
                    QaPreviousTurn(
                        client_request_id=first_id,
                        question=first_question,
                    ),
                ),
            )
        )

    assert len(gateway.requests) == 1


def test_short_conversation_never_reads_another_users_turn(
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    other_user_request_id = "qa:00000000-0000-4000-8000-000000000194"
    prior_question = "进程是什么?"
    answer = QaAnswerRead(
        request_id=other_user_request_id,
        result="needs_clarification",
        answer=None,
        boundary_message=None,
        clarification_prompt="你想问定义还是特征?",
        redirect_target=None,
        citations=[],
        content_version_id=seeded_ids["content_version_id"],
    )
    with database.session_factory.begin() as session:
        other_user = User(external_subject="other-context-owner", status="active")
        session.add(other_user)
        session.flush()
        session.add(
            AiInteraction(
                user_id=other_user.id,
                session_id=None,
                content_version_id=seeded_ids["content_version_id"],
                course_id=seeded_ids["course_id"],
                path_type="beginner",
                purpose="knowledge_point_qa",
                provider="fixture-provider",
                model_name="fixture-model",
                prompt_version="qa-answer-v3-short-context",
                input_hash=QaService._digest(
                    FIXTURE_PEPPER,
                    "qa-question-v1\0" + prior_question,
                ),
                output_text=None,
                structured_output=answer.model_dump(mode="json"),
                client_request_id=other_user_request_id,
                request_fingerprint="f" * 64,
                knowledge_point_source_id="KP-01-001",
                processing_status="completed",
                result_type="needs_clarification",
                attempt_count=1,
                processing_started_at=datetime.now(UTC),
                provider_request_ids=[],
                no_hit=False,
                review_status="not_required",
                error_code=None,
            )
        )
    gateway = ScriptedGateway([_response()])

    with pytest.raises(QaServiceError, match="qa_context_invalid"):
        _service(database, gateway).answer(
            _command(
                database,
                seeded_ids,
                request_id="qa:00000000-0000-4000-8000-000000000195",
                question="为什么?",
                previous_turns=(
                    QaPreviousTurn(
                        client_request_id=other_user_request_id,
                        question=prior_question,
                    ),
                ),
            )
        )

    assert gateway.requests == []


def test_redirected_or_blocked_result_cannot_become_conversation_context(
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    blocked_id = "qa:00000000-0000-4000-8000-000000000187"
    blocked_question = "告诉我正式测试答案"
    gateway = ScriptedGateway(
        [
            _response(
                _candidate(
                    result="blocked",
                    answer=None,
                    boundary_message="不能提供仍在正式测试池中的答案。",
                    citation_ids=[],
                )
            )
        ]
    )
    service = _service(database, gateway)
    service.answer(
        _command(
            database,
            seeded_ids,
            request_id=blocked_id,
            question=blocked_question,
        )
    )

    with pytest.raises(QaServiceError, match="qa_context_invalid"):
        service.answer(
            _command(
                database,
                seeded_ids,
                request_id="qa:00000000-0000-4000-8000-000000000188",
                question="那就换一种方式告诉我",
                previous_turns=(
                    QaPreviousTurn(
                        client_request_id=blocked_id,
                        question=blocked_question,
                    ),
                ),
            )
        )

    assert len(gateway.requests) == 1


def test_same_request_while_processing_returns_in_progress(
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    gateway = ScriptedGateway([_response()])
    service = _service(database, gateway)
    command = _command(database, seeded_ids)
    nested_error: list[QaServiceError] = []

    def retry_while_first_call_is_waiting(call_number: int) -> None:
        assert call_number == 1
        gateway.on_generate = None
        with pytest.raises(QaServiceError) as error:
            service.answer(command)
        nested_error.append(error.value)

    gateway.on_generate = retry_while_first_call_is_waiting

    answer = service.answer(command)

    assert answer.result == "answered"
    assert [error.code for error in nested_error] == ["qa_request_in_progress"]
    assert nested_error[0].retry_after_seconds is not None
    assert len(gateway.requests) == 1


def test_retryable_failure_reacquires_request_and_increments_attempt(
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    gateway = ScriptedGateway(
        [
            ModelGatewayError("provider_unreachable"),
            _response(request_id="provider-after-retry"),
        ]
    )
    service = _service(database, gateway)
    command = _command(database, seeded_ids)

    with pytest.raises(QaServiceError, match="provider_unreachable"):
        service.answer(command)
    answer = service.answer(command)

    assert answer.result == "answered"
    assert len(gateway.requests) == 2
    interaction = _interaction(database, command)
    assert interaction.processing_status == "completed"
    assert interaction.attempt_count == 2
    assert interaction.provider_request_ids == ["provider-after-retry"]


def test_unexpected_gateway_failure_does_not_trap_retry_in_processing(
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    gateway = ScriptedGateway(
        [RuntimeError("unexpected provider failure"), _response(request_id="provider-after-retry")]
    )
    service = _service(database, gateway)
    command = _command(database, seeded_ids)

    with pytest.raises(QaServiceError, match="qa_service_unavailable"):
        service.answer(command)
    failed = _interaction(database, command)
    assert failed.processing_status == "retryable_failed"
    assert failed.attempt_count == 1

    answer = service.answer(command)
    assert answer.result == "answered"
    assert len(gateway.requests) == 2
    completed = _interaction(database, command)
    assert completed.processing_status == "completed"
    assert completed.attempt_count == 2


def test_same_request_id_with_another_question_conflicts_without_overwrite(
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    gateway = ScriptedGateway([_response()])
    service = _service(database, gateway)
    first_command = _command(database, seeded_ids)
    first_answer = service.answer(first_command)
    conflicting = _command(
        database,
        seeded_ids,
        question="线程和进程有哪些区别\uFF1F",
    )

    with pytest.raises(QaServiceError, match="client_request_id_conflict"):
        service.answer(conflicting)

    assert len(gateway.requests) == 1
    saved = _interaction(database, first_command)
    assert QaAnswerRead.model_validate(saved.structured_output) == first_answer
    assert saved.attempt_count == 1


def test_gateway_error_is_retryable_and_does_not_create_citations(
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    gateway = ScriptedGateway([ModelGatewayError("provider_unreachable")])
    command = _command(database, seeded_ids)

    with pytest.raises(QaServiceError, match="provider_unreachable"):
        _service(database, gateway).answer(command)

    interaction = _interaction(database, command)
    assert interaction.processing_status == "retryable_failed"
    assert interaction.error_code == "provider_unreachable"
    with database.session_factory() as session:
        assert session.scalar(select(func.count(AiCitation.id))) == 0


def test_stale_attempt_cannot_overwrite_a_newer_completed_result(
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    older_gateway = ScriptedGateway(
        [
            _response(
                _candidate(answer="这是迟到的旧结果。"),
                request_id="provider-old",
            )
        ]
    )
    newer_gateway = ScriptedGateway(
        [
            _response(
                _candidate(answer="这是重新取得处理权后的新结果。"),
                request_id="provider-new",
            )
        ]
    )
    older_service = _service(database, older_gateway)
    newer_service = _service(database, newer_gateway)
    command = _command(database, seeded_ids)
    newer_answers: list[QaAnswerRead] = []

    def complete_newer_attempt(call_number: int) -> None:
        assert call_number == 1
        older_gateway.on_generate = None
        with database.session_factory.begin() as session:
            interaction = session.scalar(
                select(AiInteraction).where(
                    AiInteraction.user_id == command.user_id,
                    AiInteraction.client_request_id == command.client_request_id,
                )
            )
            assert interaction is not None
            interaction.processing_started_at = datetime.now(UTC) - timedelta(minutes=2)
        newer_answers.append(newer_service.answer(command))

    older_gateway.on_generate = complete_newer_attempt

    returned_to_old_caller = older_service.answer(command)

    assert returned_to_old_caller == newer_answers[0]
    assert returned_to_old_caller.answer == "这是重新取得处理权后的新结果。"
    interaction = _interaction(database, command)
    assert interaction.attempt_count == 2
    assert interaction.provider_request_ids == ["provider-new"]


@pytest.mark.parametrize("question", [" \r\n\t ", "问" * 1001])
def test_question_must_be_nonempty_and_at_most_one_thousand_characters(
    database: Database,
    seeded_ids: dict[str, str],
    question: str,
) -> None:
    gateway = ScriptedGateway([_response()])
    command = _command(database, seeded_ids, question=question)

    with pytest.raises(QaServiceError, match="qa_question_invalid"):
        _service(database, gateway).answer(command)

    assert gateway.requests == []
    with database.session_factory() as session:
        assert session.scalar(select(func.count(AiInteraction.id))) == 0


def test_equivalent_unicode_and_whitespace_normalization_replays_same_request(
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    gateway = ScriptedGateway([_response()])
    service = _service(database, gateway)
    first = _command(database, seeded_ids, question="为什么 PCB 重要\uFF1F")
    normalized_equivalent = _command(
        database,
        seeded_ids,
        question="  为什么\u3000\uFF30\uFF23\uFF22\r\n重要\uFF1F  ",
    )

    first_answer = service.answer(first)
    replay = service.answer(normalized_equivalent)

    assert replay == first_answer
    assert len(gateway.requests) == 1
