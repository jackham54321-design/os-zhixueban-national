from __future__ import annotations

import hashlib
import hmac
import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from urllib.parse import quote

from pydantic import ValidationError
from sqlalchemy import and_, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from os_agent_system.core.config import Settings
from os_agent_system.core.types import utc_now
from os_agent_system.modules.ai.gateway import ModelGateway, ModelRequest, ModelResponse
from os_agent_system.modules.ai.models import AiCitation, AiInteraction
from os_agent_system.modules.ai.qwen import ModelGatewayError
from os_agent_system.modules.content.access import content_version_for_learning_path
from os_agent_system.modules.content.models import Course, Enrollment, Role, UserRole
from os_agent_system.modules.identity.database_api import IdentityDatabaseApi
from os_agent_system.modules.pilot.models import DataDeletionRequest, PilotConsentEvent
from os_agent_system.modules.qa.evidence import EvidenceBuildError
from os_agent_system.modules.qa.record_course_evidence import (
    NO_HIT_BOUNDARY,
    PROGRESS_BOUNDARY,
    build_empty_record_course_packet,
    build_record_course_evidence_packet,
)
from os_agent_system.modules.qa.record_course_prompting import (
    build_record_course_initial_prompt,
    build_record_course_repair_prompt,
)
from os_agent_system.modules.qa.record_course_retrieval import (
    is_progress_question,
    select_record_course_hits,
)
from os_agent_system.modules.qa.schemas import (
    EvidenceItem,
    EvidencePacket,
    QaAnswerRead,
    QaCitationRead,
    QaRedirectTargetRead,
    RecordQaCommand,
    ValidatedQaResult,
)
from os_agent_system.modules.qa.service import QaService, QaServiceError, normalize_question
from os_agent_system.modules.qa.validation import CandidateValidationError, validate_candidate

RECORD_COURSE_QA_PURPOSE = "learning_record_course_qa"
RECORD_COURSE_QA_PROMPT_VERSION = "record-course-qa-answer-v1"
RECORD_COURSE_QA_REPAIR_PROMPT_VERSION = "record-course-qa-answer-v1-repair"


@dataclass(frozen=True)
class _ProcessingLease:
    interaction_id: str
    attempt_count: int
    user_id: str
    access_token_id: str
    course_id: str
    client_request_id: str
    normalized_question: str
    packet: EvidencePacket
    skip_gateway: bool
    boundary_message: str | None
    course_path_binding_id: str | None


