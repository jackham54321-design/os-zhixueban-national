"""allow audit-only assets and correct staging source keys

Revision ID: d95b71fa3418
Revises: c16bb87a615c
Create Date: 2026-07-29
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d95b71fa3418"
down_revision: str | None = "c16bb87a615c"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("content_assets") as batch:
        batch.alter_column(
            "primary_relative_path",
            existing_type=sa.Text(),
            nullable=True,
        )
        batch.alter_column(
            "hash_manifest",
            existing_type=sa.Text(),
            nullable=True,
        )

    if op.get_bind().dialect.name == "postgresql":
        op.execute(
            "UPDATE content_assets SET primary_relative_path = NULL "
            "WHERE primary_relative_path = ''"
        )
        op.execute(
            "UPDATE content_assets SET hash_manifest = NULL WHERE hash_manifest = ''"
        )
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
        }
        for sheet_name, primary_key in primary_keys.items():
            op.execute(
                sa.text(
                    "UPDATE content_staging_rows "
                    "SET source_key = payload ->> :primary_key "
                    "WHERE sheet_name = :sheet_name "
                    "AND payload ->> :primary_key IS NOT NULL"
                ).bindparams(primary_key=primary_key, sheet_name=sheet_name)
            )


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute(
            "UPDATE content_assets SET primary_relative_path = '' "
            "WHERE primary_relative_path IS NULL"
        )
        op.execute(
            "UPDATE content_assets SET hash_manifest = '' WHERE hash_manifest IS NULL"
        )
    with op.batch_alter_table("content_assets") as batch:
        batch.alter_column(
            "primary_relative_path",
            existing_type=sa.Text(),
            nullable=False,
        )
        batch.alter_column(
            "hash_manifest",
            existing_type=sa.Text(),
            nullable=False,
        )

