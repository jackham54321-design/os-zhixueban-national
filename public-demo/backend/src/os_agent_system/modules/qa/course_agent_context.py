"""Bounded read tools. Authority is resolved by the service before entering here."""

# Chinese punctuation is intentional in student-facing source labels.
# ruff: noqa: RUF001
from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode

from sqlalchemy import select
from sqlalchemy.orm import Session

from os_agent_system.modules.content.models import (
    ContentVersion,
    KnowledgePoint,
    LayeredContent,
    LearningStage,
    LearningStageKnowledgePoint,
    StageBlueprint,
    TeachingContentBlock,
)
from os_agent_system.modules.learning.exam_training import _load_verified
from os_agent_system.modules.learning.navigation import load_knowledge_point_navigation
from os_agent_system.modules.learning.schemas import (
    KnowledgePointLearningOrderRead,
    KnowledgePointNavigationRead,
    TeachingContentBlockRead,
)
from os_agent_system.modules.learning.school_final_bank import SchoolFinalBank
from os_agent_system.modules.qa.course_agent_contract import (
    AgentAsk,
    AgentEvidence,
    AgentPage,
    AgentResource,
)
from os_agent_system.modules.qa.course_agent_retrieval import RetrievalDocument
from os_agent_system.modules.qa.evidence import _ensure_safe, build_evidence_packet
from os_agent_system.modules.qa.source_retrieval import search_terms
from os_agent_system.modules.qa.teaching_context import (
    collect_teaching_context,
    searchable_teaching_text,
)

STATIC_CONTENT_SHA256 = "7c4d2e100d15460777314e7d67cd8fd788080fe3c3115cbd5354bb6e5685ca67"
LEGACY_STATIC_CONTENT_SHA256 = "a1dedf16fb624e82ee789207f880c9106f5baf27685f8c208088923a9b6657b2"
_LEGACY_COMPATIBLE_CURRENT_SHA256 = (
    "7c4d2e100d15460777314e7d67cd8fd788080fe3c3115cbd5354bb6e5685ca67"
)
_STATIC_REVISION: ContextVar[str | None] = ContextVar("course_agent_static_revision", default=None)
MAX_EVIDENCE_CHARACTERS = 24000


@dataclass
class AgentContext:
    evidence: list[AgentEvidence] = field(default_factory=list)
    resources: list[AgentResource] = field(default_factory=list)
    topics: list[str] = field(default_factory=list)
    omitted: int = 0
    # In-memory annotation only: canonical evidence and old snapshot IDs stay unchanged.
    heading_evidence_ids: set[str] = field(default_factory=set)

    def for_new_answer(self) -> AgentContext:
        """Keep titles as navigation context, but not as standalone source excerpts."""
        return AgentContext(
            evidence=[item for item in self.evidence if item.id not in self.heading_evidence_ids],
            resources=list(self.resources),
            topics=list(self.topics),
            omitted=self.omitted,
        )

    def add(self, label: str, text: str, source: str, url: str, version: str) -> None:
        text = text.strip()
        if not text:
            return
        for item in (label, text, source):
            _ensure_safe(item)
        if sum(len(x.text) for x in self.evidence) + len(text) > MAX_EVIDENCE_CHARACTERS:
            self.omitted += 1
            return
        self.evidence.append(
            AgentEvidence(
                id=f"E{len(self.evidence) + 1:03}",
                label=label[:160],
                text=text,
                source=source,
                url=url,
                version=version,
            )
        )

    def resource(self, title: str, url: str, kind: str = "lesson") -> None:
        if any(item.url == url for item in self.resources) or len(self.resources) >= 12:
            return
        self.resources.append(
            AgentResource.model_validate(
                {
                    "id": f"L{len(self.resources) + 1:02}",
                    "title": title,
                    "url": url,
                    "kind": kind,
                }
            )
        )


def static_content_revision() -> str:
    return _STATIC_REVISION.get() or STATIC_CONTENT_SHA256


