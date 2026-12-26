from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select
from test_qa_api import ScriptedGateway, _candidate, _post, _response

from os_agent_system.core.database import Database
from os_agent_system.modules.ai.models import AiInteraction
from os_agent_system.modules.content.models import (
    ContentReviewQaAuthorization,
    ContentVersion,
    CoursePathContentBinding,
    Role,
    User,
    UserRole,
)
from os_agent_system.modules.pilot.learning_access import WithdrawalCheckUnavailable
from os_agent_system.modules.pilot.models import PilotConsentEvent


@pytest.mark.parametrize("notice_only", [True, False])
def test_own_legacy_answers_remain_readable_in_notice_mode_without_new_consent(
    client, database, seeded_ids, notice_only
):
    gateway = ScriptedGateway([_response(_candidate(answer="保留的本地合成讲解"))])
    client.app.state.model_gateway = gateway
    posted = _post(client, seeded_ids)
    assert posted.status_code == 200
    with database.session_factory.begin() as session:
        session.execute(delete(PilotConsentEvent))
    client.app.state.settings.learning_notice_only = notice_only
    params = {**seeded_ids, "path_type": "beginner"}
    listed = client.get("/api/v1/learning/qa/memory", params=params)
    assert listed.status_code == (200 if notice_only else 403)
    if notice_only:
        identifier = listed.json()["items"][0]["interaction_id"]
        read = client.get("/api/v1/learning/qa/memory/" + identifier, params=params)
        assert read.status_code == 200
        assert read.json() == posted.json()
    assert len(gateway.requests) == 1
    with database.session_factory() as session:
        assert session.scalar(select(func.count(PilotConsentEvent.id))) == 0


@pytest.mark.parametrize("withdrawal_state", ["withdrawn", "unavailable"])
def test_notice_mode_saved_answers_keep_withdrawal_boundary(
    client, database, seeded_ids, monkeypatch, withdrawal_state
):
    client.app.state.settings.learning_notice_only = True
    if withdrawal_state == "unavailable":
        def unavailable(*_):
            raise WithdrawalCheckUnavailable("synthetic unavailable evidence")
        monkeypatch.setattr("os_agent_system.modules.qa.service.account_has_withdrawn", unavailable)
    else:
        with database.session_factory.begin() as session:
            actor = session.scalar(select(PilotConsentEvent.user_id))
            session.add(PilotConsentEvent(
                user_id=actor, consent_version="prior-policy", policy_sha256="a" * 64,
                decision="withdrawn", adult_confirmed=True, recorded_via="fixture",
            ))
    result = client.get(
        "/api/v1/learning/qa/memory", params={**seeded_ids, "path_type": "beginner"}
    )
    assert result.status_code == (503 if withdrawal_state == "unavailable" else 403)


def test_notice_mode_does_not_relax_an_inflight_answer_final_permission_check(
    client, database, seeded_ids
):
    sentinel = "不得返回或保存的合成答案"
    gateway = ScriptedGateway([_response(_candidate(answer=sentinel))])
    def expire_grant():
        with database.session_factory.begin() as session:
            session.execute(delete(PilotConsentEvent))
    gateway.on_generate = expire_grant
    client.app.state.model_gateway = gateway
    client.app.state.settings.learning_notice_only = True
    result = _post(client, seeded_ids)
    assert result.status_code == 403
    assert result.json()["detail"]["code"] == "pilot_consent_required"
    assert len(gateway.requests) == 1
    with database.session_factory() as session:
        for row in session.scalars(select(AiInteraction)):
            assert sentinel not in (row.output_text or "")
            assert sentinel not in str(row.structured_output or "")


