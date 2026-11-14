"""Source correction for the two papers the owner confirmed were Internet references.

Stored questions and historical V2/V3 evidence remain immutable. New final-review
access is quarantined if the shared version still contains either paper.
"""

from __future__ import annotations

from collections.abc import Mapping

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from os_agent_system.modules.content.models import Question

NETWORK_PAPER_NAMES = (
    "2022_年上海海洋大学计算机科学与技术专业_操作系统_科目期末试卷.md",
    "2023年上海海洋大学计算机科学与技术专业_操作系统_科目期末试卷B_有答案_1.md",
)
NETWORK_REFERENCE_SOURCE_TYPE = "网络参考题（非本校真题）"  # noqa: RUF001


def corrected_school_source_type(source_type: str, raw_data: Mapping[str, object]) -> str:
    reference = str(raw_data.get("来源文件") or "")
    if any(filename in reference for filename in NETWORK_PAPER_NAMES):
        return NETWORK_REFERENCE_SOURCE_TYPE
    return source_type


def school_final_pool_quarantined(db: Session, content_version_id: str) -> bool:
    """Do not reactivate a mixed old pool merely by changing its display label.

    This is limited to the identified original files. It is not a claim that a
    different file is genuine school material; the independent bank validates
    its own exact source registry separately.
    """
    reference = Question.raw_data["来源文件"].as_string()
    return (
        db.scalar(
            select(Question.id)
            .where(
                Question.content_version_id == content_version_id,
                or_(*(reference.contains(name, autoescape=True) for name in NETWORK_PAPER_NAMES)),
            )
            .limit(1)
        )
        is not None
    )
