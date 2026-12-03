from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlparse

from openpyxl import load_workbook
from openpyxl.cell.cell import Cell

from os_agent_system.modules.content.exam_materials import (
    LOCAL_EXAM_COMPARISON_RAW_KEY,
    SUPPLIED_EXAM_RAW_KEY,
    SUPPLIED_EXAM_SOURCE_TYPE,
    local_exam_comparison_errors,
    supplied_exam_errors,
)
from os_agent_system.modules.learning.domain import (
    ADAPTIVE_RETEST_MAX_QUESTION_COUNT,
    ADAPTIVE_RETEST_MIN_QUESTION_COUNT,
    adaptive_retest_policy_enabled,
)

Severity = Literal["error", "warning", "info"]
ContentPackageKind = Literal[
    "generic",
    "beginner_full_path",
    "wangdao_408",
    "original_408_pilot",
    "original_408_full",
]

EXPECTED_SHEETS: dict[str, tuple[str, ...]] = {
    "知识点": ("知识点ID", "节点类型", "知识点名称", "审核状态"),
    "知识关系": ("关系ID", "起点ID", "关系类型", "终点ID", "审核状态"),
    "分层内容": ("内容ID", "知识点ID", "审核状态"),
    "题库": ("题目ID", "题型", "题干", "标准答案", "关联知识点ID", "审核状态"),
    "图表资产": ("资产ID", "题目ID", "主资产相对路径", "文件SHA256", "审核状态"),
    "评分量规": ("量规ID", "题目ID", "总分", "审核状态"),
    "题目治理": ("题目ID", "自动评分资格", "默认组卷资格"),
    "学习阶段": ("阶段ID", "知识点ID清单", "通过条件", "参数状态"),
    "阶段测试蓝图": (
        "蓝图ID",
        "阶段ID",
        "阶段题量",
        "重测机会",
        "排除规则",
        "可用题目数量",
        "参数状态",
    ),
    "掌握度规则": ("规则ID", "触发与计算", "阈值/动作", "参数状态"),
    "补弱路线": (
        "路线ID",
        "知识点ID",
        "阶段ID",
        "建议练习题ID",
        "规则状态",
    ),
    "系统数据契约": ("实体", "字段", "类型", "必填", "约束/隐私"),
    "知识点图表资产": (
        "资产ID",
        "知识点ID",
        "主资产相对路径",
        "文件SHA256",
        "审核状态",
    ),
}

REVIEW_DIFFICULTY_BAND_VALUES = {
    "基础档": "foundation",
    "核心档": "core",
    "挑战档": "challenge",
}
FINAL_REVIEW_V3_CANONICAL_SOURCE_ID = "SRC-BEGIN-FULL-ORIGINAL"
FINAL_REVIEW_V3_MARKER_COLUMN = "期末复习治理版本"
FINAL_REVIEW_V3_MARKER = "final-review-v3"

WANGDAO_DOCX_SHA256 = "4f3fb685783dfad59eb7840ecb7434aa6f28a00fe8d1464b7b6aa753fd41fc7d"
WANGDAO_PDF_SHA256 = "7cf523b27a3030e2a42d064cc4768ed114be4e08d6265de594848cab720d44f1"
WANGDAO_SOURCE_CONTRACT = {
    "WD408-SRC-DOCX": (
        "2026操作系统王道(OCR).docx",
        WANGDAO_DOCX_SHA256,
        None,
    ),
    "WD408-SRC-PDF": (
        "2026操作系统王道(OCR).pdf",
        WANGDAO_PDF_SHA256,
        371,
    ),
}
WANGDAO_EXPECTED_SHEETS: dict[str, tuple[str, ...]] = {
    "资料台账": (
        "资料ID",
        "资料类别",
        "文件名",
        "文件SHA256",
        "页数",
        "包类型",
        "使用状态",
        "审核状态",
    ),
    "教学内容块": (
        "内容块ID",
        "知识点ID",
        "块序",
        "块类型",
        "标题",
        "正文",
        "结构化载荷",
        "资产ID",
        "来源页",
        "审核状态",
    ),
    "408替换台账": (
        "旧对象类型",
        "旧对象ID",
        "旧来源",
        "处理结果",
        "新对象ID",
        "说明",
    ),
}
ORIGINAL_408_EXPECTED_SHEETS: dict[str, tuple[str, ...]] = {
    "资料台账": (
        "资料ID",
        "资料类别",
        "文件名",
        "文件SHA256",
        "页数",
        "包类型",
        "使用状态",
        "审核状态",
        "权利状态",
        "课程路径",
        "试点范围",
    ),
    "教学内容块": (
        "内容块ID",
        "知识点ID",
        "块序",
        "块类型",
        "标题",
        "正文",
        "结构化载荷",
        "资产ID",
        "来源标识",
        "审核状态",
    ),
}
BEGINNER_FULL_PATH_EXPECTED_SHEETS: dict[str, tuple[str, ...]] = {
    "资料台账": (
        "资料ID",
        "资料类别",
        "文件名",
        "使用状态",
        "审核状态",
    ),
    "教学内容块": (
        "内容块ID",
        "知识点ID",
        "块序",
        "块类型",
        "标题",
        "正文",
        "结构化载荷",
        "资产ID",
        "来源标识",
        "审核状态",
    ),
}
WANGDAO_BLOCK_TYPES = frozenset(
    {
        "heading",
        "paragraph",
        "definition",
        "bullet_list",
        "numbered_list",
        "formula",
        "example",
        "exam_tip",
        "warning",
        "image",
        "table",
        "summary",
    }
)
WANGDAO_RECONCILIATION_RESULTS = frozenset(
    {"imported_auto", "imported_rubric", "pending", "excluded"}
)
WANGDAO_LEGACY_SOURCE_PATTERNS = (
    re.compile(r"(?:^|[/\\])rag_docs[/\\]OS[1-8](?:[/\\]|$)", re.IGNORECASE),
    re.compile(r"OS[1-8]第", re.IGNORECASE),
    re.compile(r"来源\s*(?:\uFF1A|:)\s*OS[1-8]", re.IGNORECASE),
    re.compile(r"内容版本\s*v1\.9", re.IGNORECASE),
)
ORIGINAL_408_WANGDAO_PATTERN = re.compile(r"王道|wangdao|WD408", re.IGNORECASE)
ORIGINAL_408_PUBLIC_EXAM_SOURCE_TYPES = frozenset({"公开统考真题"})
ORIGINAL_408_SOURCE_FIELDS = frozenset({"publisher", "url", "accessed_at", "content_sha256"})

ID_COLUMNS: dict[str, str] = {
    "知识点": "知识点ID",
    "知识关系": "关系ID",
    "分层内容": "内容ID",
    "题库": "题目ID",
    "图表资产": "资产ID",
    "评分量规": "量规ID",
    "题目治理": "题目ID",
    "学习阶段": "阶段ID",
    "阶段测试蓝图": "蓝图ID",
    "掌握度规则": "规则ID",
    "补弱路线": "路线ID",
    "知识点图表资产": "资产ID",
}

FORMULA_ERRORS = {"#NULL!", "#DIV/0!", "#VALUE!", "#REF!", "#NAME?", "#NUM!", "#N/A"}
ID_SPLITTER = re.compile(r"[,;\uFF0C\uFF1B\u3001|\s]+")
ALIAS_SPLITTER = re.compile(r"[,;\uFF0C\uFF1B\u3001|]+")
ASSET_PATH_SPLITTER = re.compile(r"[;\uFF1B|\n]+")
ASSET_PATH_COLUMNS = ("主资产相对路径", "补充资产相对路径", "缩略图相对路径", "元数据相对路径")
UNAPPROVED_TEACHER_PARAMETER_MARKERS = (
    "非教师审定",
    "非教师签字",
    "默认建议",
    "资料驱动生成",
    "待教师审定",
    "待教师确认",
)
TRUTHY_MARKERS = {
    "1",
    "true",
    "yes",
    "y",
    "是",
    "可",
    "符合",
    "纳入",
}
PERCENT_PATTERN = re.compile(r"(-?\d+(?:\.\d+)?)\s*%")
NUMBER_PATTERN = re.compile(r"-?\d+(?:\.\d+)?")
KNOWLEDGE_POINT_ID_PATTERN = re.compile(r"KP-\d{2}-\d{3}")
BLUEPRINT_REVIEW_MARKER = "必要复习"


@dataclass(frozen=True)
class Finding:
    severity: Severity
    code: str
    message: str
    sheet: str | None = None
    row: int | None = None
    details: dict[str, Any] = field(default_factory=dict)


