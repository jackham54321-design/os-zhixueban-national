from __future__ import annotations

import hashlib
import hmac
import json

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from os_agent_system.core.database import Database
from os_agent_system.modules.ai.models import AiCitation, AiInteraction
from os_agent_system.modules.content.models import User


def _fixture_user_id(database: Database) -> str:
    with database.session_factory() as session:
        user_id = session.scalar(select(User.id).order_by(User.created_at))
    assert user_id is not None
    return user_id


def _qa_interaction(
    *,
    user_id: str,
    content_version_id: str,
    client_request_id: str,
    request_fingerprint: str = "f" * 64,
) -> AiInteraction:
    return AiInteraction(
        user_id=user_id,
        session_id=None,
        content_version_id=content_version_id,
        purpose="knowledge_point_qa",
        provider="qwen",
        model_name="fixture-model",
        prompt_version="qa-answer-v1",
        input_hash="i" * 64,
        output_text=None,
        structured_output={
            "result_type": "answered",
            "answer": "进程是程序的一次执行过程。",
        },
        no_hit=False,
        review_status="not_required",
        client_request_id=client_request_id,
        request_fingerprint=request_fingerprint,
        knowledge_point_source_id="KP-01-001",
        processing_status="completed",
        result_type="answered",
    )


def test_same_user_cannot_reuse_client_request_id(
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    user_id = _fixture_user_id(database)
    request_id = "qa:00000000-0000-4000-8000-000000000001"

    with database.session_factory.begin() as session:
        session.add(
            _qa_interaction(
                user_id=user_id,
                content_version_id=seeded_ids["content_version_id"],
                client_request_id=request_id,
            )
        )

    with pytest.raises(IntegrityError), database.session_factory.begin() as session:
        session.add(
            _qa_interaction(
                user_id=user_id,
                content_version_id=seeded_ids["content_version_id"],
                client_request_id=request_id,
            )
        )


def test_different_users_may_reuse_client_request_id(
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    first_user_id = _fixture_user_id(database)
    request_id = "qa:00000000-0000-4000-8000-000000000002"

    with database.session_factory.begin() as session:
        second_user = User(display_name="另一名测试学生")
        session.add(second_user)
        session.flush()
        second_user_id = second_user.id
        session.add_all(
            [
                _qa_interaction(
                    user_id=first_user_id,
                    content_version_id=seeded_ids["content_version_id"],
                    client_request_id=request_id,
                ),
                _qa_interaction(
                    user_id=second_user_id,
                    content_version_id=seeded_ids["content_version_id"],
                    client_request_id=request_id,
                ),
            ]
        )

    with database.session_factory() as session:
        count = session.scalar(
            select(func.count(AiInteraction.id)).where(
                AiInteraction.client_request_id == request_id
            )
        )
    assert count == 2


def test_attempt_count_defaults_to_zero_and_changes_explicitly(
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    user_id = _fixture_user_id(database)
    with database.session_factory.begin() as session:
        interaction = _qa_interaction(
            user_id=user_id,
            content_version_id=seeded_ids["content_version_id"],
            client_request_id="qa:00000000-0000-4000-8000-000000000003",
        )
        session.add(interaction)
        session.flush()
        interaction_id = interaction.id
        assert interaction.attempt_count == 0
        assert interaction.provider_request_ids == []

    with database.session_factory.begin() as session:
        saved = session.get(AiInteraction, interaction_id)
        assert saved is not None
        saved.attempt_count += 1

    with database.session_factory() as session:
        saved = session.get(AiInteraction, interaction_id)
        assert saved is not None
        assert saved.attempt_count == 1


def test_same_evidence_is_cited_once_per_interaction(
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    user_id = _fixture_user_id(database)
    with database.session_factory.begin() as session:
        interaction = _qa_interaction(
            user_id=user_id,
            content_version_id=seeded_ids["content_version_id"],
            client_request_id="qa:00000000-0000-4000-8000-000000000004",
        )
        session.add(interaction)
        session.flush()
        interaction_id = interaction.id
        session.add(
            AiCitation(
                interaction_id=interaction_id,
                source_type="layered_content",
                source_id="LC-01-001",
                evidence_id="E01",
                label="课程语言",
            )
        )

    with pytest.raises(IntegrityError), database.session_factory.begin() as session:
        session.add(
            AiCitation(
                interaction_id=interaction_id,
                source_type="layered_content",
                source_id="LC-01-001",
                evidence_id="E01",
                label="重复引用",
            )
        )


def test_legacy_grading_interaction_remains_insertable(
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    user_id = _fixture_user_id(database)
    with database.session_factory.begin() as session:
        interaction = AiInteraction(
            user_id=user_id,
            session_id=None,
            content_version_id=seeded_ids["content_version_id"],
            purpose="short_answer_grading",
            provider="qwen",
            model_name="fixture-model",
            prompt_version="rubric-grading-v1",
            input_hash="g" * 64,
            output_text=None,
            structured_output={"score": 2.0},
        )
        session.add(interaction)
        session.flush()
        interaction_id = interaction.id

    with database.session_factory() as session:
        saved = session.get(AiInteraction, interaction_id)
        assert saved is not None
        assert saved.client_request_id is None
        assert saved.request_fingerprint is None
        assert saved.processing_status is None
        assert saved.attempt_count == 0
        assert saved.provider_request_ids == []


def test_qa_record_stores_question_fingerprint_not_raw_question(
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    question = "只用于验证且不应进入数据库的问题原文-7e64419f"
    fingerprint = hmac.new(
        b"fixture-question-fingerprint-key",
        question.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    user_id = _fixture_user_id(database)

    with database.session_factory.begin() as session:
        interaction = _qa_interaction(
            user_id=user_id,
            content_version_id=seeded_ids["content_version_id"],
            client_request_id="qa:00000000-0000-4000-8000-000000000005",
            request_fingerprint=fingerprint,
        )
        session.add(interaction)
        session.flush()
        interaction_id = interaction.id

    with database.session_factory() as session:
        saved = session.get(AiInteraction, interaction_id)
        assert saved is not None
        stored_values = {
            column.name: getattr(saved, column.name)
            for column in AiInteraction.__table__.columns
        }

    assert "question_text" not in AiInteraction.__table__.columns
    assert saved.request_fingerprint == fingerprint
    assert question not in json.dumps(stored_values, ensure_ascii=False, default=str)