@contextmanager
def school_static_revision(revision: str) -> Iterator[None]:
    if revision not in (STATIC_CONTENT_SHA256, LEGACY_STATIC_CONTENT_SHA256):
        raise ValueError("course_agent_assets_invalid")
    token = _STATIC_REVISION.set(revision)
    try:
        yield
    finally:
        _STATIC_REVISION.reset(token)


def legacy_school_revision_available() -> bool:
    # This one historical corpus is allowed only for the reviewed one-sentence revision.
    return STATIC_CONTENT_SHA256 == _LEGACY_COMPATIBLE_CURRENT_SHA256


@lru_cache(maxsize=2)
def _static_lessons(revision: str) -> tuple[dict[str, Any], ...]:
    if revision == STATIC_CONTENT_SHA256:
        filename = "course_agent_lessons.v1.json"
    elif revision == LEGACY_STATIC_CONTENT_SHA256:
        filename = "course_agent_lessons.pre-offset.v1.json"
    else:
        raise ValueError("course_agent_assets_invalid")
    try:
        data = (Path(__file__).parent / "data" / filename).read_bytes()
    except OSError as error:
        raise ValueError("course_agent_assets_unavailable") from error
    if hashlib.sha256(data).hexdigest() != revision:
        raise ValueError("course_agent_assets_changed")
    parsed = json.loads(data)
    if parsed["schema_version"] != "course-agent-static-lessons-v1":
        raise ValueError("course_agent_assets_invalid")
    return tuple(parsed["lessons"])


def static_lessons() -> tuple[dict[str, Any], ...]:
    return _static_lessons(static_content_revision())


def _point_url(page: AgentPage, point_id: str, stage_id: str) -> str:
    return f"/learn/points/{quote(point_id, safe='')}?" + urlencode(
        {
            "courseId": page.course_id,
            "stageId": stage_id,
            "pathType": page.path_type,
        }
    )


def add_navigation_context(
    result: AgentContext,
    point: KnowledgePointNavigationRead,
    page: AgentPage,
    *,
    full: bool,
    url: str | None = None,
) -> None:
    target = url or _point_url(page, point.source_id, point.stage_source_id)
    result.topics.append(point.name)
    result.resource(point.name, target)
    if point.teaching_blocks:
        selected = collect_teaching_context(point, include_worked_examples=full)
        result.omitted += selected.omitted_block_count
        for item in selected.excerpts:
            link = target + "#teaching-block-" + quote(item.block_source_id, safe="")
            before = len(result.evidence)
            result.add(
                item.title, item.text, item.source_reference, link, point.content_version_label
            )
            if item.block_type == "heading" and len(result.evidence) > before:
                result.heading_evidence_ids.add(result.evidence[-1].id)
        for resource in selected.resources:
            result.resource(
                resource.title,
                target + "#teaching-block-" + quote(resource.block_source_id, safe=""),
                resource.kind,
            )
        # Teaching blocks are the reading body; do not inject older parallel prose.
        result.add(
            point.name,
            point.learning_objective or point.name,
            point.source_reference,
            target,
            point.content_version_label,
        )
    else:
        for evidence in build_evidence_packet(point).items:
            result.add(
                evidence.label,
                evidence.text,
                evidence.source_reference,
                target,
                evidence.content_version_label,
            )


def approved_course_points(
    session: Session, *, version: ContentVersion, stage_ids: tuple[str, ...],
) -> dict[str, tuple[KnowledgePoint, str]]:
    """Single scope boundary for both document retrieval and learning decisions."""
    rows = session.execute(
        select(KnowledgePoint, LearningStage.source_id)
        .join(
            LearningStageKnowledgePoint,
            LearningStageKnowledgePoint.knowledge_point_id == KnowledgePoint.id,
        )
        .join(LearningStage, LearningStage.id == LearningStageKnowledgePoint.stage_id)
        .join(StageBlueprint, StageBlueprint.stage_id == LearningStage.id)
        .where(
            KnowledgePoint.content_version_id == version.id,
            KnowledgePoint.review_status == "approved",
            LearningStageKnowledgePoint.content_version_id == version.id,
            LearningStage.content_version_id == version.id,
            LearningStage.source_id.in_(stage_ids),
            LearningStage.parameter_status == "approved",
            StageBlueprint.content_version_id == version.id,
            StageBlueprint.parameter_status == "approved",
        )
        .order_by(LearningStage.stage_order, KnowledgePoint.source_id)
    ).all()
    return {point.id: (point, stage) for point, stage in rows}