@dataclass
class ValidationReport:
    status: Literal["ready", "conditionally_ready", "blocked"]
    workbook: str
    assets: str
    workbook_sha256: str
    assets_sha256: str
    metrics: dict[str, Any]
    gates: dict[str, str]
    findings: list[Finding]

    def to_dict(self) -> dict[str, Any]:
        result = asdict(self)
        result["findings"] = [asdict(item) for item in self.findings]
        return result

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=2, default=str)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sha256_asset_tree(root: Path) -> tuple[str, int]:
    digest = hashlib.sha256()
    files = sorted(
        (path for path in root.rglob("*") if path.is_file() and path.name != ".DS_Store"),
        key=lambda path: path.relative_to(root).as_posix(),
    )
    for path in files:
        relative = path.relative_to(root).as_posix()
        digest.update(relative.encode())
        digest.update(b"\0")
        digest.update(sha256_file(path).encode())
        digest.update(b"\n")
    return digest.hexdigest(), len(files)


def split_ids(value: Any) -> list[str]:
    if value is None:
        return []
    return [part for part in ID_SPLITTER.split(str(value).strip()) if part]


def blueprint_review_ids(value: Any) -> list[str]:
    rendered = str(value or "")
    if BLUEPRINT_REVIEW_MARKER not in rendered:
        return []
    review_text = rendered.split(BLUEPRINT_REVIEW_MARKER, maxsplit=1)[1]
    return list(dict.fromkeys(KNOWLEDGE_POINT_ID_PATTERN.findall(review_text)))


def split_aliases(value: Any) -> list[str]:
    if value is None:
        return []
    return [part.strip() for part in ALIAS_SPLITTER.split(str(value)) if part.strip()]


def split_asset_paths(value: Any) -> list[str]:
    if value is None:
        return []
    return [part.strip() for part in ASSET_PATH_SPLITTER.split(str(value)) if part.strip()]


def as_int(value: Any) -> int:
    if value is None or value == "":
        return 0
    if isinstance(value, bool):
        return int(value)
    match = NUMBER_PATTERN.search(str(value).strip())
    return int(float(match.group())) if match else 0


def as_ratio(value: Any) -> float:
    rendered = str(value or "").strip()
    percentage = PERCENT_PATTERN.search(rendered)
    if percentage:
        return float(percentage.group(1)) / 100
    parsed = float(rendered)
    return parsed / 100 if parsed > 1 else parsed


def is_truthy(value: Any) -> bool:
    return str(value or "").strip().lower() in TRUTHY_MARKERS


def _sheet_records(worksheet: Any) -> tuple[list[str], list[dict[str, Any]]]:
    rows = worksheet.iter_rows(values_only=True)
    headers = [str(value).strip() if value is not None else "" for value in next(rows)]
    records: list[dict[str, Any]] = []
    for row_number, values in enumerate(rows, start=2):
        if not any(value is not None and str(value).strip() for value in values):
            continue
        record = {header: value for header, value in zip(headers, values, strict=False) if header}
        record["_row"] = row_number
        records.append(record)
    return headers, records


def _is_wangdao_408_workbook(workbook: Any) -> bool:
    if "408替换台账" in workbook.sheetnames:
        return True
    if "资料台账" not in workbook.sheetnames:
        return False
    _, source_rows = _sheet_records(workbook["资料台账"])
    source_ids = {str(record.get("资料ID") or "").strip() for record in source_rows}
    return bool(source_ids & set(WANGDAO_SOURCE_CONTRACT))


def _content_package_kind(workbook: Any) -> ContentPackageKind:
    if _is_wangdao_408_workbook(workbook):
        return "wangdao_408"
    if "资料台账" not in workbook.sheetnames:
        return "generic"
    _, source_rows = _sheet_records(workbook["资料台账"])
    source_ids = {str(record.get("资料ID") or "").strip() for record in source_rows}
    if "SRC-BEGIN-FULL-ORIGINAL" in source_ids:
        return "beginner_full_path"
    package_types = {str(record.get("包类型") or "").strip() for record in source_rows}
    if package_types == {"original_408_pilot"}:
        return "original_408_pilot"
    if package_types == {"original_408_full"}:
        return "original_408_full"
    return "generic"


def _expected_sheets(*, package_kind: ContentPackageKind) -> dict[str, tuple[str, ...]]:
    expected = dict(EXPECTED_SHEETS)
    if package_kind == "generic":
        return expected
    if package_kind == "beginner_full_path":
        expected.update(BEGINNER_FULL_PATH_EXPECTED_SHEETS)
        return expected
    if package_kind == "wangdao_408":
        expected.update(WANGDAO_EXPECTED_SHEETS)
    else:
        expected.update(ORIGINAL_408_EXPECTED_SHEETS)
    expected["学习阶段"] = (*expected["学习阶段"], "小节")
    if package_kind == "wangdao_408":
        expected["题库"] = (
            *expected["题库"],
            "对账结果",
            "题目来源页",
            "解析来源页",
        )
    else:
        expected["题库"] = (
            *expected["题库"],
            "真题核验状态",
            "真题年份",
            "真题题号",
            "核验来源JSON",
            "解析原创声明",
            "原创迁移题JSON",
        )
    return expected