class RecordCourseQaService:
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

    def answer(self, command: RecordQaCommand) -> QaAnswerRead:
        normalized_question = normalize_question(command.question)
        if not 1 <= len(normalized_question) <= 1000:
            raise QaServiceError("qa_question_invalid")
        if not 1 <= len(command.client_request_id) <= 120:
            raise QaServiceError("client_request_id_invalid")
        secret = self._settings.resolved_auth_token_pepper
        if not secret:
            raise QaServiceError("qa_service_unavailable")

        registration = self._register_or_replay(
            command=command,
            normalized_question=normalized_question,
            secret=secret,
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
                    prompt_version=RECORD_COURSE_QA_PROMPT_VERSION,
                    input_text=build_record_course_initial_prompt(
                        registration.normalized_question,
                        registration.packet,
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
                        prompt_version=RECORD_COURSE_QA_REPAIR_PROMPT_VERSION,
                        input_text=build_record_course_repair_prompt(
                            registration.normalized_question,
                            registration.packet,
                            first_response.text,
                            (error.code,),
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

        return self._finish_success(
            registration,
            validated,
            final_response,
            provider_request_ids,
        )

    def _register_or_replay(
        self,
        *,
        command: RecordQaCommand,
        normalized_question: str,
        secret: str,
    ) -> QaAnswerRead | _ProcessingLease:
        try:
            return self._register_or_replay_once(
                command=command,
                normalized_question=normalized_question,
                secret=secret,
                allow_create=True,
            )
        except IntegrityError:
            return self._register_or_replay_once(
                command=command,
                normalized_question=normalized_question,
                secret=secret,
                allow_create=False,
            )

    def _register_or_replay_once(
        self,
        *,
        command: RecordQaCommand,
        normalized_question: str,
        secret: str,
        allow_create: bool,
    ) -> QaAnswerRead | _ProcessingLease:
        now = utc_now()
        with self._session_factory.begin() as session:
            packet, skip_gateway, boundary_message = self._authorize_and_build_packet(
                session,
                command,
                normalized_question,
            )
            authority_service = QaService(
                session_factory=self._session_factory,
                gateway=self._gateway,
                settings=self._settings,
            )
            binding_id = authority_service._require_generation_authority(
                session,
                user_id=command.user_id,
                course_id=command.course_id,
                content_version_id=packet.content_version_id,
                path_type="beginner",
            )
            input_hash = self._digest(
                secret,
                "record-course-qa-question-v1\0" + normalized_question,
            )
            request_fingerprint = self._digest(
                secret,
                json.dumps(
                    {
                        "schema_version": "record-course-qa-request-v1",
                        "course_id": command.course_id,
                        "content_version_id": packet.content_version_id,
                        "question": normalized_question,
                    },
                    ensure_ascii=False,
                    sort_keys=True,
                    separators=(",", ":"),
                ),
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
                if interaction.request_fingerprint != request_fingerprint:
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
                interaction.processing_status = "processing"
                interaction.processing_started_at = now
                interaction.attempt_count += 1
                interaction.prompt_version = RECORD_COURSE_QA_PROMPT_VERSION
                interaction.error_code = None
                interaction.result_type = None
                interaction.structured_output = None
                interaction.output_text = None
                attempt_count = interaction.attempt_count
            else:
                if not allow_create:
                    raise QaServiceError("qa_request_state_unavailable")
                interaction = AiInteraction(
                    user_id=command.user_id,
                    session_id=None,
                    content_version_id=packet.content_version_id,
                    course_id=command.course_id,
                    course_path_binding_id=binding_id,
                    path_type="beginner",
                    purpose=RECORD_COURSE_QA_PURPOSE,
                    provider="pending",
                    model_name="pending",
                    prompt_version=RECORD_COURSE_QA_PROMPT_VERSION,
                    input_hash=input_hash,
                    output_text=None,
                    structured_output=None,
                    client_request_id=command.client_request_id,
                    request_fingerprint=request_fingerprint,
                    knowledge_point_source_id=None,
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
                course_id=command.course_id,
                client_request_id=command.client_request_id,
                normalized_question=normalized_question,
                packet=packet,
                skip_gateway=skip_gateway,
                boundary_message=boundary_message,
                course_path_binding_id=binding_id,
            )

    def _authorize_and_build_packet(
        self,
        session: Session,
        command: RecordQaCommand,
        normalized_question: str,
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

        content_version = content_version_for_learning_path(
            session,
            command.user_id,
            course_id=command.course_id,
            path_type="beginner",
        )
        if content_version is None:
            if session.scalar(
                select(AiInteraction.id).where(
                    AiInteraction.user_id == command.user_id,
                    AiInteraction.client_request_id == command.client_request_id,
                    AiInteraction.course_path_binding_id.is_not(None),
                )
            ) is not None:
                raise QaServiceError("content_generation_changed")
            raise QaServiceError("content_version_not_published")

        if is_progress_question(normalized_question):
            return (
                build_empty_record_course_packet(
                    course_id=command.course_id,
                    content_version=content_version,
                ),
                True,
                PROGRESS_BOUNDARY,
            )

        hits = select_record_course_hits(
            session,
            content_version_id=content_version.id,
            stage_source_ids=tuple(self._settings.beginner_stage_source_ids),
            question=normalized_question,
        )
        if not hits:
            return (
                build_empty_record_course_packet(
                    course_id=command.course_id,
                    content_version=content_version,
                ),
                True,
                NO_HIT_BOUNDARY,
            )
        try:
            packet = build_record_course_evidence_packet(
                course_id=command.course_id,
                content_version=content_version,
                question=normalized_question,
                hits=hits,
            )
        except EvidenceBuildError:
            raise QaServiceError("qa_context_invalid") from None
        return packet, False, None

    def _is_stale(self, started_at: datetime | None, now: datetime) -> bool:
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
            authority_service = QaService(
                session_factory=self._session_factory,
                gateway=self._gateway,
                settings=self._settings,
            )
            try:
                authority_service._require_finish_authority(
                    session,
                    user_id=lease.user_id,
                    access_token_id=lease.access_token_id,
                    course_id=lease.course_id,
                    content_version_id=lease.packet.content_version_id,
                    path_type="beginner",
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
                    authority_service._require_finish_authority(
                        session,
                        user_id=lease.user_id,
                        access_token_id=lease.access_token_id,
                        course_id=lease.course_id,
                        content_version_id=lease.packet.content_version_id,
                        path_type="beginner",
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
            authority_service = QaService(
                session_factory=self._session_factory,
                gateway=self._gateway,
                settings=self._settings,
            )
            authority_error: QaServiceError | None = None
            try:
                authority_service._require_finish_authority(
                    session, user_id=lease.user_id, access_token_id=lease.access_token_id,
                    course_id=lease.course_id, content_version_id=lease.packet.content_version_id,
                    path_type="beginner", binding_id=lease.course_path_binding_id,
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
                    authority_service._require_finish_authority(
                        session, user_id=lease.user_id, access_token_id=lease.access_token_id,
                        course_id=lease.course_id,
                        content_version_id=lease.packet.content_version_id,
                        path_type="beginner", binding_id=interaction.course_path_binding_id,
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
                interaction.error_code = authority_error.code if authority_error else error.code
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