def course_search_candidates(
    session: Session,
    *,
    version: ContentVersion,
    stage_ids: tuple[str, ...],
    include_structured: bool = False,
) -> list[tuple[KnowledgePoint, str, RetrievalDocument]]:
    by_point = approved_course_points(session, version=version, stage_ids=stage_ids)
    searchable = {
        key: " ".join([value[0].name, *(value[0].aliases or []), value[0].learning_objective or ""])
        for key, value in by_point.items()
    }
    if by_point:
        block_query = select(TeachingContentBlock).where(
                TeachingContentBlock.content_version_id == version.id,
                TeachingContentBlock.knowledge_point_id.in_(by_point),
                TeachingContentBlock.review_status == "approved",
            )
        if include_structured:
            block_query = block_query.order_by(
                TeachingContentBlock.knowledge_point_id,
                TeachingContentBlock.block_order,
                TeachingContentBlock.source_id,
            )
        else:
            block_query = block_query.where(
                TeachingContentBlock.block_type.in_(
                    ("definition", "paragraph", "summary", "warning")
                )
            )
        for block in session.scalars(block_query):
            if include_structured:
                visible = searchable_teaching_text(block.block_type, block.text, block.payload)
                if visible:
                    searchable[block.knowledge_point_id] += (
                        " " + (block.title or "") + " " + visible
                    )
            else:
                searchable[block.knowledge_point_id] += " " + (block.text or "")
        layered_query = select(LayeredContent).where(
                LayeredContent.content_version_id == version.id,
                LayeredContent.knowledge_point_id.in_(by_point),
                LayeredContent.review_status == "approved",
            )
        if include_structured:
            layered_query = layered_query.order_by(
                LayeredContent.knowledge_point_id, LayeredContent.source_id
            )
        for layered in session.scalars(layered_query):
            searchable[layered.knowledge_point_id] += " " + (layered.beginner_explanation or "")
    return [
        (point, stage, RetrievalDocument(point.source_id, searchable[key]))
        for key, (point, stage) in by_point.items()
    ]


def collect_course_context(
    session: Session,
    *,
    user_id: str,
    request: AgentAsk,
    version: ContentVersion,
    stage_ids: tuple[str, ...],
    binding_id: str,
    initial: AgentContext | None = None,
    selected_keys: tuple[str, ...] | None = None,
    search_candidates: list[tuple[KnowledgePoint, str, RetrievalDocument]] | None = None,
) -> AgentContext:
    page = request.page
    candidates = (
        search_candidates if search_candidates is not None
        else course_search_candidates(session, version=version, stage_ids=stage_ids)
    )
    terms = search_terms(request.message)
    selected: list[tuple[int, str, KnowledgePoint, str]] = []
    matched_current = page.point_source_id is None
    for point, stage, document in candidates:
        current = point.source_id == page.point_source_id
        if current and page.stage_source_id and page.stage_source_id != stage:
            continue
        matched_current |= current
        score = len(terms & search_terms(document.text))
        if current or score:
            selected.append((10000 if current else score, point.source_id, point, stage))
    if not matched_current:
        raise ValueError("point_not_in_current_scope")
    result = initial if initial is not None else AgentContext()
    if selected_keys is None:
        ordered = [(point, stage) for _, _, point, stage in sorted(
            selected, key=lambda row: (-row[0], row[1])
        )[:3]]
    else:
        by_key = {document.key: (point, stage) for point, stage, document in candidates}
        if (
            len(selected_keys) > 3
            or len(set(selected_keys)) != len(selected_keys)
            or any(key not in by_key for key in selected_keys)
            or (page.point_source_id is not None and (
                not selected_keys or selected_keys[0] != page.point_source_id
            ))
        ):
            raise ValueError("retrieval_selection_invalid")
        ordered = [by_key[key] for key in selected_keys]
    for point, stage in ordered:
        navigation = load_knowledge_point_navigation(
            session,
            user_id=user_id,
            course_id=page.course_id,
            content_version_id=version.id,
            course_path_binding_id=binding_id,
            stage_source_id=stage,
            point_source_id=point.source_id,
            stage_source_ids=stage_ids,
            path_type=page.path_type,
            include_exam_extension=False,
        )
        add_navigation_context(result, navigation, page, full=request.explanation == "full")
    return result