def test_memory_full_answer_is_read_only_and_not_truncated(
    client: TestClient, database: Database, seeded_ids: dict[str, str],
) -> None:
    answer = "进程控制块保存进程管理信息。" * 30 + "完整回答的结尾。"
    gateway = ScriptedGateway([_response(_candidate(answer=answer))])
    client.app.state.model_gateway = gateway
    posted = _post(client, seeded_ids)
    assert posted.status_code == 200
    params = {**seeded_ids, "path_type": "beginner"}
    listed = client.get("/api/v1/learning/qa/memory", params=params)
    item = listed.json()["items"][0]
    assert len(item["assistant_preview"]) == 240
    url = "/api/v1/learning/qa/memory/" + item["interaction_id"]
    for _ in range(2):
        read = client.get(url, params=params)
        assert read.status_code == 200
        assert read.json() == posted.json()
        assert read.json()["answer"].endswith("完整回答的结尾。")
    assert len(gateway.requests) == 1
    with database.session_factory() as session:
        stored = session.get(AiInteraction, item["interaction_id"])
        assert stored is not None and stored.attempt_count == 1
        assert stored.structured_output == posted.json()
    deleted = client.delete(url, params=params)
    assert deleted.status_code == 204
    assert client.get(url, params=params).status_code == 404
    assert len(gateway.requests) == 1


def test_memory_filters_and_paginates_without_new_model_calls(
    client: TestClient, database: Database, seeded_ids: dict[str, str],
) -> None:
    gateway = ScriptedGateway([
        _response(_candidate(answer="进程控制块保存进程管理信息。")),
        _response(_candidate(answer="进程控制块也叫 PCB，用于保存管理信息。")),
    ])
    client.app.state.model_gateway = gateway
    assert _post(
        client, seeded_ids,
        request_id="qa:00000000-0000-4000-8000-000000000931",
    ).status_code == 200
    assert _post(
        client, seeded_ids, point_source_id="KP-01-002",
        request_id="qa:00000000-0000-4000-8000-000000000932",
    ).status_code == 200
    params = {
        "course_id": seeded_ids["course_id"],
        "content_version_id": seeded_ids["content_version_id"],
    }
    first_page = client.get("/api/v1/learning/qa/memory", params={**params, "limit": 1})
    assert first_page.status_code == 200
    assert len(first_page.json()["items"]) == 1
    assert first_page.json()["next_offset"] == 1
    second_page = client.get(
        "/api/v1/learning/qa/memory", params={**params, "limit": 1, "offset": 1}
    )
    assert second_page.status_code == 200
    assert len(second_page.json()["items"]) == 1
    assert second_page.json()["next_offset"] is None
    assert (
        first_page.json()["items"][0]["interaction_id"]
        != second_page.json()["items"][0]["interaction_id"]
    )

    by_point = client.get(
        "/api/v1/learning/qa/memory",
        params={**params, "point_source_id": "KP-01-002"},
    )
    assert by_point.status_code == 200
    assert [item["knowledge_point_source_id"] for item in by_point.json()["items"]] == ["KP-01-002"]
    by_keyword = client.get(
        "/api/v1/learning/qa/memory", params={**params, "keyword": "PCB"}
    )
    assert by_keyword.status_code == 200
    assert len(by_keyword.json()["items"]) == 1
    assert "PCB" in by_keyword.json()["items"][0]["assistant_preview"]
    assert len(gateway.requests) == 2


@pytest.mark.parametrize("changed_field", ["user_id", "path_type", "purpose", "processing_status"])
def test_full_memory_does_not_cross_owner_path_or_completion_scope(
    client: TestClient, database: Database, seeded_ids: dict[str, str], changed_field: str,
) -> None:
    gateway = ScriptedGateway([_response(_candidate())])
    client.app.state.model_gateway = gateway
    assert _post(client, seeded_ids).status_code == 200
    with database.session_factory.begin() as session:
        stored = session.scalar(select(AiInteraction))
        assert stored is not None
        interaction_id = stored.id
        if changed_field == "user_id":
            other = User(display_name="Other synthetic student")
            session.add(other)
            session.flush()
            stored.user_id = other.id
        else:
            setattr(stored, changed_field, {
                "path_type": "final_review", "purpose": "learning_record_qa",
                "processing_status": "retryable_failed",
            }[changed_field])
    response = client.get("/api/v1/learning/qa/memory/" + interaction_id, params=seeded_ids)
    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "qa_memory_not_found"
    assert len(gateway.requests) == 1