def _wangdao_408_findings(
    rows: dict[str, list[dict[str, Any]]],
    *,
    assets_root: Path | None = None,
) -> tuple[list[Finding], dict[str, int | bool | str]]:
    findings: list[Finding] = []
    source_rows = rows["资料台账"]
    package_types = {str(record.get("包类型") or "").strip() for record in source_rows}
    package_type = next(iter(package_types)) if len(package_types) == 1 else "invalid"
    if package_type not in {"contract_fixture", "full_package"}:
        findings.append(
            Finding(
                "error",
                "wangdao_package_type_invalid",
                "资料台账必须一致声明 contract_fixture 或 full_package",
                "资料台账",
                details={"observed": sorted(package_types)},
            )
        )
    source_rows_by_id: dict[str, list[dict[str, Any]]] = {}
    for record in source_rows:
        source_rows_by_id.setdefault(
            str(record.get("资料ID") or "").strip(),
            [],
        ).append(record)
    for source_id, (file_name, sha256, page_count) in WANGDAO_SOURCE_CONTRACT.items():
        matched = source_rows_by_id.get(source_id, [])
        if len(matched) != 1:
            findings.append(
                Finding(
                    "error",
                    "wangdao_source_contract_mismatch",
                    f"王道绑定来源 {source_id} 必须恰好出现一次",
                    "资料台账",
                    details={"source_id": source_id, "row_count": len(matched)},
                )
            )
            continue
        record = matched[0]
        actual_page_count = as_int(record.get("页数")) or None
        if (
            str(record.get("文件名") or "").strip() != file_name
            or str(record.get("文件SHA256") or "").strip() != sha256
            or actual_page_count != page_count
            or str(record.get("审核状态") or "").strip() != "approved"
        ):
            findings.append(
                Finding(
                    "error",
                    "wangdao_source_contract_mismatch",
                    f"王道绑定来源 {source_id} 的文件事实不匹配",
                    "资料台账",
                    int(record["_row"]),
                    {"source_id": source_id},
                )
            )

    namespace_contract = (
        ("知识点", "知识点ID", "WD408-KP-"),
        ("知识关系", "关系ID", "WD408-REL-"),
        ("分层内容", "内容ID", "WD408-CNT-"),
        ("教学内容块", "内容块ID", "WD408-BLK-"),
        ("题库", "题目ID", "WD408-Q-"),
        ("图表资产", "资产ID", "WD408-ASSET-"),
        ("评分量规", "量规ID", "WD408-RUB-"),
        ("题目治理", "题目ID", "WD408-Q-"),
        ("学习阶段", "阶段ID", "WD408-STG-"),
        ("阶段测试蓝图", "蓝图ID", "WD408-BP-"),
        ("补弱路线", "路线ID", "WD408-REM-"),
        ("知识点图表资产", "资产ID", "WD408-ASSET-"),
    )
    for sheet, column, prefix in namespace_contract:
        for record in rows[sheet]:
            source_id = str(record.get(column) or "").strip()
            if source_id and not source_id.startswith(prefix):
                findings.append(
                    Finding(
                        "error",
                        "wangdao_id_namespace_invalid",
                        f"{sheet}.{column} 必须使用 {prefix} 命名空间",
                        sheet,
                        int(record["_row"]),
                        {"source_id": source_id, "required_prefix": prefix},
                    )
                )

    knowledge_ids = {str(record["知识点ID"]) for record in rows["知识点"]}
    knowledge_assets = {
        str(record.get("资产ID") or "").strip(): record for record in rows["知识点图表资产"]
    }
    if assets_root is not None:
        resolved_assets_root = assets_root.resolve()
        for sheet in ("图表资产", "知识点图表资产"):
            for record in rows[sheet]:
                if str(record.get("审核状态") or "").strip() != "approved":
                    continue
                normalized = (
                    str(record.get("主资产相对路径") or "").strip().replace("\\", "/").lstrip("/")
                )
                if not normalized:
                    continue
                relative_path = Path(normalized)
                if relative_path.parts and relative_path.parts[0] == assets_root.name:
                    relative_path = Path(*relative_path.parts[1:])
                resolved = (resolved_assets_root / relative_path).resolve()
                if not resolved.is_relative_to(resolved_assets_root) or not resolved.is_file():
                    continue
                expected_sha256 = str(record.get("文件SHA256") or "").strip()
                if (
                    not re.fullmatch(r"[0-9a-f]{64}", expected_sha256)
                    or sha256_file(resolved) != expected_sha256
                ):
                    findings.append(
                        Finding(
                            "error",
                            "wangdao_asset_hash_mismatch",
                            "approved 王道资产的 SHA-256 与文件不一致",
                            sheet,
                            int(record["_row"]),
                            {"asset_id": str(record.get("资产ID") or "")},
                        )
                    )
    blocks_by_point: dict[str, list[tuple[int, dict[str, Any]]]] = {}
    for record in rows.get("教学内容块", []):
        point_id = str(record.get("知识点ID") or "").strip()
        block_type = str(record.get("块类型") or "").strip()
        review_status = str(record.get("审核状态") or "").strip()
        block_order = as_int(record.get("块序"))
        if point_id not in knowledge_ids:
            findings.append(
                Finding(
                    "error",
                    "wangdao_block_orphan_point",
                    f"教学内容块引用不存在的知识点: {point_id}",
                    "教学内容块",
                    int(record["_row"]),
                )
            )
        if block_type not in WANGDAO_BLOCK_TYPES:
            findings.append(
                Finding(
                    "error",
                    "wangdao_block_type_invalid",
                    f"教学内容块类型不受支持: {block_type}",
                    "教学内容块",
                    int(record["_row"]),
                )
            )
        if review_status not in {"pending", "approved", "excluded"}:
            findings.append(
                Finding(
                    "error",
                    "wangdao_block_review_status_invalid",
                    f"教学内容块审核状态不受支持: {review_status}",
                    "教学内容块",
                    int(record["_row"]),
                )
            )
        if block_order < 1 or not str(record.get("来源页") or "").strip():
            findings.append(
                Finding(
                    "error",
                    "wangdao_block_source_or_order_invalid",
                    "教学内容块必须有正序块号和王道来源页",
                    "教学内容块",
                    int(record["_row"]),
                )
            )
        raw_payload = record.get("结构化载荷")
        if raw_payload not in (None, ""):
            try:
                parsed_payload = (
                    json.loads(raw_payload) if isinstance(raw_payload, str) else raw_payload
                )
            except json.JSONDecodeError:
                parsed_payload = None
            if not isinstance(parsed_payload, dict | list):
                findings.append(
                    Finding(
                        "error",
                        "wangdao_block_payload_invalid",
                        "结构化载荷必须是有效 JSON 对象或数组",
                        "教学内容块",
                        int(record["_row"]),
                    )
                )
        blocks_by_point.setdefault(point_id, []).append((block_order, record))
        if block_type == "image":
            asset_id = str(record.get("资产ID") or "").strip()
            asset = knowledge_assets.get(asset_id)
            if (
                asset is None
                or str(asset.get("知识点ID") or "").strip() != point_id
                or str(asset.get("审核状态") or "").strip() != "approved"
                or not str(asset.get("主资产相对路径") or "").strip()
            ):
                findings.append(
                    Finding(
                        "error",
                        "wangdao_image_block_asset_invalid",
                        "image 块必须引用同知识点的 approved 主资产",
                        "教学内容块",
                        int(record["_row"]),
                        {"asset_id": asset_id, "knowledge_point_id": point_id},
                    )
                )
    for point_id, ordered_blocks in blocks_by_point.items():
        observed = sorted(order for order, _ in ordered_blocks)
        expected = list(range(1, len(observed) + 1))
        if observed != expected:
            findings.append(
                Finding(
                    "error",
                    "wangdao_block_order_not_contiguous",
                    f"知识点 {point_id} 的教学内容块顺序不连续",
                    "教学内容块",
                    details={"knowledge_point_id": point_id, "observed": observed},
                )
            )

    approved_question_asset_ids = {
        str(record.get("题目ID") or "").strip()
        for record in rows["图表资产"]
        if str(record.get("审核状态") or "").strip() == "approved"
        and str(record.get("主资产相对路径") or "").strip()
    }
    unresolved_question_count = 0
    for record in rows["题库"]:
        question_id = str(record.get("题目ID") or "").strip()
        result = str(record.get("对账结果") or "").strip()
        review_status = str(record.get("审核状态") or "").strip()
        asset_dependency = str(record.get("图表依赖") or "").strip()
        if (
            asset_dependency
            and "无" not in asset_dependency
            and question_id not in approved_question_asset_ids
        ):
            findings.append(
                Finding(
                    "error",
                    "wangdao_question_asset_missing",
                    "依赖原书图表的题目必须关联 approved 主资产",
                    "题库",
                    int(record["_row"]),
                    {"question_id": question_id},
                )
            )
        if str(record.get("适用人群") or "").strip() != "408考研":
            findings.append(
                Finding(
                    "error",
                    "wangdao_question_audience_invalid",
                    "王道题目适用人群必须仅为 408考研",
                    "题库",
                    int(record["_row"]),
                )
            )
        if result not in WANGDAO_RECONCILIATION_RESULTS:
            findings.append(
                Finding(
                    "error",
                    "wangdao_question_reconciliation_invalid",
                    f"题目缺少有效对账结果: {record.get('题目ID')}",
                    "题库",
                    int(record["_row"]),
                )
            )
            unresolved_question_count += 1
            continue
        if result == "pending":
            unresolved_question_count += 1
            findings.append(
                Finding(
                    "error",
                    "wangdao_question_reconciliation_unresolved",
                    "pending 习题尚未完成题干、答案、解析和页码对账",
                    "题库",
                    int(record["_row"]),
                )
            )
        if review_status == "approved" and result not in {
            "imported_auto",
            "imported_rubric",
        }:
            findings.append(
                Finding(
                    "error",
                    "wangdao_question_approved_without_import_result",
                    "approved 题目必须已进入自动评分或量规评分路径",
                    "题库",
                    int(record["_row"]),
                )
            )
        if result.startswith("imported_") and (
            not str(record.get("题目来源页") or "").strip()
            or not str(record.get("解析来源页") or "").strip()
        ):
            findings.append(
                Finding(
                    "error",
                    "wangdao_question_source_page_missing",
                    "已导入题目必须同时绑定题目页与解析页",
                    "题库",
                    int(record["_row"]),
                )
            )

    reachable_sheets = (
        "知识点",
        "知识关系",
        "分层内容",
        "教学内容块",
        "题库",
        "图表资产",
        "评分量规",
        "题目治理",
        "学习阶段",
        "阶段测试蓝图",
        "补弱路线",
        "知识点图表资产",
    )
    legacy_source_rows: list[dict[str, Any]] = []
    for sheet in reachable_sheets:
        for record in rows[sheet]:
            rendered = json.dumps(
                {key: value for key, value in record.items() if key != "_row"},
                ensure_ascii=False,
                default=str,
            )
            if any(pattern.search(rendered) for pattern in WANGDAO_LEGACY_SOURCE_PATTERNS):
                legacy_source_rows.append({"sheet": sheet, "row": int(record["_row"])})
    if legacy_source_rows:
        findings.append(
            Finding(
                "error",
                "wangdao_legacy_source_reachable",
                "王道 408 学生可达内容仍含 OS1-OS8 或 v1.9 旧来源",
                details={"rows": legacy_source_rows},
            )
        )

    if not rows["408替换台账"]:
        findings.append(
            Finding(
                "error",
                "wangdao_replacement_ledger_empty",
                "408替换台账不能为空",
                "408替换台账",
            )
        )
    for record in rows["408替换台账"]:
        if str(record.get("处理结果") or "").strip() not in {
            "retired_replaced",
            "retired_no_equivalent",
            "historical_only",
        }:
            findings.append(
                Finding(
                    "error",
                    "wangdao_replacement_result_invalid",
                    "408替换台账不得保留 active 旧内容",
                    "408替换台账",
                    int(record["_row"]),
                )
            )

    if package_type == "full_package":
        expected_chapter_orders = {1, 2, 3, 4, 5}
        knowledge_chapter_orders = {as_int(record.get("章节序号")) for record in rows["知识点"]}
        stage_chapter_orders = {as_int(record.get("章节序号")) for record in rows["学习阶段"]}
        if (
            knowledge_chapter_orders != expected_chapter_orders
            or stage_chapter_orders != expected_chapter_orders
        ):
            findings.append(
                Finding(
                    "error",
                    "wangdao_chapter_coverage_incomplete",
                    "full_package 必须在知识点和学习阶段中完整覆盖王道五章",
                    details={
                        "knowledge_chapter_orders": sorted(knowledge_chapter_orders),
                        "stage_chapter_orders": sorted(stage_chapter_orders),
                    },
                )
            )

    return findings, {
        "wangdao_408_package": True,
        "wangdao_408_package_type": package_type,
        "wangdao_408_source_count": sum(
            len(source_rows_by_id.get(source_id, [])) for source_id in WANGDAO_SOURCE_CONTRACT
        ),
        "legacy_source_reachable_count": len(legacy_source_rows),
        "teaching_content_block_count": len(rows["教学内容块"]),
        "unresolved_question_reconciliation_count": unresolved_question_count,
    }


