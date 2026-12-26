from __future__ import annotations

import hashlib
import hmac
import json
import unicodedata
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal, cast
from urllib.parse import quote

from pydantic import ValidationError
from sqlalchemy import and_, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, aliased, sessionmaker

from os_agent_system.core.config import Settings
from os_agent_system.core.types import utc_now
from os_agent_system.modules.ai.gateway import ModelGateway, ModelRequest, ModelResponse
from os_agent_system.modules.ai.models import AiCitation, AiInteraction
from os_agent_system.modules.ai.qwen import ModelGatewayError
from os_agent_system.modules.content.access import (
    ContentVersionAccessError,
    content_version_for_learning_path,
    learning_path_access_mode,
    require_exam_408_generation_binding,
)
from os_agent_system.modules.content.models import (
    Course,
    Enrollment,
    KnowledgePoint,
    Role,
    UserRole,
)
from os_agent_system.modules.content.review_qa import configure_review_qa_delta_guard
from os_agent_system.modules.identity.database_api import IdentityDatabaseApi
from os_agent_system.modules.learning.course_current_authority import (
    CourseCurrentWriteDenied,
    require_course_current_write_authority,
)
from os_agent_system.modules.learning.exam_408 import (
    Exam408ScopeIncomplete,
    resolve_exam_408_stage_source_ids,
)
from os_agent_system.modules.learning.navigation import (
    NavigationLookupError,
    load_knowledge_point_navigation,
)
from os_agent_system.modules.pilot.learning_access import (
    WithdrawalCheckUnavailable,
    account_has_withdrawn,
)
from os_agent_system.modules.pilot.models import (
    DataDeletionRequest,
    PilotConsentEvent,
)
from os_agent_system.modules.qa.evidence import build_evidence_packet
from os_agent_system.modules.qa.prompting import (
    build_initial_prompt,
    build_repair_prompt,
)
from os_agent_system.modules.qa.record_course_evidence import (
    QA_SCOPE_BLOCK_BOUNDARY,
    merge_peer_hits_into_packet,
)
from os_agent_system.modules.qa.record_course_retrieval import (
    has_exclusive_unscoped_match,
    list_approved_stage_source_ids,
    select_record_course_hits,
)
from os_agent_system.modules.qa.schemas import (
    EvidenceItem,
    EvidencePacket,
    QaAnswerRead,
    QaCitationRead,
    QaCommand,
    QaConversationResultType,
    QaConversationTurn,
    QaMemoryItemRead,
    QaMemoryListRead,
    QaPreviousTurn,
    QaRedirectTargetRead,
    ValidatedQaResult,
)
from os_agent_system.modules.qa.source_retrieval import (
    SOURCE_MATERIAL_RAW_KEY,
    SourceExcerpt,
    retrieve_source_excerpts,
    source_excerpts_from_payload,
)
from os_agent_system.modules.qa.validation import (
    CandidateValidationError,
    validate_candidate,
)

QA_PURPOSE = "knowledge_point_qa"
QA_PROMPT_VERSION = "qa-answer-v4-current-point-first"
QA_REPAIR_PROMPT_VERSION = "qa-answer-v3-short-context-repair"
QA_MAX_PREVIOUS_TURNS = 3
QA_MAX_PREVIOUS_QUESTION_CHARS = 2000
QA_MAX_ASSISTANT_CONTEXT_CHARS_PER_TURN = 1200
QA_CONTEXT_ELIGIBLE_RESULTS = frozenset(
    {"answered", "partial", "needs_clarification"}
)
QA_FORGOTTEN_STATUS = "forgotten"


class QaServiceError(RuntimeError):
    """Safe business or provider error that never contains student/model text."""

    def __init__(
        self,
        code: str,
        *,
        retry_after_seconds: int | None = None,
    ) -> None:
        super().__init__(code)
        self.code = code
        self.retry_after_seconds = retry_after_seconds


@dataclass(frozen=True)
class _ProcessingLease:
    interaction_id: str
    attempt_count: int
    user_id: str
    access_token_id: str
    client_request_id: str
    normalized_question: str
    packet: EvidencePacket
    conversation: tuple[QaConversationTurn, ...]
    skip_gateway: bool
    boundary_message: str | None
    path_type: str
    course_path_binding_id: str | None


def normalize_question(question: str) -> str:
    """Normalize harmless presentation differences before hashing and prompting."""

    normalized = unicodedata.normalize("NFKC", question)
    normalized = normalized.replace("\r\n", "\n").replace("\r", "\n")
    return " ".join(normalized.split())