def _question_text(value: Any) -> str:
    if isinstance(value, str):
        return value
    if not isinstance(value, dict):
        return ""
    parts = [str(value.get("text") or value.get("question") or "")]
    parts.extend(item for item in value.get("parts", []) if isinstance(item, str))
    for table in value.get("tables", []):
        if isinstance(table, dict):
            parts.append(str(table.get("caption") or ""))
            parts.append(" | ".join(str(x) for x in table.get("headers", [])))
            parts.extend(" | ".join(str(x) for x in row) for row in table.get("rows", []))
    return "\n".join(parts)


def _add_school_question_context(
    result: AgentContext,
    request: AgentAsk,
    bank: SchoolFinalBank,
) -> None:
    if request.page.school_question_id:
        question = next(
            (q for q in bank.questions if q.id == request.page.school_question_id), None
        )
        if question is None:
            raise ValueError("school_question_not_found")
        sources = {s.id: s.filename for s in bank.sources}
        reference = "；".join(sources[s.source_id] + " · " + s.locator for s in question.sources)
        target = question.reviews[0]
        url = target.path + "?" + urlencode({"courseId": request.page.course_id}) + target.hash
        result.add(
            "本校原题 · " + question.id,
            _question_text(question.prompt.model_dump()),
            reference,
            url,
            bank.bank_id,
        )
        result.resource("回到这道题的讲解", url, "question")
        if request.explanation == "full":
            label = (
                "教师答案记录"
                if question.answer_basis == "teacher_answer_key"
                else "依据教师资料整理的参考解"
            )
            result.add(
                label, question.answer + "\n" + question.explanation, reference, url, bank.bank_id
            )


def collect_school_context(
    request: AgentAsk,
    *,
    bank: SchoolFinalBank,
    selected_keys: tuple[str, ...] | None = None,
) -> AgentContext:
    result = AgentContext()
    _add_school_question_context(result, request, bank)
    terms = search_terms(request.message)
    candidates = []
    current_found = request.page.school_topic is None
    for lesson in static_lessons():
        current = lesson["key"] == request.page.school_topic
        current_found |= current
        searchable = (
            lesson["title"]
            + " "
            + " ".join(str(block.get("text") or "") for block in lesson["blocks"])
        )
        score = len(terms & search_terms(searchable))
        if current or score:
            candidates.append((10000 if current else score, lesson["key"], lesson))
    if not current_found:
        raise ValueError("school_topic_not_found")
    if selected_keys is None:
        ordered_lessons = [lesson for _, _, lesson in sorted(
            candidates, key=lambda row: (-row[0], row[1])
        )[:2]]
    else:
        by_key = {lesson["key"]: lesson for lesson in static_lessons()}
        if (
            len(selected_keys) > 2
            or len(set(selected_keys)) != len(selected_keys)
            or any(key not in by_key for key in selected_keys)
            or (request.page.school_topic is not None and (
                not selected_keys or selected_keys[0] != request.page.school_topic
            ))
        ):
            raise ValueError("retrieval_selection_invalid")
        ordered_lessons = [by_key[key] for key in selected_keys]
    for lesson in ordered_lessons:
        url = lesson["url"] + "?" + urlencode({"courseId": request.page.course_id})
        source = "；".join(
            str(s.get("source", "")) + " · " + str(s.get("locator", "")) for s in lesson["sources"]
        )
        point = KnowledgePointNavigationRead(
            course_id=request.page.course_id,
            content_version_id=bank.bank_id,
            content_version_label="本校期末讲解 · " + static_content_revision()[:12],
            stage_source_id="school-final-material",
            source_id=lesson["key"],
            name=lesson["title"],
            aliases=[],
            chapter="本校期末",
            learning_unit=None,
            position=1,
            source_reference=source,
            learning_objective=lesson["title"],
            mastery_requirement=None,
            teaching_scope=None,
            beginner_explanation=None,
            reinforcement_explanation=None,
            exam_extension=None,
            learning_order=KnowledgePointLearningOrderRead(
                required_predecessors=[], recommended_predecessor=None
            ),
            confusable_points=[],
            previous_point=None,
            next_point=None,
            teaching_blocks=[TeachingContentBlockRead.model_validate(b) for b in lesson["blocks"]],
        )
        if lesson["key"] == request.page.school_topic:
            practice = (
                lesson.get("variant")
                if request.page.school_practice_mode == "variant"
                else lesson.get("practice")
            )
            selected = (
                practice if request.page.school_practice_mode != "scope" and practice else lesson
            )
            result.add(
                "当前题目",
                _question_text(selected.get("question")),
                source,
                url,
                point.content_version_label,
            )
            if request.explanation == "full" and selected is not lesson:
                answer = "\n".join(str(selected.get(k) or "") for k in ("answer", "explanation"))
                label = (
                    "系统整理的变式解析"
                    if request.page.school_practice_mode == "variant"
                    else "课程参考解析"
                )
                result.add(label, answer, source, url, point.content_version_label)
        add_navigation_context(
            result, point, request.page, full=request.explanation == "full", url=url
        )
    return result