def _json_value(value: Any) -> Any:
    if value in (None, ""):
        return None
    if not isinstance(value, str):
        return value
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return None


def _normalized_source_host(value: Any) -> str:
    parsed = urlparse(str(value or "").strip())
    host = (parsed.hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


def _original_408_findings(
    rows: dict[str, list[dict[str, Any]]],
    *,
    package_kind: ContentPackageKind,
) -> tuple[list[Finding], dict[str, int | bool | str]]:
    findings: list[Finding] = []
    source_rows = rows["资料台账"]
    full_course = package_kind == "original_408_full"
    expected_package_type = "original_408_full" if full_course else "original_408_pilot"
    expected_scope = "full_operating_system_course" if full_course else "process_threads_pilot"
    source_contract_valid = (
        len(source_rows) == 1
        and str(source_rows[0].get("包类型") or "").strip() == expected_package_type
        and str(source_rows[0].get("权利状态") or "").strip() == "owned"
        and str(source_rows[0].get("课程路径") or "").strip() == "exam_408"
        and str(source_rows[0].get("试点范围") or "").strip() == expected_scope
        and str(source_rows[0].get("审核状态") or "").strip() == "approved"
    )
    if not source_contract_valid:
        findings.append(
            Finding(
                "error",
                "original_408_origin_contract_invalid",
                f"原创 408 内容包必须声明 owned、exam_408、{expected_scope} 的唯一来源清单",
                "资料台账",
            )
        )

    if full_course:
        namespace_contract = (
            ("资料台账", "资料ID", "OS408-SRC-"),
            ("知识点", "知识点ID", "OS408-"),
            ("知识关系", "关系ID", "OS408-REL-"),
            ("分层内容", "内容ID", "OS408-"),
            ("教学内容块", "内容块ID", "OS408-"),
            ("题库", "题目ID", "OS408-"),
            ("图表资产", "资产ID", "OS408-"),
            ("评分量规", "量规ID", "OS408-"),
            ("题目治理", "题目ID", "OS408-"),
            ("学习阶段", "阶段ID", "OS408-"),
            ("阶段测试蓝图", "蓝图ID", "OS408-"),
            ("补弱路线", "路线ID", "OS408-"),
            ("知识点图表资产", "资产ID", "OS408-"),
        )
    else:
        namespace_contract = (
            ("资料台账", "资料ID", "OS408-PT-SRC-"),
            ("知识点", "知识点ID", "OS408-PT-KP-"),
            ("知识关系", "关系ID", "OS408-PT-REL-"),
            ("分层内容", "内容ID", "OS408-PT-CNT-"),
            ("教学内容块", "内容块ID", "OS408-PT-BLK-"),
            ("题库", "题目ID", "OS408-PT-Q-"),
            ("图表资产", "资产ID", "OS408-PT-ASSET-"),
            ("评分量规", "量规ID", "OS408-PT-RUB-"),
            ("题目治理", "题目ID", "OS408-PT-Q-"),
            ("学习阶段", "阶段ID", "OS408-PT-STG-"),
            ("阶段测试蓝图", "蓝图ID", "OS408-PT-BP-"),
            ("补弱路线", "路线ID", "OS408-PT-REM-"),
            ("知识点图表资产", "资产ID", "OS408-PT-ASSET-"),
        )
    for sheet, column, prefix in namespace_contract:
        for record in rows[sheet]:
            source_id = str(record.get(column) or "").strip()
            if source_id and not source_id.startswith(prefix):
                findings.append(
                    Finding(
                        "error",
                        "original_408_id_namespace_invalid",
                        f"{sheet}.{column} 必须使用 {prefix} 命名空间",
                        sheet,
                        int(record["_row"]),
                        {"source_id": source_id, "required_prefix": prefix},
                    )
                )

    student_reachable_sheets = (
        "知识点",
        "知识关系",
        "分层内容",
        "教学内容块",
        "题库",
        "图表资产",
        "评分量规",
        "题目治理",
        "学习阶段",
        "阶段测试蓝图",
        "补弱路线",
        "知识点图表资产",
    )
    wangdao_rows: list[dict[str, int | str]] = []
    legacy_rows: list[dict[str, int | str]] = []
    for sheet in student_reachable_sheets:
        for record in rows[sheet]:
            rendered = json.dumps(
                {key: value for key, value in record.items() if key != "_row"},
                ensure_ascii=False,
                default=str,
            )
            if ORIGINAL_408_WANGDAO_PATTERN.search(rendered):
                wangdao_rows.append({"sheet": sheet, "row": int(record["_row"])})
            if any(pattern.search(rendered) for pattern in WANGDAO_LEGACY_SOURCE_PATTERNS):
                legacy_rows.append({"sheet": sheet, "row": int(record["_row"])})
    if wangdao_rows:
        findings.append(
            Finding(
                "error",
                "original_408_wangdao_reference_detected",
                "原创 408 学生可达内容不得包含王道来源、标识或表述",
                details={"rows": wangdao_rows},
            )
        )
    if legacy_rows:
        findings.append(
            Finding(
                "error",
                "original_408_legacy_content_detected",
                "原创 408 学生可达内容不得包含 OS1-OS8 或 v1.9 旧来源",
                details={"rows": legacy_rows},
            )
        )

    knowledge_ids = {str(record.get("知识点ID") or "").strip() for record in rows["知识点"]}
    blocks_by_point: dict[str, list[int]] = {}
    for record in rows["教学内容块"]:
        point_id = str(record.get("知识点ID") or "").strip()
        block_order = as_int(record.get("块序"))
        block_type = str(record.get("块类型") or "").strip()
        if point_id not in knowledge_ids:
            findings.append(
                Finding(
                    "error",
                    "original_408_block_orphan_point",
                    "原创教学内容块引用了不存在的知识点",
                    "教学内容块",
                    int(record["_row"]),
                    {"knowledge_point_id": point_id},
                )
            )
        if block_type not in WANGDAO_BLOCK_TYPES:
            findings.append(
                Finding(
                    "error",
                    "original_408_block_type_invalid",
                    f"原创教学内容块类型不受支持: {block_type}",
                    "教学内容块",
                    int(record["_row"]),
                )
            )
        if block_order < 1 or not str(record.get("来源标识") or "").strip():
            findings.append(
                Finding(
                    "error",
                    "original_408_block_source_or_order_invalid",
                    "原创教学内容块必须有正序块号和原创来源标识",
                    "教学内容块",
                    int(record["_row"]),
                )
            )
        payload = record.get("结构化载荷")
        if payload not in (None, "") and not isinstance(_json_value(payload), dict | list):
            findings.append(
                Finding(
                    "error",
                    "original_408_block_payload_invalid",
                    "结构化载荷必须是有效 JSON 对象或数组",
                    "教学内容块",
                    int(record["_row"]),
                )
            )
        blocks_by_point.setdefault(point_id, []).append(block_order)
    for point_id, orders in blocks_by_point.items():
        if sorted(orders) != list(range(1, len(orders) + 1)):
            findings.append(
                Finding(
                    "error",
                    "original_408_block_order_not_contiguous",
                    f"知识点 {point_id} 的原创教学内容块顺序不连续",
                    "教学内容块",
                )
            )

    verified_true_exam_count = 0
    quarantined_true_exam_count = 0
    for record in rows["题库"]:
        source_type = str(record.get("来源类型") or "").strip()
        if str(record.get("解析原创声明") or "").strip() != "original":
            findings.append(
                Finding(
                    "error",
                    "original_408_explanation_origin_invalid",
                    "原创试点的每道题都必须声明解析为 original",
                    "题库",
                    int(record["_row"]),
                )
            )
        if source_type == SUPPLIED_EXAM_SOURCE_TYPE:
            errors = supplied_exam_errors(
                source_id=str(record.get("题目ID") or ""),
                prompt=str(record.get("题干") or ""),
                options=_json_value(record.get("选项")),
                standard_answer=str(record.get("标准答案") or "") or None,
                metadata=_json_value(record.get(SUPPLIED_EXAM_RAW_KEY)),
            )
            metadata = _json_value(record.get(SUPPLIED_EXAM_RAW_KEY))
            disputed = (
                isinstance(metadata, dict)
                and metadata.get("answer_verification_status") == "disputed"
            )
            if str(record.get("答案状态") or "") != ("needs_review" if disputed else "verified"):
                errors.append("supplied_exam_workbook_answer_status_mismatch")
            for code in errors:
                findings.append(
                    Finding(
                        "error",
                        code,
                        "所供真题字段、资料页码或核验状态不完整",
                        "题库",
                        int(record["_row"]),
                    )
                )
            if errors:
                quarantined_true_exam_count += 1
            elif not disputed:
                verified_true_exam_count += 1
            continue
        if source_type not in ORIGINAL_408_PUBLIC_EXAM_SOURCE_TYPES:
            continue
        question_id = str(record.get("题目ID") or "").strip()
        if record.get(LOCAL_EXAM_COMPARISON_RAW_KEY) not in (None, ""):
            comparison_errors = local_exam_comparison_errors(
                _json_value(record.get(LOCAL_EXAM_COMPARISON_RAW_KEY)),
                source_id=question_id,
                question_sha256=str(record.get("真题内容SHA256") or ""),
            )
            for code in comparison_errors:
                findings.append(
                    Finding(
                        "error",
                        code,
                        "本机真题对照页码或题目绑定无效",
                        "题库",
                        int(record["_row"]),
                    )
                )
        sources = _json_value(record.get("核验来源JSON"))
        source_items = sources if isinstance(sources, list) else []
        status_valid = str(record.get("真题核验状态") or "").strip() == "verified"
        year_valid = 2009 <= as_int(record.get("真题年份")) <= 2026
        number_valid = as_int(record.get("真题题号")) > 0
        source_shapes_valid = len(source_items) >= 2 and all(
            isinstance(source, dict)
            and set(source) >= ORIGINAL_408_SOURCE_FIELDS
            and str(source.get("url") or "").startswith("https://")
            and re.fullmatch(r"[0-9a-f]{64}", str(source.get("content_sha256") or ""))
            and not ORIGINAL_408_WANGDAO_PATTERN.search(
                json.dumps(source, ensure_ascii=False, default=str)
            )
            for source in source_items
        )
        hosts = {
            _normalized_source_host(source.get("url"))
            for source in source_items
            if isinstance(source, dict)
        }
        hosts.discard("")
        independent = len(hosts) >= 2
        if not independent:
            findings.append(
                Finding(
                    "error",
                    "original_408_true_exam_sources_not_independent",
                    "公开真题必须由至少两个不同站点的非王道来源逐字段核验",
                    "题库",
                    int(record["_row"]),
                    {"question_id": question_id, "hosts": sorted(hosts)},
                )
            )
        transfer = _json_value(record.get("原创迁移题JSON"))
        transfer_valid = isinstance(transfer, dict) and {
            "prompt",
            "options",
            "standard_answer",
            "explanation",
        } <= set(transfer)
        if not (
            status_valid
            and year_valid
            and number_valid
            and source_shapes_valid
            and independent
            and transfer_valid
        ):
            quarantined_true_exam_count += 1
            findings.append(
                Finding(
                    "error",
                    "original_408_true_exam_verification_incomplete",
                    "公开真题的题号、双源证据或原创迁移题不完整，必须隔离",
                    "题库",
                    int(record["_row"]),
                    {"question_id": question_id},
                )
            )
        else:
            verified_true_exam_count += 1

    return findings, {
        "original_408_pilot_package": not full_course,
        "original_408_full_package": full_course,
        "original_408_source_contract_valid": source_contract_valid,
        "original_408_wangdao_reference_count": len(wangdao_rows),
        "original_408_legacy_reference_count": len(legacy_rows),
        "original_408_verified_true_exam_count": verified_true_exam_count,
        "original_408_quarantined_true_exam_count": quarantined_true_exam_count,
        "teaching_content_block_count": len(rows["教学内容块"]),
    }


def _beginner_full_path_findings(
    rows: dict[str, list[dict[str, Any]]],
) -> tuple[list[Finding], dict[str, int | bool]]:
    findings: list[Finding] = []
    stage_order = {
        str(record.get("阶段ID") or ""): as_int(record.get("阶段序号"))
        for record in rows["学习阶段"]
    }
    point_stage_order: dict[str, int] = {}
    for record in rows["学习阶段"]:
        order = as_int(record.get("阶段序号"))
        for point_id in split_ids(record.get("知识点ID清单")):
            point_stage_order[point_id] = order

    review_anchor_count = 0
    for record in rows["阶段测试蓝图"]:
        stage_id = str(record.get("阶段ID") or "")
        coverage = str(record.get("知识点覆盖") or "")
        if BLUEPRINT_REVIEW_MARKER not in coverage:
            findings.append(
                Finding(
                    "error",
                    "beginner_full_path_review_scope_missing",
                    "初学者全路径蓝图必须显式声明必要复习锚点(无时写无)",
                    "阶段测试蓝图",
                    int(record["_row"]),
                    {"stage_id": stage_id},
                )
            )
            continue
        review_ids = blueprint_review_ids(coverage)
        review_anchor_count += len(review_ids)
        current_order = stage_order.get(stage_id, 0)
        for point_id in review_ids:
            referenced_order = point_stage_order.get(point_id)
            if referenced_order is None:
                findings.append(
                    Finding(
                        "error",
                        "beginner_full_path_review_anchor_unknown",
                        "必要复习锚点不存在于当前64课阶段路线",
                        "阶段测试蓝图",
                        int(record["_row"]),
                        {"stage_id": stage_id, "knowledge_point_id": point_id},
                    )
                )
            elif referenced_order >= current_order:
                findings.append(
                    Finding(
                        "error",
                        "beginner_full_path_review_anchor_not_earlier",
                        "必要复习锚点必须来自当前阶段之前",
                        "阶段测试蓝图",
                        int(record["_row"]),
                        {
                            "stage_id": stage_id,
                            "knowledge_point_id": point_id,
                            "review_stage_order": referenced_order,
                            "current_stage_order": current_order,
                        },
                    )
                )
    return findings, {
        "beginner_full_path_package": True,
        "beginner_full_path_review_anchor_count": review_anchor_count,
    }


def _reading_layer_findings(rows: dict[str, list[dict[str, Any]]]) -> list[Finding]:
    """Legacy lessons remain valid; revised lessons require complete reading layers."""
    by_point: dict[str, list[tuple[dict[str, Any], Any]]] = {}
    for record in rows.get("教学内容块", []):
        try:
            payload = json.loads(str(record.get("结构化载荷") or "{}"))
        except json.JSONDecodeError:
            continue  # The payload syntax finding is emitted by the existing validator.
        layer = payload.get("reading_layer") if isinstance(payload, dict) else None
        by_point.setdefault(str(record.get("知识点ID") or ""), []).append((record, layer))
    findings: list[Finding] = []
    for point, entries in by_point.items():
        layers = [layer for _, layer in entries]
        if not any(layer is not None for layer in layers):
            continue
        if not all(layer in ("brief", "detail", "shared") for layer in layers) or not {
            "brief", "detail"
        }.issubset(layers):
            findings.append(
                Finding(
                    "error", "reading_layers_incomplete",
                    "新版微课需要完整的知识提要和详细解释，所有内容块须指定阅读层。",
                    "教学内容块", int(entries[0][0]["_row"]), {"knowledge_point_id": point},
                )
            )
    return findings


def _formative_checkpoint_findings(
    rows: dict[str, list[dict[str, Any]]],
) -> list[Finding]:
    findings: list[Finding] = []
    for record in rows.get("教学内容块", []):
        try:
            payload = json.loads(str(record.get("结构化载荷") or "{}"))
        except json.JSONDecodeError:
            continue
        if not isinstance(payload, dict) or payload.get("kind") != "checkpoint":
            continue
        if payload.get("assessment_mode") != "formative_not_graded":
            continue
        if payload.get("response_format") == "numeric_fields":
            from os_agent_system.modules.content.checkpoint_contract import (
                numeric_checkpoint_definition,
            )

            try:
                numeric_checkpoint_definition(payload)
            except ValueError:
                findings.append(Finding(
                    "error", "formative_checkpoint_numeric_invalid",
                    "数值练习必须有完整题干、有限且不重复的字段及逐项可核对的整数答案",
                    "教学内容块", int(record["_row"]),
                    {"block_id": record.get("内容块ID")},
                ))
            continue
        options = payload.get("options")
        if options in (None, [], {}):
            continue
        if isinstance(options, dict):
            option_keys = set(options) if all(isinstance(key, str) for key in options) else set()
        elif isinstance(options, list):
            option_keys = (
                {chr(65 + index) for index, value in enumerate(options)}
                if all(isinstance(value, str) for value in options)
                else set()
            )
        else:
            option_keys = set()
        key = payload.get("answer_key")
        if (
            not isinstance(payload.get("prompt"), str)
            or not payload["prompt"].strip()
            or not option_keys
            or not isinstance(key, str)
            or key not in option_keys
        ):
            findings.append(Finding(
                "error",
                "formative_checkpoint_answer_key_invalid",
                "形成性检查题必须有题干、选项和位于选项键集合内的显式答案键",
                "教学内容块",
                int(record["_row"]),
                {"block_id": record.get("内容块ID")},
            ))
    return findings


def _referential_findings(
    rows: dict[str, list[dict[str, Any]]],
    assets_root: Path,
) -> tuple[list[Finding], set[str]]:
    findings: list[Finding] = []
    referenced_assets: set[str] = set()
    knowledge_ids = {str(item["知识点ID"]) for item in rows["知识点"]}
    question_ids = {str(item["题目ID"]) for item in rows["题库"]}
    stage_ids = {str(item["阶段ID"]) for item in rows["学习阶段"]}

    references: list[tuple[str, str, str, set[str]]] = [
        ("知识关系", "起点ID", "knowledge_point", knowledge_ids),
        ("知识关系", "终点ID", "knowledge_point", knowledge_ids),
        ("分层内容", "知识点ID", "knowledge_point", knowledge_ids),
        ("题库", "关联知识点ID", "knowledge_point", knowledge_ids),
        ("评分量规", "题目ID", "question", question_ids),
        ("题目治理", "题目ID", "question", question_ids),
        ("学习阶段", "知识点ID清单", "knowledge_point", knowledge_ids),
        ("阶段测试蓝图", "阶段ID", "stage", stage_ids),
        ("补弱路线", "知识点ID", "knowledge_point", knowledge_ids),
        ("补弱路线", "阶段ID", "stage", stage_ids),
        ("补弱路线", "建议练习题ID", "question", question_ids),
        ("图表资产", "题目ID", "question", question_ids),
        ("知识点图表资产", "知识点ID", "knowledge_point", knowledge_ids),
    ]
    if "教学内容块" in rows:
        references.append(("教学内容块", "知识点ID", "knowledge_point", knowledge_ids))
    for sheet, column, target, valid_ids in references:
        for record in rows[sheet]:
            values = split_ids(record.get(column))
            for source_id in values:
                if source_id not in valid_ids:
                    findings.append(
                        Finding(
                            "error",
                            "orphan_reference",
                            f"{sheet}.{column} 引用了不存在的 {target}: {source_id}",
                            sheet,
                            int(record["_row"]),
                            {"column": column, "target": target, "source_id": source_id},
                        )
                    )

    for sheet in ("图表资产", "知识点图表资产"):
        for record in rows[sheet]:
            for column in ASSET_PATH_COLUMNS:
                for relative in split_asset_paths(record.get(column)):
                    normalized = relative.replace("\\", "/").lstrip("/")
                    relative_path = Path(normalized)
                    if relative_path.parts and relative_path.parts[0] == assets_root.name:
                        relative_path = Path(*relative_path.parts[1:])
                    resolved = (assets_root / relative_path).resolve()
                    if not resolved.is_relative_to(assets_root.resolve()):
                        findings.append(
                            Finding(
                                "error",
                                "invalid_asset_path",
                                f"资源路径越过 assets 根目录: {normalized}",
                                sheet,
                                int(record["_row"]),
                                {"column": column, "relative_path": normalized},
                            )
                        )
                        continue
                    canonical = relative_path.as_posix()
                    referenced_assets.add(canonical)
                    if not resolved.is_file():
                        findings.append(
                            Finding(
                                "error",
                                "missing_asset",
                                f"找不到资源文件: {canonical}",
                                sheet,
                                int(record["_row"]),
                                {"column": column, "relative_path": canonical},
                            )
                        )
    return findings, referenced_assets


def _duplicate_findings(
    rows: dict[str, list[dict[str, Any]]],
    *,
    package_kind: ContentPackageKind,
) -> list[Finding]:
    findings: list[Finding] = []
    id_columns = dict(ID_COLUMNS)
    if package_kind in {
        "beginner_full_path",
        "wangdao_408",
        "original_408_pilot",
        "original_408_full",
    }:
        id_columns["资料台账"] = "资料ID"
        id_columns["教学内容块"] = "内容块ID"
    for sheet, column in id_columns.items():
        counter = Counter(str(record.get(column, "")).strip() for record in rows[sheet])
        duplicates = sorted(value for value, count in counter.items() if value and count > 1)
        for duplicate in duplicates:
            findings.append(
                Finding(
                    "error",
                    "duplicate_id",
                    f"{sheet}.{column} 存在重复标识: {duplicate}",
                    sheet,
                    details={"column": column, "source_id": duplicate},
                )
            )
    return findings


def _formula_findings(workbook: Any) -> list[Finding]:
    findings: list[Finding] = []
    for worksheet in workbook.worksheets:
        for row in worksheet.iter_rows():
            for cell in row:
                if _is_formula_error(cell):
                    findings.append(
                        Finding(
                            "error",
                            "formula_error",
                            f"{worksheet.title}!{cell.coordinate} 包含公式错误 {cell.value}",
                            worksheet.title,
                            cell.row,
                            {"coordinate": cell.coordinate, "value": str(cell.value)},
                        )
                    )
    return findings


def _is_formula_error(cell: Cell) -> bool:
    return cell.data_type == "e" or (
        isinstance(cell.value, str) and cell.value.strip() in FORMULA_ERRORS
    )


def _release_gate_findings(
    rows: dict[str, list[dict[str, Any]]],
    *,
    final_review_v3: bool = False,
) -> list[Finding]:
    findings: list[Finding] = []
    default_pool_eligibility = {
        str(record["题目ID"]): is_truthy(record.get("默认组卷资格")) for record in rows["题目治理"]
    }
    auto_score_eligibility = {
        str(record["题目ID"]): (
            "rubric_assisted"
            if str(record.get("自动评分资格") or "").strip() == "量规辅助"
            else ("eligible" if is_truthy(record.get("自动评分资格")) else "ineligible")
        )
        for record in rows["题目治理"]
    }
    stage_lesson_scopes = {
        str(record["阶段ID"]): set(split_ids(record.get("知识点ID清单")))
        for record in rows["学习阶段"]
    }
    stage_review_scopes = {
        str(record["阶段ID"]): set(blueprint_review_ids(record.get("知识点覆盖")))
        for record in rows["阶段测试蓝图"]
    }
    stage_scopes = {
        stage_id: scope | stage_review_scopes.get(stage_id, set())
        for stage_id, scope in stage_lesson_scopes.items()
    }
    question_scopes = {
        str(record["题目ID"]): set(split_ids(record.get("关联知识点ID"))) for record in rows["题库"]
    }
    duplicate_groups = {
        str(record["题目ID"]): str(record.get("重复组") or "").strip() for record in rows["题库"]
    }
    asset_ready = {
        str(record["题目ID"]): (
            not (dependency := str(record.get("图表依赖") or "").strip())
            or "无" in dependency
            or "已补齐" in dependency
        )
        for record in rows["题库"]
    }
    questions_with_answers = {
        str(record["题目ID"])
        for record in rows["题库"]
        if str(record.get("标准答案") or "").strip()
    }
    rubrics_by_question: dict[str, list[dict[str, Any]]] = {}
    for record in rows["评分量规"]:
        rubrics_by_question.setdefault(str(record["题目ID"]), []).append(record)
    usable_rubric_question_ids = {
        question_id
        for question_id, rubric_records in rubrics_by_question.items()
        if len(rubric_records) == 1
        and (
            not final_review_v3
            or str(rubric_records[0].get("审核状态") or "").strip() == "approved"
        )
        and as_int(rubric_records[0].get("总分")) > 0
        and bool(str(rubric_records[0].get("得分点与分值") or "").strip())
    }
    rubric_assisted_default_questions = {
        question_id
        for question_id, eligible in default_pool_eligibility.items()
        if eligible and auto_score_eligibility.get(question_id) == "rubric_assisted"
    }
    unsupported_rubric_default_questions = (
        rubric_assisted_default_questions - usable_rubric_question_ids
    )
    unsupported_by_stage: dict[str, int] = {}
    for record in rows["阶段测试蓝图"]:
        stage_id = str(record["阶段ID"])
        question_count = as_int(record.get("阶段题量"))
        available = as_int(record.get("可用题目数量"))
        retests = as_int(record.get("重测机会"))
        stage_scope = stage_scopes.get(stage_id, set())
        actual_available_ids = {
            question_id
            for question_id, knowledge_ids in question_scopes.items()
            if default_pool_eligibility.get(question_id, False)
            and bool(knowledge_ids & stage_scope)
        }
        runtime_available_ids = {
            question_id
            for question_id in actual_available_ids
            if (
                auto_score_eligibility.get(question_id) == "eligible"
                or (
                    auto_score_eligibility.get(question_id) == "rubric_assisted"
                    and question_id in usable_rubric_question_ids
                )
            )
            and question_id in questions_with_answers
            and asset_ready.get(question_id, False)
        }
        rubric_unavailable_ids = actual_available_ids & unsupported_rubric_default_questions
        if rubric_unavailable_ids:
            unsupported_by_stage[stage_id] = len(rubric_unavailable_ids)
        if available != len(actual_available_ids):
            findings.append(
                Finding(
                    "warning",
                    "blueprint_pool_count_mismatch",
                    (
                        f"{stage_id} 蓝图声明可用题 {available}, "
                        "按阶段知识点与默认组卷资格计算为 "
                        f"{len(actual_available_ids)}"
                    ),
                    "阶段测试蓝图",
                    int(record["_row"]),
                    {
                        "stage_id": stage_id,
                        "declared_available_question_count": available,
                        "actual_available_question_count": len(actual_available_ids),
                    },
                )
            )
        runtime_capacity_keys = {
            (
                f"group:{duplicate_groups[question_id]}"
                if duplicate_groups.get(question_id)
                else f"question:{question_id}"
            )
            for question_id in runtime_available_ids
        }
        runtime_pool_capacity = len(runtime_capacity_keys)
        adaptive_policy = adaptive_retest_policy_enabled(str(record.get("重测组卷") or ""))
        adaptive_retest_cap: int | None = None
        if adaptive_policy and retests > 0:
            safe_pool_cap = 1 + ((runtime_pool_capacity - question_count) // retests)
            adaptive_retest_cap = min(
                question_count,
                ADAPTIVE_RETEST_MAX_QUESTION_COUNT,
                safe_pool_cap,
            )
            required_runtime_pool = question_count + retests * max(0, adaptive_retest_cap - 1)
        else:
            required_runtime_pool = question_count + retests * max(0, question_count - 1)
        adaptive_minimum_unavailable = (
            adaptive_policy
            and retests > 0
            and (
                adaptive_retest_cap is None
                or adaptive_retest_cap < ADAPTIVE_RETEST_MIN_QUESTION_COUNT
            )
        )
        if runtime_pool_capacity < required_runtime_pool or adaptive_minimum_unavailable:
            required_display = (
                max(
                    required_runtime_pool,
                    question_count + retests * (ADAPTIVE_RETEST_MIN_QUESTION_COUNT - 1),
                )
                if adaptive_minimum_unavailable
                else required_runtime_pool
            )
            findings.append(
                Finding(
                    "warning",
                    "runtime_retest_pool_not_guaranteed",
                    (
                        f"{stage_id} 当前合规题池容量 {runtime_pool_capacity}, "
                        f"要在 {retests} 次重测中排除每次失败前答对的题, "
                        f"最坏情况至少需要 {required_display}"
                    ),
                    "阶段测试蓝图",
                    int(record["_row"]),
                    {
                        "stage_id": str(record["阶段ID"]),
                        "question_count": question_count,
                        "runtime_auto_scoreable_question_count": (runtime_pool_capacity),
                        "required_runtime_question_count": required_display,
                        "retest_opportunities": retests,
                        "guarantee_basis": (
                            (
                                "initial_question_count + retest_opportunities * "
                                "(adaptive_retest_question_count_cap - 1)"
                            )
                            if adaptive_policy
                            else (
                                "initial_question_count + retest_opportunities * "
                                "(question_count - 1)"
                            )
                        ),
                        "adaptive_retest_question_count_cap": adaptive_retest_cap,
                    },
                )
            )

    if unsupported_rubric_default_questions:
        findings.append(
            Finding(
                "warning",
                "runtime_grading_coverage_incomplete",
                (
                    f"{len(unsupported_rubric_default_questions)} 道默认量规辅助题 "
                    "缺少可执行评分量规，不能进入教师确认式评分流程"
                ),
                "题目治理",
                details={
                    "unsupported_default_question_count": len(unsupported_rubric_default_questions),
                    "counts_by_stage": unsupported_by_stage,
                    "required_resolution": (
                        "complete rubric data or teacher-approved blueprint pool revision"
                    ),
                },
            )
        )

    provisional: list[dict[str, Any]] = []
    for sheet, column in (
        ("学习阶段", "参数状态"),
        ("阶段测试蓝图", "参数状态"),
        ("掌握度规则", "参数状态"),
        ("补弱路线", "规则状态"),
    ):
        for record in rows[sheet]:
            status = str(record.get(column) or "")
            if any(marker in status for marker in UNAPPROVED_TEACHER_PARAMETER_MARKERS):
                provisional.append({"sheet": sheet, "row": record["_row"], "status": status})
    if provisional:
        counts = Counter(item["sheet"] for item in provisional)
        findings.append(
            Finding(
                "warning",
                "teacher_parameters_unapproved",
                "阶段、掌握度或补弱参数仍含未获教师签字或明确审定的值",
                details={"counts_by_sheet": dict(counts), "total": len(provisional)},
            )
        )
    return findings


def _final_review_difficulty_band_findings(
    rows: dict[str, list[dict[str, Any]]],
) -> list[Finding]:
    findings: list[Finding] = []
    questions_by_id = {str(record["题目ID"]): record for record in rows["题库"]}
    eligible_counts: Counter[str] = Counter()
    band_counts_by_chapter: dict[str, Counter[str]] = {}
    for record in rows["题库"]:
        if not str(record.get("章节") or "").strip():
            findings.append(
                Finding(
                    "error",
                    "final_review_question_chapter_missing",
                    "期末复习 V3 库存题必须填写章节",
                    "题库",
                    int(record["_row"]),
                    {"question_id": str(record["题目ID"])},
                )
            )
    required_chapters = {
        str(record.get("章节") or "")
        for record in rows["学习阶段"]
        if str(record.get("章节") or "").strip()
    }
    for record in rows["题目治理"]:
        question_id = str(record["题目ID"])
        raw_band = str(record.get("期末复习难度档") or "").strip()
        if question_id not in questions_by_id:
            if raw_band:
                findings.append(
                    Finding(
                        "error",
                        "final_review_difficulty_band_question_missing",
                        "期末复习难度档对应的题目不存在",
                        "题目治理",
                        int(record["_row"]),
                        {"question_id": question_id},
                    )
                )
            continue
        if raw_band and raw_band not in REVIEW_DIFFICULTY_BAND_VALUES:
            findings.append(
                Finding(
                    "error",
                    "final_review_difficulty_band_invalid",
                    "期末复习难度档必须是基础档、核心档或挑战档",
                    "题目治理",
                    int(record["_row"]),
                    {"question_id": question_id, "value": raw_band},
                )
            )
        if not is_truthy(record.get("默认组卷资格")):
            continue
        chapter = str(questions_by_id[question_id].get("章节") or "")
        if not raw_band:
            findings.append(
                Finding(
                    "error",
                    "final_review_difficulty_band_missing",
                    "默认组卷题必须填写期末复习难度档",
                    "题目治理",
                    int(record["_row"]),
                    {"question_id": question_id},
                )
            )
            continue
        if raw_band not in REVIEW_DIFFICULTY_BAND_VALUES:
            continue
        if not chapter.strip():
            continue
        eligible_counts[chapter] += 1
        band_counts_by_chapter.setdefault(chapter, Counter())[raw_band] += 1

    for chapter in sorted(required_chapters):
        counts = band_counts_by_chapter.get(chapter, Counter())
        if eligible_counts[chapter] < 20 or any(
            counts[band] < 3 for band in REVIEW_DIFFICULTY_BAND_VALUES
        ):
            findings.append(
                Finding(
                    "error",
                    "final_review_chapter_inventory_incomplete",
                    "每章期末复习题池至少需要20题，且三档各至少3题",
                    "题目治理",
                    details={
                        "chapter": chapter,
                        "eligible_question_count": eligible_counts[chapter],
                        "band_counts": {
                            REVIEW_DIFFICULTY_BAND_VALUES[band]: counts[band]
                            for band in REVIEW_DIFFICULTY_BAND_VALUES
                        },
                    },
                )
            )
    return findings


def _final_review_v3_contract(
    rows: dict[str, list[dict[str, Any]]],
    headers_by_sheet: dict[str, list[str]],
) -> tuple[bool, list[Finding]]:
    ledger_headers = headers_by_sheet.get("资料台账", [])
    governance_headers = headers_by_sheet.get("题目治理", [])
    question_headers = headers_by_sheet.get("题库", [])
    marker_column_present = FINAL_REVIEW_V3_MARKER_COLUMN in ledger_headers
    band_header_present = "期末复习难度档" in governance_headers
    question_chapter_header_present = "章节" in question_headers
    canonical_rows = [
        record
        for record in rows.get("资料台账", [])
        if str(record.get("资料ID") or "").strip() == FINAL_REVIEW_V3_CANONICAL_SOURCE_ID
    ]
    canonical_marker = (
        str(canonical_rows[0].get(FINAL_REVIEW_V3_MARKER_COLUMN) or "").strip()
        if len(canonical_rows) == 1
        else ""
    )
    marker_is_exact = canonical_marker == FINAL_REVIEW_V3_MARKER
    v3_signal_present = marker_column_present or band_header_present
    if not v3_signal_present:
        return False, []
    if marker_is_exact and band_header_present and question_chapter_header_present:
        return True, []
    return (
        False,
        [
            Finding(
                "error",
                "final_review_v3_contract_incomplete",
                "期末复习 V3 必须同时具有规范资料台账版本标记和难度档列",
                details={
                    "canonical_source_id": FINAL_REVIEW_V3_CANONICAL_SOURCE_ID,
                    "canonical_marker": canonical_marker or None,
                    "expected_marker": FINAL_REVIEW_V3_MARKER,
                    "marker_column_present": marker_column_present,
                    "band_header_present": band_header_present,
                    "question_chapter_header_present": question_chapter_header_present,
                },
            )
        ],
    )


def validate_content_package(workbook_path: Path, assets_root: Path) -> ValidationReport:
    workbook_path = workbook_path.resolve()
    assets_root = assets_root.resolve()
    findings: list[Finding] = []

    if not workbook_path.is_file():
        raise FileNotFoundError(f"Workbook not found: {workbook_path}")
    if not assets_root.is_dir():
        raise FileNotFoundError(f"Assets directory not found: {assets_root}")

    workbook_hash = sha256_file(workbook_path)
    assets_hash, asset_file_count = sha256_asset_tree(assets_root)
    workbook = load_workbook(workbook_path, read_only=False, data_only=False)
    package_kind = _content_package_kind(workbook)
    wangdao_408 = package_kind == "wangdao_408"
    original_408 = package_kind in {"original_408_pilot", "original_408_full"}
    expected_sheets = _expected_sheets(package_kind=package_kind)

    rows: dict[str, list[dict[str, Any]]] = {}
    headers_by_sheet: dict[str, list[str]] = {}
    sheet_counts: dict[str, int] = {}
    for sheet, required_headers in expected_sheets.items():
        if sheet not in workbook.sheetnames:
            findings.append(Finding("error", "missing_sheet", f"缺少必需工作表: {sheet}", sheet))
            rows[sheet] = []
            headers_by_sheet[sheet] = []
            sheet_counts[sheet] = 0
            continue
        headers, records = _sheet_records(workbook[sheet])
        headers_by_sheet[sheet] = headers
        rows[sheet] = records
        sheet_counts[sheet] = len(records)
        for header in required_headers:
            if header not in headers:
                findings.append(
                    Finding(
                        "error",
                        "missing_header",
                        f"{sheet} 缺少必需列: {header}",
                        sheet,
                        details={"header": header},
                    )
                )

    reserved_v3_rows: dict[str, list[dict[str, Any]]] = {}
    reserved_v3_headers: dict[str, list[str]] = {}
    for sheet in ("资料台账", "题目治理", "题库"):
        if sheet in workbook.sheetnames:
            headers, records = _sheet_records(workbook[sheet])
            reserved_v3_headers[sheet] = headers
            reserved_v3_rows[sheet] = records

    final_review_v3, v3_contract_findings = _final_review_v3_contract(
        reserved_v3_rows,
        reserved_v3_headers,
    )
    findings.extend(v3_contract_findings)

    if any(finding.code in {"missing_sheet", "missing_header"} for finding in findings):
        early_gates = {
            "source_integrity": "blocked",
            "teacher_parameters": "unknown",
            "runtime_grading": "unknown",
            "retest_pool": "unknown",
        }
        if wangdao_408:
            early_gates.update(
                {
                    "wangdao_408_source_purity": "blocked",
                    "wangdao_408_structure": "blocked",
                    "wangdao_408_question_reconciliation": "blocked",
                }
            )
        if original_408:
            early_gates.update(
                {
                    "original_408_origin": "blocked",
                    "original_408_legacy_isolation": "unknown",
                    "original_408_true_exam_verification": "unknown",
                }
            )
        return ValidationReport(
            "blocked",
            str(workbook_path),
            str(assets_root),
            workbook_hash,
            assets_hash,
            {"sheet_counts": sheet_counts, "asset_file_count": asset_file_count},
            early_gates,
            findings,
        )

    findings.extend(_duplicate_findings(rows, package_kind=package_kind))
    reference_findings, referenced_assets = _referential_findings(rows, assets_root)
    findings.extend(reference_findings)
    findings.extend(_formula_findings(workbook))
    findings.extend(_release_gate_findings(rows, final_review_v3=final_review_v3))
    findings.extend(_formative_checkpoint_findings(rows))
    findings.extend(_reading_layer_findings(rows))
    wangdao_metrics: dict[str, int | bool | str] = {"wangdao_408_package": False}
    if wangdao_408:
        wangdao_findings, wangdao_metrics = _wangdao_408_findings(
            rows,
            assets_root=assets_root,
        )
        findings.extend(wangdao_findings)
    original_metrics: dict[str, int | bool | str] = {
        "original_408_pilot_package": False,
        "original_408_full_package": False,
    }
    if original_408:
        original_findings, original_metrics = _original_408_findings(
            rows,
            package_kind=package_kind,
        )
        findings.extend(original_findings)
    beginner_full_metrics: dict[str, int | bool] = {
        "beginner_full_path_package": False,
        "beginner_full_path_review_anchor_count": 0,
    }
    if package_kind == "beginner_full_path":
        beginner_findings, beginner_full_metrics = _beginner_full_path_findings(rows)
        findings.extend(beginner_findings)
        if final_review_v3:
            findings.extend(_final_review_difficulty_band_findings(rows))

    formal_knowledge_points = sum(
        1 for record in rows["知识点"] if "内容不发布" not in str(record.get("审核状态") or "")
    )
    metrics: dict[str, Any] = {
        "workbook_sheet_count": len(workbook.sheetnames),
        "sheet_counts": sheet_counts,
        "formal_knowledge_point_count": formal_knowledge_points,
        "asset_file_count": asset_file_count,
        "referenced_asset_count": len(referenced_assets),
        "formula_error_count": sum(item.code == "formula_error" for item in findings),
        "duplicate_id_count": sum(item.code == "duplicate_id" for item in findings),
        "orphan_reference_count": sum(item.code == "orphan_reference" for item in findings),
        "missing_asset_count": sum(item.code == "missing_asset" for item in findings),
        "runtime_grading_unsupported_default_question_count": next(
            (
                int(item.details["unsupported_default_question_count"])
                for item in findings
                if item.code == "runtime_grading_coverage_incomplete"
            ),
            0,
        ),
        "runtime_retest_pool_blocker_count": sum(
            item.code == "runtime_retest_pool_not_guaranteed" for item in findings
        ),
        "adaptive_retest_blueprint_count": sum(
            adaptive_retest_policy_enabled(str(record.get("重测组卷") or ""))
            for record in rows["阶段测试蓝图"]
        ),
        "adaptive_retest_minimum_question_count": (
            ADAPTIVE_RETEST_MIN_QUESTION_COUNT
            if any(
                adaptive_retest_policy_enabled(str(record.get("重测组卷") or ""))
                for record in rows["阶段测试蓝图"]
            )
            else 0
        ),
        "content_package_kind": package_kind,
        **beginner_full_metrics,
        **wangdao_metrics,
        **original_metrics,
    }

    has_errors = any(item.severity == "error" for item in findings)
    teacher_blocked = any(item.code == "teacher_parameters_unapproved" for item in findings)
    runtime_grading_blocked = any(
        item.code == "runtime_grading_coverage_incomplete" for item in findings
    )
    retest_blocked = any(item.code == "runtime_retest_pool_not_guaranteed" for item in findings)
    status: Literal["ready", "conditionally_ready", "blocked"]
    if has_errors or runtime_grading_blocked or retest_blocked:
        status = "blocked"
    elif teacher_blocked:
        status = "conditionally_ready"
    else:
        status = "ready"

    gates = {
        "source_integrity": "passed" if not has_errors else "blocked",
        "teacher_parameters": "blocked" if teacher_blocked else "passed",
        "runtime_grading": ("blocked" if runtime_grading_blocked else "passed"),
        "retest_pool": "blocked" if retest_blocked else "passed",
    }
    if wangdao_408:
        source_purity_blocked = any(
            item.code
            in {
                "wangdao_source_contract_mismatch",
                "wangdao_legacy_source_reachable",
            }
            for item in findings
        )
        structure_blocked = any(
            item.code.startswith("wangdao_block_")
            or item.code
            in {
                "wangdao_image_block_asset_invalid",
                "wangdao_replacement_ledger_empty",
                "wangdao_replacement_result_invalid",
                "wangdao_package_type_invalid",
                "wangdao_chapter_coverage_incomplete",
            }
            for item in findings
        )
        question_reconciliation_blocked = any(
            item.code.startswith("wangdao_question_") for item in findings
        )
        gates.update(
            {
                "wangdao_408_source_purity": ("blocked" if source_purity_blocked else "passed"),
                "wangdao_408_structure": ("blocked" if structure_blocked else "passed"),
                "wangdao_408_question_reconciliation": (
                    "blocked" if question_reconciliation_blocked else "passed"
                ),
            }
        )
    if original_408:
        origin_blocked = any(
            item.code
            in {
                "original_408_origin_contract_invalid",
                "original_408_id_namespace_invalid",
            }
            for item in findings
        )
        legacy_blocked = any(
            item.code
            in {
                "original_408_wangdao_reference_detected",
                "original_408_legacy_content_detected",
            }
            for item in findings
        )
        true_exam_blocked = any(
            item.code.startswith("original_408_true_exam_") for item in findings
        )
        gates.update(
            {
                "original_408_origin": ("blocked" if origin_blocked else "passed"),
                "original_408_legacy_isolation": ("blocked" if legacy_blocked else "passed"),
                "original_408_true_exam_verification": (
                    "blocked" if true_exam_blocked else "passed"
                ),
            }
        )
    return ValidationReport(
        status,
        str(workbook_path),
        str(assets_root),
        workbook_hash,
        assets_hash,
        metrics,
        gates,
        findings,
    )