class QaService:
    def __init__(
        self,
        *,
        session_factory: sessionmaker[Session],
        gateway: ModelGateway,
        settings: Settings,
    ) -> None:
        self._session_factory = session_factory
        self._gateway = gateway
        self._settings = settings

    def answer(self, command: QaCommand) -> QaAnswerRead:
        normalized_question = normalize_question(command.question)
        if not 1 <= len(normalized_question) <= 1000:
            raise QaServiceError("qa_question_invalid")
        if not 1 <= len(command.client_request_id) <= 120:
            raise QaServiceError("client_request_id_invalid")
        normalized_previous_turns = self._normalize_previous_turns(command)

        secret = self._settings.resolved_auth_token_pepper
        if not secret:
            raise QaServiceError("qa_service_unavailable")
        input_hash = self._digest(
            secret,
            "qa-question-v1\0" + normalized_question,
        )
        request_fingerprint = self._digest(
            secret,
            json.dumps(
                {
                    "schema_version": "qa-request-v2-short-context",
                    "course_id": command.course_id,
                    "content_version_id": command.content_version_id,
                    "stage_source_id": command.stage_source_id,
                    "point_source_id": command.point_source_id,
                    "path_type": command.path_type,
                    "question": normalized_question,
                    "previous_turns": [
                        {
                            "client_request_id": turn.client_request_id,
                            "question": turn.question,
                        }
                        for turn in normalized_previous_turns
                    ],
                },
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            ),
        )
        legacy_request_fingerprint = None
        if not normalized_previous_turns and command.path_type == "beginner":
            legacy_request_fingerprint = self._digest(
                secret,
                "\0".join(
                    (
                        "qa-request-v1",
                        command.course_id,
                        command.content_version_id,
                        command.stage_source_id,
                        command.point_source_id,
                        normalized_question,
                    )
                ),
            )

        registration = self._register_or_replay(
            command=command,
            normalized_question=normalized_question,
            normalized_previous_turns=normalized_previous_turns,
            input_hash=input_hash,
            request_fingerprint=request_fingerprint,
            legacy_request_fingerprint=legacy_request_fingerprint,
        )
        if isinstance(registration, QaAnswerRead):
            return registration

        if registration.skip_gateway:
            return self._finish_success(
                registration,
                ValidatedQaResult(
                    result="blocked",
                    answer=None,
                    boundary_message=registration.boundary_message,
                    clarification_prompt=None,
                    citations=(),
                    redirect=None,
                ),
                ModelResponse(
                    text="",
                    citations=(),
                    no_hit=True,
                    provider="none",
                    model_name="none",
                ),
                [],
                no_hit=True,
            )

        provider_request_ids: list[str] = []
        try:
            first_response = self._gateway.generate(
                ModelRequest(
                    purpose="course_qa",
                    prompt_version=QA_PROMPT_VERSION,
                    input_text=build_initial_prompt(
                        registration.normalized_question,
                        registration.packet,
                        registration.conversation,
                    ),
                )
            )
            self._remember_provider_request(first_response, provider_request_ids)
            try:
                validated = validate_candidate(
                    first_response.text,
                    registration.packet,
                )
                final_response = first_response
            except CandidateValidationError as error:
                if not error.repairable:
                    raise QaServiceError("qa_model_response_invalid") from None
                repair_response = self._gateway.generate(
                    ModelRequest(
                        purpose="course_qa",
                        prompt_version=QA_REPAIR_PROMPT_VERSION,
                        input_text=build_repair_prompt(
                            registration.normalized_question,
                            registration.packet,
                            first_response.text,
                            (error.code,),
                            registration.conversation,
                        ),
                    )
                )
                self._remember_provider_request(
                    repair_response,
                    provider_request_ids,
                )
                try:
                    validated = validate_candidate(
                        repair_response.text,
                        registration.packet,
                    )
                except CandidateValidationError:
                    raise QaServiceError("qa_model_response_invalid") from None
                final_response = repair_response
        except ModelGatewayError as error:
            service_error = QaServiceError(error.code)
            replay = self._finish_failure(
                registration,
                service_error,
                provider_request_ids,
            )
            if replay is not None:
                return replay
            raise service_error from None
        except QaServiceError as error:
            replay = self._finish_failure(
                registration,
                error,
                provider_request_ids,
            )
            if replay is not None:
                return replay
            raise
        except Exception:
            service_error = QaServiceError("qa_service_unavailable")
            replay = self._finish_failure(
                registration,
                service_error,
                provider_request_ids,
            )
            if replay is not None:
                return replay
            raise service_error from None

        return self._finish_success(
            registration,
            validated,
            final_response,
            provider_request_ids,
        )

    @staticmethod
    def _digest(secret: str, payload: str) -> str:
        return hmac.new(
            secret.encode("utf-8"),
            payload.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()

    @staticmethod
    def _remember_provider_request(
        response: ModelResponse,
        destination: list[str],
    ) -> None:
        if response.request_id and response.request_id not in destination:
            destination.append(response.request_id)

    def _register_or_replay(
        self,
        *,
        command: QaCommand,
        normalized_question: str,
        normalized_previous_turns: tuple[QaPreviousTurn, ...],
        input_hash: str,
        request_fingerprint: str,
        legacy_request_fingerprint: str | None,
    ) -> QaAnswerRead | _ProcessingLease:
        try:
            return self._register_or_replay_once(
                command=command,
                normalized_question=normalized_question,
                normalized_previous_turns=normalized_previous_turns,
                input_hash=input_hash,
                request_fingerprint=request_fingerprint,
                legacy_request_fingerprint=legacy_request_fingerprint,
                allow_create=True,
            )
        except IntegrityError:
            return self._register_or_replay_once(
                command=command,
                normalized_question=normalized_question,
                normalized_previous_turns=normalized_previous_turns,
                input_hash=input_hash,
                request_fingerprint=request_fingerprint,
                legacy_request_fingerprint=legacy_request_fingerprint,
                allow_create=False,
            )

    def _register_or_replay_once(
        self,
        *,
        command: QaCommand,
        normalized_question: str,
        normalized_previous_turns: tuple[QaPreviousTurn, ...],
        input_hash: str,
        request_fingerprint: str,
        legacy_request_fingerprint: str | None,
        allow_create: bool,
    ) -> QaAnswerRead | _ProcessingLease:
        now = utc_now()
        with self._session_factory.begin() as session:
            packet, skip_gateway, boundary_message = self._authorize_and_build_packet(
                session,
                command,
                normalized_question=normalized_question,
                peer_question="\n".join(
                    [normalized_question, *(turn.question for turn in normalized_previous_turns)]
                ),
            )
            if command.path_type == "exam_408" and command.course_path_binding_id is None:
                raise QaServiceError("content_generation_changed")
            binding_id = self._require_generation_authority(
                session,
                user_id=command.user_id,
                course_id=command.course_id,
                content_version_id=command.content_version_id,
                path_type=command.path_type,
                binding_id=command.course_path_binding_id,
            )
            interaction = session.scalar(
                select(AiInteraction)
                .where(
                    AiInteraction.user_id == command.user_id,
                    AiInteraction.client_request_id == command.client_request_id,
                )
                .with_for_update()
            )
            if interaction is not None:
                if interaction.course_path_binding_id != binding_id:
                    raise QaServiceError("content_generation_changed")
                accepted_fingerprints = {request_fingerprint}
                if legacy_request_fingerprint is not None:
                    accepted_fingerprints.add(legacy_request_fingerprint)
                if interaction.request_fingerprint not in accepted_fingerprints:
                    raise QaServiceError("client_request_id_conflict")
                if (
                    interaction.course_id != command.course_id
                    or interaction.path_type != command.path_type
                ):
                    raise QaServiceError("client_request_id_conflict")
                if interaction.processing_status == "completed":
                    return self._read_completed(session, interaction)
                if interaction.processing_status == "processing" and not self._is_stale(
                    interaction.processing_started_at,
                    now,
                ):
                    raise QaServiceError(
                        "qa_request_in_progress",
                        retry_after_seconds=2,
                    )
                if interaction.processing_status not in {
                    "processing",
                    "retryable_failed",
                }:
                    raise QaServiceError("qa_state_invalid")
                conversation = self._load_conversation_context(
                    session,
                    command=command,
                    previous_turns=normalized_previous_turns,
                    binding_id=binding_id,
                )
                interaction.processing_status = "processing"
                interaction.processing_started_at = now
                interaction.attempt_count += 1
                interaction.prompt_version = QA_PROMPT_VERSION
                interaction.error_code = None
                interaction.result_type = None
                interaction.structured_output = None
                interaction.output_text = None
                attempt_count = interaction.attempt_count
            else:
                if not allow_create:
                    raise QaServiceError("qa_request_state_unavailable")
                conversation = self._load_conversation_context(
                    session,
                    command=command,
                    previous_turns=normalized_previous_turns,
                    binding_id=binding_id,
                )
                interaction = AiInteraction(
                    user_id=command.user_id,
                    session_id=None,
                    content_version_id=command.content_version_id,
                    course_id=command.course_id,
                    course_path_binding_id=binding_id,
                    path_type=command.path_type,
                    purpose=QA_PURPOSE,
                    provider="pending",
                    model_name="pending",
                    prompt_version=QA_PROMPT_VERSION,
                    input_hash=input_hash,
                    output_text=None,
                    structured_output=None,
                    client_request_id=command.client_request_id,
                    request_fingerprint=request_fingerprint,
                    knowledge_point_source_id=command.point_source_id,
                    processing_status="processing",
                    result_type=None,
                    attempt_count=1,
                    processing_started_at=now,
                    provider_request_ids=[],
                    no_hit=False,
                    review_status="not_required",
                    error_code=None,
                )
                session.add(interaction)
                session.flush()
                attempt_count = 1

            return _ProcessingLease(
                interaction_id=interaction.id,
                attempt_count=attempt_count,
                user_id=command.user_id,
                access_token_id=command.access_token_id,
                client_request_id=command.client_request_id,
                normalized_question=normalized_question,
                packet=packet,
                conversation=conversation,
                skip_gateway=skip_gateway,
                boundary_message=boundary_message,
                path_type=command.path_type,
                course_path_binding_id=binding_id,
            )

    def _normalize_previous_turns(
        self,
        command: QaCommand,
    ) -> tuple[QaPreviousTurn, ...]:
        if len(command.previous_turns) > QA_MAX_PREVIOUS_TURNS:
            raise QaServiceError("qa_context_invalid")
        normalized: list[QaPreviousTurn] = []
        seen_request_ids: set[str] = set()
        total_question_chars = 0
        for turn in command.previous_turns:
            question = normalize_question(turn.question)
            if not 1 <= len(question) <= 1000:
                raise QaServiceError("qa_context_invalid")
            request_id = turn.client_request_id
            if (
                not 1 <= len(request_id) <= 120
                or not request_id.startswith("qa:")
                or request_id == command.client_request_id
                or request_id in seen_request_ids
            ):
                raise QaServiceError("qa_context_invalid")
            total_question_chars += len(question)
            if total_question_chars > QA_MAX_PREVIOUS_QUESTION_CHARS:
                raise QaServiceError("qa_context_invalid")
            seen_request_ids.add(request_id)
            normalized.append(
                QaPreviousTurn(
                    client_request_id=request_id,
                    question=question,
                )
            )
        return tuple(normalized)

    def _load_conversation_context(
        self,
        session: Session,
        *,
        command: QaCommand,
        previous_turns: tuple[QaPreviousTurn, ...],
        binding_id: str | None,
    ) -> tuple[QaConversationTurn, ...]:
        if not previous_turns:
            return ()
        request_ids = tuple(turn.client_request_id for turn in previous_turns)
        interactions = list(
            session.scalars(
                select(AiInteraction).where(
                    AiInteraction.user_id == command.user_id,
                    AiInteraction.course_id == command.course_id,
                    AiInteraction.path_type == command.path_type,
                    AiInteraction.course_path_binding_id == binding_id,
                    AiInteraction.client_request_id.in_(request_ids),
                )
            )
        )
        interaction_by_request_id = {
            interaction.client_request_id: interaction
            for interaction in interactions
            if interaction.client_request_id is not None
        }
        secret = self._settings.resolved_auth_token_pepper
        if not secret:
            raise QaServiceError("qa_service_unavailable")

        conversation: list[QaConversationTurn] = []
        for turn in previous_turns:
            interaction = interaction_by_request_id.get(turn.client_request_id)
            expected_input_hash = self._digest(
                secret,
                "qa-question-v1\0" + turn.question,
            )
            if (
                interaction is None
                or interaction.purpose != QA_PURPOSE
                or interaction.content_version_id != command.content_version_id
                or interaction.course_id != command.course_id
                or interaction.path_type != command.path_type
                or interaction.processing_status != "completed"
                or interaction.result_type not in QA_CONTEXT_ELIGIBLE_RESULTS
                or not hmac.compare_digest(
                    interaction.input_hash,
                    expected_input_hash,
                )
            ):
                raise QaServiceError("qa_context_invalid")
            try:
                answer = self._read_completed(session, interaction)
            except QaServiceError:
                raise QaServiceError("qa_context_invalid") from None
            if (
                answer.result not in QA_CONTEXT_ELIGIBLE_RESULTS
                or answer.result != interaction.result_type
            ):
                raise QaServiceError("qa_context_invalid")
            assistant_message = self._assistant_context_message(answer)
            if not assistant_message:
                raise QaServiceError("qa_context_invalid")
            conversation.append(
                QaConversationTurn(
                    question=turn.question,
                    result=cast(QaConversationResultType, answer.result),
                    assistant_message=assistant_message,
                )
            )
        return tuple(conversation)

    @staticmethod
    def _assistant_context_message(answer: QaAnswerRead) -> str:
        parts: list[str] = []
        if answer.answer:
            parts.append(answer.answer)
        if answer.boundary_message:
            parts.append(f"边界说明: {answer.boundary_message}")
        if answer.clarification_prompt:
            parts.append(answer.clarification_prompt)
        compact = " ".join(" ".join(parts).split())
        return compact[:QA_MAX_ASSISTANT_CONTEXT_CHARS_PER_TURN]

    def _authorize_and_build_packet(
        self,
        session: Session,
        command: QaCommand,
        *,
        normalized_question: str,
        peer_question: str | None = None,
    ) -> tuple[EvidencePacket, bool, str | None]:
        if not IdentityDatabaseApi(session).lock_and_validate_token_subject(
            access_token_id=command.access_token_id,
            user_id=command.user_id,
        ):
            raise QaServiceError("invalid_access_token")

        open_deletion = session.scalar(
            select(DataDeletionRequest.id)
            .where(
                DataDeletionRequest.user_id == command.user_id,
                DataDeletionRequest.status.in_(("pending", "in_progress")),
            )
            .limit(1)
        )
        if open_deletion is not None:
            raise QaServiceError("pilot_consent_withdrawn")

        consent = session.scalar(
            select(PilotConsentEvent)
            .where(
                PilotConsentEvent.user_id == command.user_id,
                PilotConsentEvent.consent_version
                == self._settings.pilot_consent_version,
                PilotConsentEvent.policy_sha256
                == self._settings.pilot_consent_policy_sha256,
            )
            .order_by(
                PilotConsentEvent.occurred_at.desc(),
                PilotConsentEvent.id.desc(),
            )
            .limit(1)
        )
        if consent is None or consent.decision != "granted":
            raise QaServiceError("pilot_consent_required")

        course = session.get(Course, command.course_id)
        if course is None or course.status != "active":
            raise QaServiceError("course_not_found")
        enrollment_id = session.scalar(
            select(Enrollment.id).where(
                Enrollment.user_id == command.user_id,
                Enrollment.course_id == command.course_id,
                Enrollment.status == "active",
            )
        )
        if enrollment_id is None:
            raise QaServiceError("active_enrollment_required")
        student_scope = session.scalar(
            select(UserRole.id)
            .join(Role, Role.id == UserRole.role_id)
            .where(
                UserRole.user_id == command.user_id,
                Role.code == "student",
                or_(
                    and_(
                        UserRole.scope_type == "system",
                        UserRole.scope_id.is_(None),
                    ),
                    and_(
                        UserRole.scope_type == "course",
                        UserRole.scope_id == command.course_id,
                    ),
                ),
            )
            .limit(1)
        )
        if student_scope is None:
            raise QaServiceError("role_scope_required")

        self._require_generation_authority(
            session,
            user_id=command.user_id,
            course_id=command.course_id,
            content_version_id=command.content_version_id,
            path_type=command.path_type,
        )

        content_version = content_version_for_learning_path(
            session,
            command.user_id,
            course_id=command.course_id,
            path_type=command.path_type,
        )
        if (
            content_version is None
            or content_version.id != command.content_version_id
        ):
            raise QaServiceError("content_version_changed") from None
        if (
            learning_path_access_mode(content_version, command.path_type)
            == "teacher_review_online"
        ):
            raise QaServiceError("teacher_review_read_only")

        if command.path_type == "final_review":
            stage_source_ids = tuple(
                self._settings.final_review_stage_source_ids
            )
        elif command.path_type == "exam_408":
            try:
                stage_source_ids = resolve_exam_408_stage_source_ids(
                    session,
                    command.content_version_id,
                    self._settings.exam_408_stage_source_ids,
                )
            except Exam408ScopeIncomplete:
                raise QaServiceError("exam_408_scope_incomplete") from None
        else:
            stage_source_ids = tuple(self._settings.beginner_stage_source_ids)

        try:
            point = load_knowledge_point_navigation(
                session,
                user_id=command.user_id,
                course_id=command.course_id,
                content_version_id=command.content_version_id,
                stage_source_id=command.stage_source_id,
                point_source_id=command.point_source_id,
                stage_source_ids=stage_source_ids,
                include_exam_extension=command.path_type == "exam_408",
                path_type=command.path_type,
            )
        except NavigationLookupError as error:
            raise QaServiceError(error.code) from None
        point_record = session.scalar(
            select(KnowledgePoint).where(
                KnowledgePoint.content_version_id == command.content_version_id,
                KnowledgePoint.source_id == command.point_source_id,
                KnowledgePoint.review_status == "approved",
            )
        )
        source_excerpts: tuple[SourceExcerpt, ...] = ()
        if point_record is not None:
            source_excerpts = retrieve_source_excerpts(
                normalized_question,
                source_excerpts_from_payload(
                    point_record.raw_data.get(SOURCE_MATERIAL_RAW_KEY)
                ),
                limit=3,
            )
        packet = build_evidence_packet(point, source_excerpts=source_excerpts)
        stage_ids = list_approved_stage_source_ids(
            session,
            content_version_id=command.content_version_id,
        )
        hits = select_record_course_hits(
            session,
            content_version_id=command.content_version_id,
            stage_source_ids=stage_ids,
            question=peer_question or normalized_question,
        )
        packet = merge_peer_hits_into_packet(
            packet,
            hits,
            question=peer_question or normalized_question,
            content_version=content_version,
            exclude_source_id=command.point_source_id,
        )
        skip_gateway = has_exclusive_unscoped_match(
            session,
            content_version_id=command.content_version_id,
            question=normalized_question,
            in_scope_stage_source_ids=stage_ids,
        )
        return (
            packet,
            skip_gateway,
            QA_SCOPE_BLOCK_BOUNDARY if skip_gateway else None,
        )

    def list_memory(
        self,
        *,
        user_id: str,
        access_token_id: str,
        course_id: str,
        content_version_id: str,
        path_type: str = "beginner",
        chapter: str | None = None,
        point_source_id: str | None = None,
        keyword: str | None = None,
        offset: int = 0,
        limit: int = 50,
    ) -> QaMemoryListRead:
        with self._session_factory.begin() as session:
            self._require_memory_actor(
                session,
                user_id=user_id,
                access_token_id=access_token_id,
                course_id=course_id,
                content_version_id=content_version_id,
                path_type=path_type,
                history_only=True,
            )
            point = aliased(KnowledgePoint)
            query = (
                select(AiInteraction, point.name, point.chapter)
                .outerjoin(
                    point,
                    and_(
                        point.content_version_id == content_version_id,
                        point.source_id == AiInteraction.knowledge_point_source_id,
                        point.review_status == "approved",
                    ),
                )
                .where(
                    AiInteraction.user_id == user_id,
                    AiInteraction.course_id == course_id,
                    AiInteraction.content_version_id == content_version_id,
                    AiInteraction.path_type == path_type,
                    AiInteraction.purpose == QA_PURPOSE,
                    AiInteraction.processing_status == "completed",
                )
            )
            if chapter:
                query = query.where(point.chapter == chapter.strip())
            if point_source_id:
                query = query.where(
                    AiInteraction.knowledge_point_source_id == point_source_id.strip()
                )
            if keyword and keyword.strip():
                escaped = (
                    keyword.strip()
                    .replace("\\", "\\\\")
                    .replace("%", "\\%")
                    .replace("_", "\\_")
                )
                pattern = f"%{escaped}%"
                query = query.where(or_(
                    point.name.ilike(pattern, escape="\\"),
                    point.chapter.ilike(pattern, escape="\\"),
                    AiInteraction.structured_output["answer"].as_string()
                    .ilike(pattern, escape="\\"),
                ))
            rows = list(session.execute(
                query.order_by(
                    AiInteraction.created_at.desc(),
                    AiInteraction.id.desc(),
                ).offset(offset).limit(limit + 1)
            ).tuples())
            items: list[QaMemoryItemRead] = []
            for interaction, point_title, point_chapter in rows[:limit]:
                preview = None
                payload = interaction.structured_output
                if isinstance(payload, dict):
                    answer = payload.get("answer")
                    if isinstance(answer, str) and answer.strip():
                        preview = " ".join(answer.split())[:240]
                items.append(
                    QaMemoryItemRead(
                        interaction_id=interaction.id,
                        client_request_id=interaction.client_request_id or "",
                        knowledge_point_source_id=(
                            interaction.knowledge_point_source_id
                        ),
                        knowledge_point_title=point_title,
                        chapter=point_chapter,
                        result=interaction.result_type,
                        created_at=interaction.created_at,
                        assistant_preview=preview,
                    )
                )
            return QaMemoryListRead(
                content_version_id=content_version_id,
                items=items,
                next_offset=(offset + limit if len(rows) > limit else None),
            )

    def read_memory(
        self,
        *,
        user_id: str,
        access_token_id: str,
        course_id: str,
        content_version_id: str,
        interaction_id: str,
        path_type: str = "beginner",
    ) -> QaAnswerRead:
        with self._session_factory.begin() as session:
            self._require_memory_actor(
                session, user_id=user_id, access_token_id=access_token_id,
                course_id=course_id, content_version_id=content_version_id,
                path_type=path_type,
                history_only=True,
            )
            interaction = session.scalar(select(AiInteraction).where(
                AiInteraction.id == interaction_id,
                AiInteraction.user_id == user_id,
                AiInteraction.course_id == course_id,
                AiInteraction.content_version_id == content_version_id,
                AiInteraction.path_type == path_type,
                AiInteraction.purpose == QA_PURPOSE,
                AiInteraction.processing_status == "completed",
            ))
            if interaction is None:
                raise QaServiceError("qa_memory_not_found")
            return self._read_completed(session, interaction)

    def forget_memory(
        self,
        *,
        user_id: str,
        access_token_id: str,
        course_id: str,
        content_version_id: str,
        path_type: str = "beginner",
        interaction_id: str,
    ) -> None:
        with self._session_factory.begin() as session:
            self._require_memory_actor(
                session,
                user_id=user_id,
                access_token_id=access_token_id,
                course_id=course_id,
                content_version_id=content_version_id,
                path_type=path_type,
                history_only=True,
            )
            self._require_generation_authority(
                session,
                user_id=user_id,
                course_id=course_id,
                content_version_id=content_version_id,
                path_type=path_type,
            )
            self._require_learning_path_content_version(
                session,
                user_id=user_id,
                course_id=course_id,
                content_version_id=content_version_id,
                path_type=path_type,
            )
            interaction = session.scalar(
                select(AiInteraction)
                .where(
                    AiInteraction.id == interaction_id,
                    AiInteraction.user_id == user_id,
                    AiInteraction.course_id == course_id,
                    AiInteraction.content_version_id == content_version_id,
                    AiInteraction.path_type == path_type,
                    AiInteraction.purpose == QA_PURPOSE,
                )
                .with_for_update()
            )
            if interaction is None:
                raise QaServiceError("qa_memory_not_found")
            self._require_generation_authority(
                session,
                user_id=user_id,
                course_id=course_id,
                content_version_id=content_version_id,
                path_type=path_type,
                binding_id=interaction.course_path_binding_id,
            )
            interaction.processing_status = QA_FORGOTTEN_STATUS
            interaction.updated_at = utc_now()

    def _require_memory_actor(
        self,
        session: Session,
        *,
        user_id: str,
        access_token_id: str,
        course_id: str,
        content_version_id: str,
        path_type: str,
        history_only: bool = False,
    ) -> None:
        if not IdentityDatabaseApi(session).lock_and_validate_token_subject(
            access_token_id=access_token_id,
            user_id=user_id,
        ):
            raise QaServiceError("invalid_access_token")
        open_deletion = session.scalar(
            select(DataDeletionRequest.id)
            .where(
                DataDeletionRequest.user_id == user_id,
                DataDeletionRequest.status.in_(("pending", "in_progress")),
            )
            .limit(1)
        )
        if open_deletion is not None:
            raise QaServiceError("pilot_consent_withdrawn")
        if self._settings.learning_notice_only:
            # Viewing/removing one's saved answers needs no fabricated grant.
            # This does not enable new model requests or change their write gates.
            try:
                withdrawn = account_has_withdrawn(session, self._settings, user_id)
            except WithdrawalCheckUnavailable as error:
                raise QaServiceError("withdrawal_check_unavailable") from error
            if withdrawn:
                raise QaServiceError("pilot_consent_withdrawn")
        if not self._settings.learning_notice_only or not history_only:
            consent = session.scalar(
                select(PilotConsentEvent)
                .where(
                    PilotConsentEvent.user_id == user_id,
                    PilotConsentEvent.consent_version == self._settings.pilot_consent_version,
                    PilotConsentEvent.policy_sha256 == self._settings.pilot_consent_policy_sha256,
                )
                .order_by(PilotConsentEvent.occurred_at.desc(), PilotConsentEvent.id.desc())
                .limit(1)
            )
            if consent is None or consent.decision != "granted":
                raise QaServiceError("pilot_consent_required")
        course = session.get(Course, course_id)
        if course is None or course.status != "active":
            raise QaServiceError("course_not_found")
        enrollment_id = session.scalar(
            select(Enrollment.id).where(
                Enrollment.user_id == user_id,
                Enrollment.course_id == course_id,
                Enrollment.status == "active",
            )
        )
        if enrollment_id is None:
            raise QaServiceError("active_enrollment_required")
        student_scope = session.scalar(
            select(UserRole.id)
            .join(Role, Role.id == UserRole.role_id)
            .where(
                UserRole.user_id == user_id,
                Role.code == "student",
                or_(
                    and_(
                        UserRole.scope_type == "system",
                        UserRole.scope_id.is_(None),
                    ),
                    and_(
                        UserRole.scope_type == "course",
                        UserRole.scope_id == course_id,
                    ),
                ),
            )
            .limit(1)
        )
        if student_scope is None:
            raise QaServiceError("role_scope_required")

    def _require_learning_path_content_version(
        self,
        session: Session,
        *,
        user_id: str,
        course_id: str,
        content_version_id: str,
        path_type: str,
    ) -> None:
        content_version = content_version_for_learning_path(
            session,
            user_id,
            course_id=course_id,
            path_type=path_type,
        )
        if content_version is None or content_version.id != content_version_id:
            raise QaServiceError("content_version_changed") from None
        if (
            learning_path_access_mode(content_version, path_type)
            == "teacher_review_online"
        ):
            raise QaServiceError("teacher_review_read_only")

    def _require_generation_authority(
        self,
        session: Session,
        *,
        user_id: str,
        course_id: str,
        content_version_id: str,
        path_type: str,
        binding_id: str | None = None,
    ) -> str | None:
        if path_type == "exam_408":
            try:
                return require_exam_408_generation_binding(
                    session,
                    course_id=course_id,
                    content_version_id=content_version_id,
                    binding_id=binding_id,
                )
            except ContentVersionAccessError as error:
                raise QaServiceError(error.code) from None
        try:
            authority = require_course_current_write_authority(
                session,
                user_id=user_id,
                course_id=course_id,
                content_version_id=content_version_id,
                path_type=cast(Literal["beginner", "final_review"], path_type),
                binding_id=binding_id,
            )
        except CourseCurrentWriteDenied as error:
            raise QaServiceError(error.code) from None
        if authority.access_mode == "review_qa":
            configure_review_qa_delta_guard(
                session,
                user_id=user_id,
                course_id=course_id,
                course_path_binding_id=authority.binding_id,
                content_version_id=authority.content_version_id,
                event_type="qa_interaction_generated",
            )
        return authority.binding_id

    def _require_finish_authority(
        self,
        session: Session,
        *,
        user_id: str,
        access_token_id: str,
        course_id: str,
        content_version_id: str,
        path_type: str,
        binding_id: str | None = None,
    ) -> None:
        self._require_memory_actor(
            session,
            user_id=user_id,
            access_token_id=access_token_id,
            course_id=course_id,
            content_version_id=content_version_id,
            path_type=path_type,
            history_only=False,
        )
        self._require_generation_authority(
            session,
            user_id=user_id,
            course_id=course_id,
            content_version_id=content_version_id,
            path_type=path_type,
            binding_id=binding_id,
        )
        self._require_learning_path_content_version(
            session,
            user_id=user_id,
            course_id=course_id,
            content_version_id=content_version_id,
            path_type=path_type,
        )

    def _is_stale(
        self,
        started_at: datetime | None,
        now: datetime,
    ) -> bool:
        if started_at is None:
            return True
        if started_at.tzinfo is None:
            started_at = started_at.replace(tzinfo=UTC)
        stale_after = timedelta(
            seconds=self._settings.model_timeout_seconds + 30,
        )
        return started_at + stale_after <= now

    def _finish_success(
        self,
        lease: _ProcessingLease,
        validated: ValidatedQaResult,
        model_response: ModelResponse,
        provider_request_ids: list[str],
        *,
        no_hit: bool = False,
    ) -> QaAnswerRead:
        answer = self._build_answer(lease, validated)
        authority_error: QaServiceError | None = None
        with self._session_factory.begin() as session:
            try:
                self._require_finish_authority(
                    session,
                    user_id=lease.user_id,
                    access_token_id=lease.access_token_id,
                    course_id=lease.packet.course_id,
                    content_version_id=lease.packet.content_version_id,
                    path_type=lease.path_type,
                    binding_id=lease.course_path_binding_id,
                )
            except QaServiceError as error:
                authority_error = error
            interaction = session.scalar(
                select(AiInteraction)
                .where(AiInteraction.id == lease.interaction_id)
                .with_for_update()
            )
            if interaction is None:
                raise QaServiceError("qa_state_invalid")
            if authority_error is None:
                try:
                    self._require_finish_authority(
                        session,
                        user_id=lease.user_id,
                        access_token_id=lease.access_token_id,
                        course_id=lease.packet.course_id,
                        content_version_id=lease.packet.content_version_id,
                        path_type=lease.path_type,
                        binding_id=interaction.course_path_binding_id,
                    )
                except QaServiceError as error:
                    authority_error = error
            if interaction.processing_status == "completed":
                completed = self._read_completed(session, interaction)
                if authority_error is not None:
                    raise authority_error
                return completed
            if (
                interaction.processing_status != "processing"
                or interaction.attempt_count != lease.attempt_count
            ):
                raise QaServiceError(
                    "qa_request_in_progress",
                    retry_after_seconds=2,
                )

            if authority_error is not None:
                interaction.processing_status = "retryable_failed"
                interaction.result_type = None
                interaction.structured_output = None
                interaction.output_text = None
                interaction.error_code = authority_error.code
                interaction.provider_request_ids = self._merge_request_ids(
                    interaction.provider_request_ids,
                    provider_request_ids,
                )
            else:
                interaction.processing_status = "completed"
                interaction.result_type = validated.result
                interaction.structured_output = answer.model_dump(mode="json")
                interaction.output_text = None
                interaction.provider = model_response.provider or "unknown"
                interaction.model_name = model_response.model_name or "unknown"
                interaction.provider_request_ids = self._merge_request_ids(
                    interaction.provider_request_ids,
                    provider_request_ids,
                )
                interaction.error_code = None
                interaction.no_hit = no_hit

                for item in self._unique_citations(validated.citations):
                    session.add(
                        AiCitation(
                            interaction_id=interaction.id,
                            source_type=item.kind,
                            source_id=(
                                item.relation_source_id
                                or item.redirect_source_id
                                or lease.packet.point_source_id
                            ),
                            evidence_id=item.evidence_id,
                            label=item.label,
                            source_position=item.source_reference,
                            content_sha256=item.content_sha256,
                            excerpt=None,
                        )
                    )
            session.flush()
        if authority_error is not None:
            raise authority_error
        return answer

    def _finish_failure(
        self,
        lease: _ProcessingLease,
        error: QaServiceError,
        provider_request_ids: list[str],
    ) -> QaAnswerRead | None:
        with self._session_factory.begin() as session:
            authority_error: QaServiceError | None = None
            try:
                self._require_finish_authority(
                    session,
                    user_id=lease.user_id,
                    access_token_id=lease.access_token_id,
                    course_id=lease.packet.course_id,
                    content_version_id=lease.packet.content_version_id,
                    path_type=lease.path_type,
                    binding_id=lease.course_path_binding_id,
                )
            except QaServiceError as caught:
                authority_error = caught
            interaction = session.scalar(
                select(AiInteraction)
                .where(AiInteraction.id == lease.interaction_id)
                .with_for_update()
            )
            if interaction is None:
                return None
            if authority_error is None:
                try:
                    self._require_finish_authority(
                        session,
                        user_id=lease.user_id,
                        access_token_id=lease.access_token_id,
                        course_id=lease.packet.course_id,
                        content_version_id=lease.packet.content_version_id,
                        path_type=lease.path_type,
                        binding_id=interaction.course_path_binding_id,
                    )
                except QaServiceError as caught:
                    authority_error = caught
            if interaction.processing_status == "completed":
                if authority_error is not None:
                    raise authority_error
                return self._read_completed(session, interaction)
            if (
                interaction.processing_status == "processing"
                and interaction.attempt_count == lease.attempt_count
            ):
                interaction.processing_status = "retryable_failed"
                interaction.result_type = None
                interaction.structured_output = None
                interaction.output_text = None
                interaction.error_code = (
                    authority_error.code if authority_error is not None else error.code
                )
                interaction.provider_request_ids = self._merge_request_ids(
                    interaction.provider_request_ids,
                    provider_request_ids,
                )
        if authority_error is not None:
            raise authority_error
        return None

    def _build_answer(
        self,
        lease: _ProcessingLease,
        validated: ValidatedQaResult,
    ) -> QaAnswerRead:
        redirect = validated.redirect
        redirect_target = None
        if redirect is not None:
            stage_source_id = (
                redirect.redirect_stage_source_id or lease.packet.stage_source_id
            )
            redirect_target = QaRedirectTargetRead(
                name=redirect.redirect_name or "相关知识点",
                url=(
                    f"/learn/points/{quote(redirect.redirect_source_id or '', safe='')}"
                    f"?courseId={quote(lease.packet.course_id, safe='')}"
                    f"&stageId={quote(stage_source_id, safe='')}"
                    + (
                        f"&pathType={quote(lease.path_type, safe='')}"
                        if lease.path_type != "beginner"
                        else ""
                    )
                ),
            )
        citations = [
            QaCitationRead(
                evidence_id=item.evidence_id,
                label=item.label,
                source_reference=item.source_reference,
                content_version_label=item.content_version_label,
            )
            for item in self._unique_citations(validated.citations)
        ]
        return QaAnswerRead(
            request_id=lease.client_request_id,
            result=validated.result,
            answer=validated.answer,
            boundary_message=validated.boundary_message,
            clarification_prompt=validated.clarification_prompt,
            redirect_target=redirect_target,
            citations=citations,
            content_version_id=lease.packet.content_version_id,
        )

    @staticmethod
    def _unique_citations(
        citations: tuple[EvidenceItem, ...],
    ) -> tuple[EvidenceItem, ...]:
        return tuple({item.evidence_id: item for item in citations}.values())

    @staticmethod
    def _merge_request_ids(
        existing: list[str],
        new: list[str],
    ) -> list[str]:
        return list(dict.fromkeys([*existing, *new]))

    def _read_completed(
        self,
        session: Session,
        interaction: AiInteraction,
    ) -> QaAnswerRead:
        try:
            answer = QaAnswerRead.model_validate(interaction.structured_output)
        except ValidationError:
            raise QaServiceError("qa_state_invalid") from None
        citation_ids = list(
            session.scalars(
                select(AiCitation.evidence_id)
                .where(AiCitation.interaction_id == interaction.id)
                .order_by(AiCitation.evidence_id)
            )
        )
        if (
            interaction.client_request_id != answer.request_id
            or interaction.content_version_id != answer.content_version_id
            or citation_ids
            != sorted(citation.evidence_id for citation in answer.citations)
        ):
            raise QaServiceError("qa_state_invalid")
        return answer
