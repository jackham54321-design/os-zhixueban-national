from __future__ import annotations

import pytest
from sqlalchemy.orm.attributes import flag_modified
from test_qa_api import ScriptedGateway, _response

from os_agent_system.core.database import Database
from os_agent_system.modules.ai.gateway import ModelRequest
from os_agent_system.modules.content.governance import (
    GOVERNANCE_CHALLENGER_PURPOSE,
    GOVERNANCE_REPORT_KEY,
    GOVERNANCE_REVIEWER_PURPOSE,
    ContentGovernanceBlocked,
    govern_content_version,
)
from os_agent_system.modules.content.models import ContentVersion
from os_agent_system.modules.content.publisher import (
    ContentReleaseBlocked,
    publish_content_version,
)


def _staging_candidate(database: Database, seeded_ids: dict[str, str]) -> str:
    with database.session_factory.begin() as session:
        version = ContentVersion(
            label="governance-candidate",
            workbook_sha256="c" * 64,
            assets_sha256="d" * 64,
            source_workbook="/fixture/governance.xlsx",
            source_assets="/fixture/governance-assets",
            status="staging",
            validation_status="ready",
            validation_report={},
            teacher_approved=False,
        )
        session.add(version)
        session.flush()
        return version.id


def test_governance_cannot_rewrite_pending_teacher_published_version(database, seeded_ids):
    version_id = _staging_candidate(database, seeded_ids)
    gateway = ScriptedGateway([])
    with database.session_factory.begin() as session:
        version = session.get(ContentVersion, version_id)
        version.status = "published"
        session.flush()
        with pytest.raises(ContentGovernanceBlocked) as error:
            govern_content_version(session, version_id, gateway)
        assert error.value.code == "published_content_immutable"
        assert version.validation_report == {} and not version.teacher_approved
    assert gateway.requests == []


def test_automatic_governance_uses_dual_roles_and_does_not_approve_teachers(
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    version_id = _staging_candidate(database, seeded_ids)
    gateway = ScriptedGateway(
        [
            _response('{"verdict":"pass"}'),
            _response('{"verdict":"pass"}'),
        ]
    )
    with database.session_factory.begin() as session:
        report = govern_content_version(session, version_id, gateway)
        version = session.get(ContentVersion, version_id)
        assert version is not None
        assert version.teacher_approved is False
        stored = version.validation_report[GOVERNANCE_REPORT_KEY]

    assert report["status"] == "passed"
    assert report["teacher_approved"] is False
    assert stored["status"] == "passed"
    assert [request.purpose for request in gateway.requests] == [
        GOVERNANCE_REVIEWER_PURPOSE,
        GOVERNANCE_CHALLENGER_PURPOSE,
    ]
    assert all(isinstance(request, ModelRequest) for request in gateway.requests)
    assert gateway.requests[0].prompt_version != gateway.requests[1].prompt_version
    assert report["fallback_published_version_id"] == seeded_ids["content_version_id"]


def test_failed_governance_is_isolated_and_blocks_publish(
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    version_id = _staging_candidate(database, seeded_ids)
    gateway = ScriptedGateway(
        [
            _response('{"verdict":"pass"}'),
            _response('{"verdict":"fail"}'),
        ]
    )
    with database.session_factory.begin() as session:
        report = govern_content_version(session, version_id, gateway)
        version = session.get(ContentVersion, version_id)
        assert version is not None
        assert version.teacher_approved is False
        version.teacher_approved = True
        flag_modified(version, "validation_report")

    assert report["status"] == "failed"
    assert report["isolated_exceptions"]
    assert report["fallback_published_version_id"] == seeded_ids["content_version_id"]

    with database.session_factory.begin() as session, pytest.raises(
        ContentReleaseBlocked
    ) as blocked:
        publish_content_version(
            session,
            version_id,
            None,
            course_id=seeded_ids["course_id"],
        )
    assert any(
        item.code == "content_governance_failed" for item in blocked.value.blockers
    )


def test_absent_governance_report_does_not_add_a_publish_blocker(
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    with database.session_factory.begin() as session, pytest.raises(
        ContentReleaseBlocked
    ) as blocked:
        publish_content_version(
            session,
            seeded_ids["content_version_id"],
            None,
            course_id=seeded_ids["course_id"],
        )
    assert all(
        item.code != "content_governance_failed" for item in blocked.value.blockers
    )