def school_search_candidates() -> list[RetrievalDocument]:
    return [
        RetrievalDocument(
            lesson["key"],
            lesson["title"]
            + " "
            + " ".join(
                (str(block.get("title") or "") + " " + visible)
                for block in lesson["blocks"]
                if (visible := searchable_teaching_text(
                    block["block_type"], block.get("text"), block.get("payload")
                ))
            ),
        )
        for lesson in static_lessons()
    ]


def add_exam_question_context(
    result: AgentContext,
    session: Session,
    request: AgentAsk,
    version: ContentVersion,
) -> None:
    question_id = request.page.exam_question_id
    if not question_id:
        return
    verified_rows = _load_verified(session, version.id, [question_id])
    if len(verified_rows) != 1:
        raise ValueError("exam_question_not_in_current_scope")
    _question, verified, _ = verified_rows[0]
    url = "/learn/408/practice?" + urlencode(
        {
            "courseId": request.page.course_id,
            "question": question_id,
        }
    )
    source = "；".join(
        s.title + " · 物理页" + ",".join(str(p) for p in s.pages) for s in verified.material_sources
    ) or "；".join(s.publisher for s in verified.verification_sources)
    prompt = [verified.prompt]
    prompt.extend(key + ". " + value for key, value in verified.options.items())
    for block in verified.prompt_blocks:
        if block.text:
            prompt.append(block.text)
        if block.headers:
            prompt.append(" | ".join(block.headers))
        prompt.extend(" | ".join(row) for row in block.rows)
        if block.semantic_review_status == "passed" and block.semantic_description:
            prompt.append(block.semantic_description)
    prompt.extend(f"({part.number}) {part.prompt}" for part in verified.subquestions)
    result.add(
        f"{verified.year}年408第{verified.exam_question_number}题",
        "\n".join(prompt),
        source,
        url,
        version.label,
    )
    result.resource("查看原题与图表", url, "question")
    if request.explanation == "full":
        if verified.answer_verification_status != "verified":
            result.add(
                "原题核验说明",
                "此题参考答案存在争议，不能据此给出唯一标准结论。",
                source,
                url,
                version.label,
            )
        else:
            result.add(
                "已核验参考解",
                verified.standard_answer
                + "\n"
                + json.dumps(verified.original_explanation.model_dump(), ensure_ascii=False),
                source,
                url,
                version.label,
            )
            for part in verified.subquestions:
                result.add(
                    f"第{part.number}问参考解", part.reference_answer, source, url, version.label
                )
