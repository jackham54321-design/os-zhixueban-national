from __future__ import annotations

import hashlib
import json
import re
import stat
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any

from openpyxl import load_workbook
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from os_agent_system.modules.content.materialization import (
    content_materialization_sha256,
)
from os_agent_system.modules.content.models import (
    ContentAsset,
    ContentStagingRow,
    ContentVersion,
    KnowledgePoint,
    KnowledgeRelation,
    LayeredContent,
    LearningStage,
    LearningStageKnowledgePoint,
    Question,
    QuestionGovernance,
    QuestionKnowledgePoint,
    RemediationRoute,
    Rubric,
    StageBlueprint,
    TeachingContentBlock,
)
from os_agent_system.modules.content.validator import (
    REVIEW_DIFFICULTY_BAND_VALUES,
    Finding,
    ValidationReport,
    as_int,
    blueprint_review_ids,
    is_truthy,
    sha256_file,
    split_aliases,
    split_ids,
    validate_content_package,
)
from os_agent_system.modules.qa.source_corpus import (
    SourceCorpusManifest,
    SourceCorpusVerification,
    SourceCorpusVerificationError,
    source_corpus_manifest_for,
    verify_source_corpus,
)
from os_agent_system.modules.qa.source_retrieval import (
    SOURCE_MATERIAL_RAW_KEY,
    complete_approved_source_excerpt,
    source_material_to_payload,
)

NUMBER_PATTERN = re.compile(r"-?\d+(?:\.\d+)?")
PERCENT_PATTERN = re.compile(r"(-?\d+(?:\.\d+)?)\s*%")
SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")
APPROVED_SOURCE_REVIEW_STATUSES = frozenset(
    {
        "资料核验通过",
        "启发式关系已审查",
        "教材顺序核验通过",
        "概念对照已核验",
        "王道章节关系核验通过",
        "章节层级核验通过",
        "王道正文与PDF页码核验通过",
        "结构与来源已核验",
    }
)


def _review_difficulty_band(value: object) -> str | None:
    raw_band = str(value or "").strip()
    if not raw_band:
        return None
    try:
        return REVIEW_DIFFICULTY_BAND_VALUES[raw_band]
    except KeyError as error:
        raise ValueError("unknown_final_review_difficulty_band") from error


class ContentImportBlocked(RuntimeError):
    def __init__(self, report: ValidationReport) -> None:
        super().__init__("content package failed import gates")
        self.report = report


@dataclass(frozen=True)
class ImportResult:
    content_version_id: str
    created: bool
    status: str
    validation_status: str
    counts: dict[str, int]


def _runtime_review_status(value: object) -> str:
    source_status = str(value or "").strip()
    if source_status in {"approved", "excluded", "pending"}:
        return source_status
    if "不发布" in source_status:
        return "excluded"
    if source_status in APPROVED_SOURCE_REVIEW_STATUSES:
        return "approved"
    return "pending"


def normalize_existing_runtime_review_statuses(
    db: Session,
    content_version_id: str,
) -> None:
    for point in db.scalars(
        select(KnowledgePoint).where(
            KnowledgePoint.content_version_id == content_version_id
        )
    ):
        point.review_status = _runtime_review_status(point.review_status)
    for relation in db.scalars(
        select(KnowledgeRelation).where(
            KnowledgeRelation.content_version_id == content_version_id
        )
    ):
        relation.review_status = _runtime_review_status(relation.review_status)
    for layered in db.scalars(
        select(LayeredContent).where(
            LayeredContent.content_version_id == content_version_id
        )
    ):
        layered.review_status = _runtime_review_status(layered.review_status)
    for block in db.scalars(
        select(TeachingContentBlock).where(
            TeachingContentBlock.content_version_id == content_version_id
        )
    ):
        block.review_status = _runtime_review_status(block.review_status)