def test_qa_memory_lists_and_forgets_current_version_turns(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    gateway = ScriptedGateway(
        [
            _response(_candidate("answered")),
            _response(_candidate("answered")),
            _response(_candidate("answered")),
        ]
    )
    client.app.state.model_gateway = gateway
    first = _post(
        client,
        seeded_ids,
        request_id="qa:00000000-0000-4000-8000-000000000921",
    )
    second = _post(
        client,
        seeded_ids,
        point_source_id="KP-01-002",
        request_id="qa:00000000-0000-4000-8000-000000000922",
        previous_turns=[
            {
                "client_request_id": "qa:00000000-0000-4000-8000-000000000921",
                "question": "为什么操作系统需要进程控制块?",
            }
        ],
    )
    assert first.status_code == 200
    assert second.status_code == 200
    final_review = _post(
        client,
        seeded_ids,
        request_id="qa:00000000-0000-4000-8000-000000000924",
        path_type="final_review",
    )
    assert final_review.status_code == 200

    with database.session_factory() as session:
        stored = list(
            session.scalars(
                select(AiInteraction).where(
                    AiInteraction.client_request_id.in_(
                        (
                            "qa:00000000-0000-4000-8000-000000000921",
                            "qa:00000000-0000-4000-8000-000000000922",
                            "qa:00000000-0000-4000-8000-000000000924",
                        )
                    )
                )
            )
        )
    assert {interaction.course_id for interaction in stored} == {
        seeded_ids["course_id"]
    }
    assert {interaction.path_type for interaction in stored} == {
        "beginner",
        "final_review",
    }

    listed = client.get(
        "/api/v1/learning/qa/memory",
        params={
            "course_id": seeded_ids["course_id"],
            "content_version_id": seeded_ids["content_version_id"],
        },
    )
    assert listed.status_code == 200
    items = listed.json()["items"]
    assert {item["client_request_id"] for item in items} >= {
        "qa:00000000-0000-4000-8000-000000000921",
        "qa:00000000-0000-4000-8000-000000000922",
    }
    assert "qa:00000000-0000-4000-8000-000000000924" not in {
        item["client_request_id"] for item in items
    }
    final_items = client.get(
        "/api/v1/learning/qa/memory",
        params={
            "course_id": seeded_ids["course_id"],
            "content_version_id": seeded_ids["content_version_id"],
            "path_type": "final_review",
        },
    )
    assert final_items.status_code == 200
    assert {
        item["client_request_id"] for item in final_items.json()["items"]
    } == {"qa:00000000-0000-4000-8000-000000000924"}
    final_id = final_items.json()["items"][0]["interaction_id"]
    wrong_path_forget = client.delete(
        f"/api/v1/learning/qa/memory/{final_id}",
        params={
            "course_id": seeded_ids["course_id"],
            "content_version_id": seeded_ids["content_version_id"],
            "path_type": "beginner",
        },
    )
    assert wrong_path_forget.status_code == 404
    kp_memory_item = next(
        item
        for item in items
        if item["client_request_id"] == "qa:00000000-0000-4000-8000-000000000922"
    )
    assert kp_memory_item["knowledge_point_title"] == "KP-01-002"
    forgotten_id = next(
        item["interaction_id"]
        for item in items
        if item["client_request_id"] == "qa:00000000-0000-4000-8000-000000000921"
    )
    deleted = client.delete(
        f"/api/v1/learning/qa/memory/{forgotten_id}",
        params={
            "course_id": seeded_ids["course_id"],
            "content_version_id": seeded_ids["content_version_id"],
        },
    )
    assert deleted.status_code == 204
    remaining = client.get(
        "/api/v1/learning/qa/memory",
        params={
            "course_id": seeded_ids["course_id"],
            "content_version_id": seeded_ids["content_version_id"],
        },
    )
    assert forgotten_id not in {
        item["interaction_id"] for item in remaining.json()["items"]
    }
    blocked = _post(
        client,
        seeded_ids,
        point_source_id="KP-01-002",
        request_id="qa:00000000-0000-4000-8000-000000000923",
        previous_turns=[
            {
                "client_request_id": "qa:00000000-0000-4000-8000-000000000921",
                "question": "为什么操作系统需要进程控制块?",
            }
        ],
    )
    assert blocked.status_code == 422
    assert blocked.json()["detail"]["code"] == "qa_context_invalid"
    with database.session_factory() as session:
        interaction = session.scalar(
            select(AiInteraction).where(AiInteraction.id == forgotten_id)
        )
        assert interaction is not None
        assert interaction.processing_status == "forgotten"


@pytest.mark.parametrize("state", ["retired", "revoked", "expired", "preview"])
def test_forget_memory_fails_closed_when_generation_authority_changes(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
    state: str,
) -> None:
    gateway = ScriptedGateway([_response(_candidate("answered"))])
    client.app.state.model_gateway = gateway
    created = _post(
        client,
        seeded_ids,
        request_id="qa:00000000-0000-4000-8000-000000000925",
    )
    assert created.status_code == 200
    with database.session_factory.begin() as session:
        interaction = session.scalar(select(AiInteraction))
        binding = session.scalar(
            select(CoursePathContentBinding).where(
                CoursePathContentBinding.course_id == seeded_ids["course_id"],
                CoursePathContentBinding.path_type == "course_current",
                CoursePathContentBinding.status == "active",
            )
        )
        assert interaction is not None and binding is not None
        interaction_id = interaction.id
        binding.status = "retired"
        if state != "retired":
            version = ContentVersion(
                label=f"qa-memory-{state}",
                workbook_sha256="e" * 64,
                assets_sha256="f" * 64,
                source_workbook=f"/fixture/{state}.xlsx",
                source_assets=f"/fixture/{state}-assets",
                status="staging",
                validation_status="ready",
                validation_report={},
                teacher_approved=False,
            )
            session.add(version)
            session.flush()
            draft_binding = CoursePathContentBinding(
                course_id=seeded_ids["course_id"],
                path_type="course_current",
                content_version_id=version.id,
                status="draft",
            )
            session.add(draft_binding)
            session.flush()
            if state in {"revoked", "expired"}:
                session.add(
                    ContentReviewQaAuthorization(
                        user_id=interaction.user_id,
                        course_id=seeded_ids["course_id"],
                        course_path_binding_id=draft_binding.id,
                        content_version_id=version.id,
                        intended_delta_sha256="a" * 64,
                        expires_at=datetime.now(UTC)
                        + timedelta(days=-1 if state == "expired" else 1),
                        status="active" if state == "expired" else "revoked",
                    )
                )
            else:
                role = Role(code="content_previewer", name="预览者")
                session.add(role)
                session.flush()
                session.add(
                    UserRole(
                        user_id=interaction.user_id,
                        role_id=role.id,
                        scope_type="content_version",
                        scope_id=version.id,
                    )
                )

    response = client.delete(
        f"/api/v1/learning/qa/memory/{interaction_id}",
        params={
            "course_id": seeded_ids["course_id"],
            "content_version_id": seeded_ids["content_version_id"],
        },
    )

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == (
        "teacher_review_read_only" if state == "preview" else "content_generation_changed"
    )
    with database.session_factory() as session:
        interaction = session.get(AiInteraction, interaction_id)
        assert interaction is not None
        assert interaction.processing_status == "completed"