def _json_value(value: Any) -> Any:
    if value is None or isinstance(value, str | int | float | bool):
        return value
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, list | tuple):
        return [_json_value(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _json_value(item) for key, item in value.items()}
    return str(value)


def _clean_record(record: dict[str, Any]) -> dict[str, Any]:
    return {
        key: _json_value(value)
        for key, value in record.items()
        if key != "_row"
    }


def _read_rows(workbook_path: Path) -> dict[str, list[dict[str, Any]]]:
    workbook = load_workbook(workbook_path, read_only=True, data_only=True)
    sheets: dict[str, list[dict[str, Any]]] = {}
    for worksheet in workbook.worksheets:
        rows = worksheet.iter_rows(values_only=True)
        first = next(rows, None)
        if first is None:
            sheets[worksheet.title] = []
            continue
        headers = [str(value).strip() if value is not None else "" for value in first]
        records: list[dict[str, Any]] = []
        for row_number, values in enumerate(rows, start=2):
            if not any(value is not None and str(value).strip() for value in values):
                continue
            record = {
                header: value
                for header, value in zip(headers, values, strict=False)
                if header
            }
            record["_row"] = row_number
            records.append(record)
        sheets[worksheet.title] = records
    return sheets


def _source_key(sheet_name: str, record: dict[str, Any]) -> str | None:
    primary_keys = {
        "资料台账": "资料ID",
        "知识点": "知识点ID",
        "知识关系": "关系ID",
        "分层内容": "内容ID",
        "题库": "题目ID",
        "术语别名": "术语ID",
        "审核记录": "审核ID",
        "图表资产": "资产ID",
        "评分量规": "量规ID",
        "题目治理": "题目ID",
        "学习阶段": "阶段ID",
        "阶段测试蓝图": "蓝图ID",
        "掌握度规则": "规则ID",
        "补弱路线": "路线ID",
        "知识点图表资产": "资产ID",
        "教学内容块": "内容块ID",
    }
    primary_key = primary_keys.get(sheet_name)
    if primary_key:
        value = record.get(primary_key)
        if value is not None and str(value).strip():
            return str(value).strip()
    return f"{sheet_name}:{record['_row']}"


def _jsonish(value: Any) -> dict[str, Any] | list[Any] | str | None:
    if value is None or value == "":
        return None
    if isinstance(value, dict):
        return {str(key): _json_value(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_json_value(item) for item in value]
    rendered = str(value).strip()
    if rendered.startswith(("{", "[")):
        try:
            parsed = json.loads(rendered)
        except json.JSONDecodeError:
            return rendered
        if isinstance(parsed, dict | list):
            return parsed
    return rendered


def _float(value: Any, default: float = 0.0) -> float:
    if isinstance(value, int | float):
        return float(value)
    match = NUMBER_PATTERN.search(str(value or ""))
    return float(match.group()) if match else default


def _ratio(value: Any, default: float = 0.0) -> float:
    rendered = str(value or "")
    percent = PERCENT_PATTERN.search(rendered)
    if percent:
        return float(percent.group(1)) / 100
    number = _float(value, default)
    return number / 100 if number > 1 else number


def _asset_relative_path(value: Any, assets_root: Path) -> str | None:
    rendered = str(value or "").strip()
    if not rendered:
        return None
    normalized = rendered.replace("\\", "/").lstrip("/")
    path = Path(normalized)
    if path.parts and path.parts[0] == assets_root.name:
        path = Path(*path.parts[1:])
    return path.as_posix()


@dataclass(frozen=True)
class _ApprovedRagSource:
    text: str
    sha256: str
    reference_name: str


def _approved_rag_sources(
    records: list[dict[str, Any]],
    manifest: SourceCorpusManifest | None,
) -> tuple[dict[str, _ApprovedRagSource], SourceCorpusVerification | None]:
    if manifest is None:
        return {}, None
    expected_names = set(dict(manifest.sources))
    approved_records = [
        record
        for record in records
        if (
            str(record.get("资料类别") or "").strip() == "RAG章节文本"
            and str(record.get("使用状态") or "").strip() == "已用于知识点抽取"
            and str(record.get("审核状态") or "").strip() == "资料核验通过"
        )
    ]
    records_by_name: dict[str, dict[str, Any]] = {}
    duplicate_names: set[str] = set()
    for record in approved_records:
        name = Path(str(record.get("绝对路径") or "").strip()).name
        if name in records_by_name:
            duplicate_names.add(name)
        records_by_name[name] = record
    observed_names = set(records_by_name)
    if observed_names != expected_names or duplicate_names:
        raise SourceCorpusVerificationError(
            "qa_source_corpus_membership_mismatch",
            {
                "missing_sources": sorted(expected_names - observed_names),
                "unexpected_sources": sorted(observed_names - expected_names),
                "duplicate_sources": sorted(duplicate_names),
            },
        )
    sources: dict[str, _ApprovedRagSource] = {}
    observed_hashes: dict[str, str] = {}
    for name, record in records_by_name.items():
        raw_path = str(record.get("绝对路径") or "").strip()
        path = Path(raw_path)
        try:
            metadata = path.lstat()
        except OSError as error:
            raise SourceCorpusVerificationError(
                "qa_source_corpus_source_invalid",
                {"source": name, "reason": type(error).__name__},
            ) from error
        if (
            not path.is_absolute()
            or stat.S_ISLNK(metadata.st_mode)
            or not stat.S_ISREG(metadata.st_mode)
            or not 1 <= metadata.st_size <= 8 * 1024 * 1024
            or path.suffix.casefold() != ".txt"
        ):
            raise SourceCorpusVerificationError(
                "qa_source_corpus_source_invalid",
                {"source": name, "reason": "unsafe_or_unsupported_file"},
            )
        try:
            source_bytes = path.read_bytes()
            source_text = source_bytes.decode("utf-8")
        except (OSError, UnicodeError) as error:
            raise SourceCorpusVerificationError(
                "qa_source_corpus_source_invalid",
                {"source": name, "reason": type(error).__name__},
            ) from error
        source_sha256 = hashlib.sha256(source_bytes).hexdigest()
        observed_hashes[name] = source_sha256
        sources[raw_path] = _ApprovedRagSource(
            text=source_text,
            sha256=source_sha256,
            reference_name=path.stem,
        )
    return sources, verify_source_corpus(manifest, observed_hashes)


def _source_material_payload(
    record: dict[str, Any],
    sources: dict[str, _ApprovedRagSource],
) -> dict[str, object] | None:
    source_path = str(record.get("来源文件") or "").strip()
    source = sources.get(source_path)
    if source is None:
        return None
    source_position = str(record.get("来源位置") or "").strip()
    material = complete_approved_source_excerpt(
        approved_excerpt=str(record.get("规范说明") or ""),
        source_text=source.text,
        source_position=source_position,
        source_reference=" · ".join(
            part for part in (source.reference_name, source_position) if part
        ),
        source_file_sha256=source.sha256,
    )
    return source_material_to_payload(material) if material is not None else None


def _verified_preserved_teacher_approval(
    evidence: object,
) -> dict[str, Any] | None:
    if not isinstance(evidence, dict):
        return None
    approval_file = evidence.get("approval_file")
    approval_sha256 = evidence.get("approval_file_sha256")
    if (
        not isinstance(approval_file, str)
        or not Path(approval_file).is_absolute()
        or not isinstance(approval_sha256, str)
        or not SHA256_PATTERN.fullmatch(approval_sha256)
    ):
        return None
    path = Path(approval_file)
    try:
        metadata = path.lstat()
    except OSError:
        return None
    if (
        stat.S_ISLNK(metadata.st_mode)
        or not stat.S_ISREG(metadata.st_mode)
        or not 1 <= metadata.st_size <= 1024 * 1024
    ):
        return None
    if sha256_file(path) != approval_sha256:
        return None
    return evidence


def stage_content_package(
    db: Session,
    workbook_path: Path,
    assets_root: Path,
    label: str,
) -> ImportResult:
    report = validate_content_package(workbook_path, assets_root)
    if report.gates["source_integrity"] != "passed":
        raise ContentImportBlocked(report)

    rows = _read_rows(workbook_path)
    source_manifest = source_corpus_manifest_for(report.workbook_sha256)
    try:
        approved_rag_sources, source_corpus_verification = _approved_rag_sources(
            rows.get("资料台账", []),
            source_manifest,
        )
    except SourceCorpusVerificationError as error:
        report.status = "blocked"
        report.gates["qa_source_corpus"] = "blocked"
        report.findings.append(
            Finding(
                severity="error",
                code=error.code,
                message=(
                    "The QA source corpus does not match the version-bound manifest."
                ),
                sheet="资料台账",
                details=error.details,
            )
        )
        raise ContentImportBlocked(report) from error
    if source_corpus_verification is None:
        qa_source_corpus_report: dict[str, object] = {
            "status": "not_bound",
            "schema_version": "qa-source-corpus-v1",
            "materialized_knowledge_point_count": 0,
        }
    else:
        report.gates["qa_source_corpus"] = "passed"
        report.metrics["qa_source_corpus_file_count"] = (
            source_corpus_verification.source_count
        )
        qa_source_corpus_report = {
            **source_corpus_verification.to_dict(),
            "materialized_knowledge_point_count": 0,
        }
    validation_report = {
        **report.to_dict(),
        "qa_source_corpus": qa_source_corpus_report,
    }
    if bool(report.metrics.get("wangdao_408_package")):
        validation_report["release_policy"] = {
            "redistribution_rights": "unverified"
        }
        validation_report["wangdao_408"] = {
            "package_type": str(
                report.metrics.get("wangdao_408_package_type") or "invalid"
            ),
            "source_purity": report.gates["wangdao_408_source_purity"],
            "structure": report.gates["wangdao_408_structure"],
            "question_reconciliation": report.gates[
                "wangdao_408_question_reconciliation"
            ],
            "source_count": int(
                report.metrics.get("wangdao_408_source_count") or 0
            ),
            "legacy_source_reachable_count": int(
                report.metrics.get("legacy_source_reachable_count") or 0
            ),
            "teaching_content_block_count": int(
                report.metrics.get("teaching_content_block_count") or 0
            ),
            "unresolved_question_reconciliation_count": int(
                report.metrics.get(
                    "unresolved_question_reconciliation_count"
                )
                or 0
            ),
        }
    if bool(report.metrics.get("original_408_pilot_package")):
        validation_report["content_origin"] = {
            "kind": "original",
            "course_path": "exam_408",
            "scope": "process_threads_pilot",
            "rights_status": "owned",
        }
    elif bool(report.metrics.get("original_408_full_package")):
        validation_report["content_origin"] = {
            "kind": "original",
            "course_path": "exam_408",
            "scope": "full_operating_system_course",
            "rights_status": "owned",
        }

    existing = db.scalar(
        select(ContentVersion).where(
            ContentVersion.workbook_sha256 == report.workbook_sha256,
            ContentVersion.assets_sha256 == report.assets_sha256,
        )
    )
    if existing is not None:
        if existing.status in {"staging", "approved"}:
            normalize_existing_runtime_review_statuses(db, existing.id)
        counts = dict(existing.validation_report.get("normalized_counts", {}))
        counts["stage_knowledge_links"] = int(
            db.scalar(
                select(func.count())
                .select_from(LearningStageKnowledgePoint)
                .where(
                    LearningStageKnowledgePoint.content_version_id == existing.id
                )
            )
            or 0
        )
        if existing.status in {"staging", "approved"}:
            teacher_approval = _verified_preserved_teacher_approval(
                existing.validation_report.get("teacher_approval")
            )
            materialized_count = sum(
                SOURCE_MATERIAL_RAW_KEY in dict(point.raw_data or {})
                for point in db.scalars(
                    select(KnowledgePoint).where(
                        KnowledgePoint.content_version_id == existing.id
                    )
                )
            )
            refreshed_report = {
                **validation_report,
                "qa_source_corpus": {
                    **qa_source_corpus_report,
                    "materialized_knowledge_point_count": materialized_count,
                },
            }
            if teacher_approval is not None:
                refreshed_report["teacher_approval"] = teacher_approval
            else:
                existing.teacher_approved = False
                if existing.status == "approved":
                    existing.status = "staging"
            existing.validation_status = report.status
            existing.validation_report = {
                **refreshed_report,
                "normalized_counts": counts,
            }
            db.flush()
            existing.materialization_sha256 = content_materialization_sha256(
                db,
                existing.id,
            )
        return ImportResult(
            content_version_id=existing.id,
            created=False,
            status=existing.status,
            validation_status=existing.validation_status,
            counts={str(key): int(value) for key, value in counts.items()},
        )

    version = ContentVersion(
        label=label,
        workbook_sha256=report.workbook_sha256,
        assets_sha256=report.assets_sha256,
        source_workbook=str(workbook_path.resolve()),
        source_assets=str(assets_root.resolve()),
        status="staging",
        validation_status=report.status,
        validation_report=validation_report,
        teacher_approved=False,
    )
    db.add(version)
    db.flush()

    staging_rows = [
        ContentStagingRow(
            content_version_id=version.id,
            sheet_name=sheet_name,
            row_number=int(record["_row"]),
            source_key=_source_key(sheet_name, record),
            payload=_clean_record(record),
        )
        for sheet_name, records in rows.items()
        for record in records
    ]
    db.add_all(staging_rows)

    knowledge_map: dict[str, KnowledgePoint] = {}
    source_material_count = 0
    for record in rows["知识点"]:
        source_id = str(record["知识点ID"])
        review_status = _runtime_review_status(record.get("审核状态"))
        raw_data = _clean_record(record)
        if review_status == "approved":
            source_material = _source_material_payload(record, approved_rag_sources)
            if source_material is not None:
                raw_data[SOURCE_MATERIAL_RAW_KEY] = source_material
                source_material_count += 1
        point = KnowledgePoint(
            content_version_id=version.id,
            source_id=source_id,
            chapter_order=as_int(record.get("章节序号")) or None,
            chapter=str(record.get("章节") or ""),
            learning_unit=str(record.get("学习单元") or "") or None,
            node_type=str(record.get("节点类型") or ""),
            name=str(record.get("知识点名称") or ""),
            aliases=split_aliases(record.get("规范别名")),
            difficulty=str(record.get("难度") or "") or None,
            mastery_requirement=str(record.get("掌握要求") or "") or None,
            teaching_scope=str(record.get("教学范围") or "") or None,
            learning_objective=str(record.get("学习目标") or "") or None,
            review_status=review_status,
            raw_data=raw_data,
        )
        knowledge_map[source_id] = point
        db.add(point)
    db.flush()

    for record in rows["知识关系"]:
        db.add(
            KnowledgeRelation(
                content_version_id=version.id,
                source_id=str(record["关系ID"]),
                from_knowledge_point_id=knowledge_map[str(record["起点ID"])].id,
                to_knowledge_point_id=knowledge_map[str(record["终点ID"])].id,
                relation_type=str(record.get("关系类型") or ""),
                description=str(record.get("关系说明") or "") or None,
                confidence=_float(record.get("置信度"), 0.0),
                review_status=_runtime_review_status(record.get("审核状态")),
            )
        )

    for record in rows["分层内容"]:
        db.add(
            LayeredContent(
                content_version_id=version.id,
                source_id=str(record["内容ID"]),
                knowledge_point_id=knowledge_map[str(record["知识点ID"])].id,
                beginner_explanation=str(record.get("零基础讲解") or "") or None,
                reinforcement_explanation=str(record.get("课程巩固讲解") or "") or None,
                exam_extension=str(record.get("408扩展提示") or "") or None,
                guiding_questions=str(record.get("引导提问") or "") or None,
                review_status=_runtime_review_status(record.get("审核状态")),
            )
        )

    teaching_block_count = 0
    for record in rows.get("教学内容块", []):
        point = knowledge_map[str(record["知识点ID"])]
        db.add(
            TeachingContentBlock(
                content_version_id=version.id,
                source_id=str(record["内容块ID"]),
                knowledge_point_id=point.id,
                block_order=as_int(record.get("块序")),
                block_type=str(record.get("块类型") or ""),
                title=str(record.get("标题") or "") or None,
                text=str(record.get("正文") or "") or None,
                payload=_jsonish(record.get("结构化载荷")),
                asset_source_id=str(record.get("资产ID") or "") or None,
                source_reference=str(
                    record.get("来源标识") or record.get("来源页") or ""
                ),
                review_status=_runtime_review_status(record.get("审核状态")),
            )
        )
        teaching_block_count += 1

    question_map: dict[str, Question] = {}
    question_knowledge_links: list[QuestionKnowledgePoint] = []
    for record in rows["题库"]:
        source_id = str(record["题目ID"])
        question = Question(
            content_version_id=version.id,
            source_id=source_id,
            source_type=str(record.get("来源类型") or ""),
            chapter=str(record.get("章节") or ""),
            learning_unit=str(record.get("学习单元") or "") or None,
            question_type=str(record.get("题型") or ""),
            difficulty=str(record.get("难度") or "") or None,
            audience=str(record.get("适用人群") or "") or None,
            prompt=str(record.get("题干") or ""),
            options=_jsonish(record.get("选项")),
            standard_answer=str(record.get("标准答案") or "") or None,
            explanation=str(record.get("解析") or "") or None,
            answer_status=str(record.get("答案状态") or "") or None,
            explanation_status=str(record.get("解析状态") or "") or None,
            review_status=str(record.get("审核状态") or ""),
            raw_data=_clean_record(record),
        )
        question_map[source_id] = question
        db.add(question)
    db.flush()

    for record in rows["题库"]:
        question = question_map[str(record["题目ID"])]
        for index, knowledge_source_id in enumerate(split_ids(record.get("关联知识点ID"))):
            question_knowledge_links.append(
                QuestionKnowledgePoint(
                    question_id=question.id,
                    knowledge_point_id=knowledge_map[knowledge_source_id].id,
                    is_primary=index == 0,
                    weight=1.0,
                )
            )
    db.add_all(question_knowledge_links)

    for record in rows["评分量规"]:
        db.add(
            Rubric(
                content_version_id=version.id,
                source_id=str(record["量规ID"]),
                question_id=question_map[str(record["题目ID"])].id,
                total_points=_float(record.get("总分"), 0.0),
                scoring_points=_jsonish(record.get("得分点与分值")) or "",
                key_terms=_jsonish(record.get("关键术语")),
                unacceptable_errors=_jsonish(record.get("重大错误")),
                auto_scoring_advice=str(record.get("自动评分建议") or "") or None,
                review_status=str(record.get("审核状态") or ""),
            )
        )

    for record in rows["题目治理"]:
        db.add(
            QuestionGovernance(
                content_version_id=version.id,
                question_id=question_map[str(record["题目ID"])].id,
                standardized_type=str(record.get("标准题型") or ""),
                auto_score_eligibility=(
                    "rubric_assisted"
                    if str(record.get("自动评分资格") or "").strip()
                    == "量规辅助"
                    else (
                        "eligible"
                        if is_truthy(record.get("自动评分资格"))
                        else "ineligible"
                    )
                ),
                scoring_limit=str(record.get("评分限制") or "") or None,
                source_governance_status=str(record.get("题源治理状态") or ""),
                default_pool_eligible=is_truthy(record.get("默认组卷资格")),
                review_difficulty_band=_review_difficulty_band(
                    record.get("期末复习难度档")
                ),
                risk_note=str(record.get("题源风险说明") or "") or None,
            )
        )

    stage_map: dict[str, LearningStage] = {}
    for record in rows["学习阶段"]:
        source_id = str(record["阶段ID"])
        stage = LearningStage(
            content_version_id=version.id,
            source_id=source_id,
            stage_order=as_int(record.get("阶段序号")),
            chapter_order=as_int(record.get("章节序号")) or None,
            chapter=str(record.get("章节") or ""),
            section_title=str(record.get("小节") or "") or None,
            difficulty_level=str(record.get("难度层级") or ""),
            objective=str(record.get("阶段目标") or ""),
            entrance_condition=str(record.get("进入条件") or "") or None,
            pass_condition=str(record.get("通过条件") or ""),
            failure_action=str(record.get("未通过处理") or ""),
            fallback_target=str(record.get("降阶目标") or "") or None,
            parameter_status=str(record.get("参数状态") or ""),
        )
        stage_map[source_id] = stage
        db.add(stage)
    db.flush()

    stage_knowledge_links: list[LearningStageKnowledgePoint] = []
    for record in rows["学习阶段"]:
        stage = stage_map[str(record["阶段ID"])]
        for position, knowledge_source_id in enumerate(
            split_ids(record.get("知识点ID清单")),
            start=1,
        ):
            stage_knowledge_links.append(
                LearningStageKnowledgePoint(
                    content_version_id=version.id,
                    stage_id=stage.id,
                    knowledge_point_id=knowledge_map[knowledge_source_id].id,
                    position=position,
                )
            )
    db.add_all(stage_knowledge_links)

    for record in rows["阶段测试蓝图"]:
        db.add(
            StageBlueprint(
                content_version_id=version.id,
                source_id=str(record["蓝图ID"]),
                stage_id=stage_map[str(record["阶段ID"])].id,
                question_count=as_int(record.get("阶段题量")),
                question_type_mix=str(record.get("题型建议") or "") or None,
                difficulty_mix=str(record.get("难度分布") or "") or None,
                pass_line=_ratio(record.get("通过线")),
                core_floor=_ratio(record.get("核心知识点底线")) or None,
                retest_opportunities=as_int(record.get("重测机会")),
                retest_policy=str(record.get("重测组卷") or "") or None,
                review_knowledge_point_source_ids=blueprint_review_ids(
                    record.get("知识点覆盖")
                ),
                exclusion_rule=str(record.get("排除规则") or "") or None,
                available_question_count=as_int(record.get("可用题目数量")),
                parameter_status=str(record.get("参数状态") or ""),
            )
        )

    for record in rows["补弱路线"]:
        db.add(
            RemediationRoute(
                content_version_id=version.id,
                source_id=str(record["路线ID"]),
                knowledge_point_id=knowledge_map[str(record["知识点ID"])].id,
                stage_id=stage_map[str(record["阶段ID"])].id,
                trigger_condition=str(record.get("触发条件") or ""),
                weakness_description=str(record.get("薄弱点说明") or ""),
                steps=str(record.get("补弱步骤") or ""),
                practice_question_source_ids=split_ids(record.get("建议练习题ID")),
                completion_standard=str(record.get("完成标准") or ""),
                retest_strategy=str(record.get("重测策略") or ""),
                fallback_knowledge_point_source_id=(
                    str(record.get("降阶目标知识点") or "") or None
                ),
                rule_status=str(record.get("规则状态") or ""),
            )
        )

    for sheet_name, scope, owner_column in (
        ("图表资产", "question", "题目ID"),
        ("知识点图表资产", "knowledge_point", "知识点ID"),
    ):
        for record in rows[sheet_name]:
            db.add(
                ContentAsset(
                    content_version_id=version.id,
                    source_id=str(record["资产ID"]),
                    asset_scope=scope,
                    knowledge_point_source_id=(
                        str(record[owner_column]) if scope == "knowledge_point" else None
                    ),
                    question_source_id=(
                        str(record[owner_column]) if scope == "question" else None
                    ),
                    asset_type=str(
                        record.get("资产类型") or record.get("图示类型") or ""
                    ),
                    primary_relative_path=_asset_relative_path(
                        record.get("主资产相对路径"), assets_root
                    ),
                    supplemental_relative_path=(
                        _asset_relative_path(
                            record.get("补充资产相对路径")
                            or record.get("缩略图相对路径"),
                            assets_root,
                        )
                        or None
                    ),
                    hash_manifest=str(record.get("文件SHA256") or "") or None,
                    review_status=str(record.get("审核状态") or ""),
                )
            )

    counts = {
        "staging_rows": len(staging_rows),
        "knowledge_points": len(knowledge_map),
        "knowledge_relations": len(rows["知识关系"]),
        "layered_contents": len(rows["分层内容"]),
        "teaching_content_blocks": teaching_block_count,
        "questions": len(question_map),
        "question_knowledge_links": len(question_knowledge_links),
        "rubrics": len(rows["评分量规"]),
        "question_governance": len(rows["题目治理"]),
        "learning_stages": len(stage_map),
        "stage_knowledge_links": len(stage_knowledge_links),
        "stage_blueprints": len(rows["阶段测试蓝图"]),
        "remediation_routes": len(rows["补弱路线"]),
        "content_assets": len(rows["图表资产"]) + len(rows["知识点图表资产"]),
    }
    version.validation_report = {
        **version.validation_report,
        "qa_source_corpus": {
            **qa_source_corpus_report,
            "materialized_knowledge_point_count": source_material_count,
        },
        "normalized_counts": counts,
    }
    db.flush()
    version.materialization_sha256 = content_materialization_sha256(
        db,
        version.id,
    )
    db.flush()
    return ImportResult(
        content_version_id=version.id,
        created=True,
        status=version.status,
        validation_status=version.validation_status,
        counts=counts,
    )
