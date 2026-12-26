from __future__ import annotations

from types import SimpleNamespace

import pytest

from os_agent_system.modules.release import cli as release_cli
from os_agent_system.modules.release.cli import build_parser


def test_release_cli_requires_course_scope_for_each_pointer_operation() -> None:
    parser = build_parser()

    with pytest.raises(SystemExit):
        parser.parse_args(
            [
                "check",
                "--content-version-id",
                "content-version-id",
                "--authorization",
                "/secure/release.json",
            ]
        )
    with pytest.raises(SystemExit):
        parser.parse_args(
            [
                "inherit-mastery",
                "--course-id",
                "course-id",
                "--source-content-version-id",
                "source-content-version-id",
                "--target-content-version-id",
                "target-content-version-id",
                "--actor-id",
                "release-actor-id",
            ]
        )
    with pytest.raises(SystemExit):
        parser.parse_args(
            [
                "publish",
                "--content-version-id",
                "content-version-id",
                "--authorization",
                "/secure/release.json",
            ]
        )
    with pytest.raises(SystemExit):
        parser.parse_args(
            [
                "rollback",
                "--target-content-version-id",
                "previous-content-version-id",
                "--actor-id",
                "release-actor-id",
                "--reason",
                "a sufficiently detailed rollback reason",
            ]
        )


def test_release_cli_exposes_explicit_course_and_rollback_target_ids() -> None:
    parser = build_parser()

    check = parser.parse_args(
        [
            "check",
            "--course-id",
            "course-id",
            "--content-version-id",
            "content-version-id",
            "--authorization",
            "/secure/release.json",
        ]
    )
    rollback = parser.parse_args(
        [
            "rollback",
            "--course-id",
            "course-id",
            "--target-content-version-id",
            "previous-content-version-id",
            "--actor-id",
            "release-actor-id",
            "--reason",
            "a sufficiently detailed rollback reason",
        ]
    )
    inheritance = parser.parse_args(
        [
            "inherit-mastery",
            "--course-id",
            "course-id",
            "--source-content-version-id",
            "source-content-version-id",
            "--target-content-version-id",
            "target-content-version-id",
            "--actor-id",
            "release-actor-id",
            "--rule-version",
            "mastery-inheritance-v1",
        ]
    )
    path_publish = parser.parse_args(
        [
            "publish-path",
            "--course-id",
            "course-id",
            "--path-type",
            "exam_408",
            "--content-version-id",
            "content-version-id",
            "--authorization",
            "/secure/release.json",
        ]
    )
    path_disable = parser.parse_args(
        [
            "disable-path",
            "--course-id",
            "course-id",
            "--path-type",
            "exam_408",
            "--reason",
            "disable failed first release safely",
            "--authorization",
            "/secure/disable.json",
        ]
    )

    assert check.course_id == "course-id"
    assert rollback.course_id == "course-id"
    assert rollback.target_content_version_id == "previous-content-version-id"
    assert inheritance.source_content_version_id == "source-content-version-id"
    assert inheritance.target_content_version_id == "target-content-version-id"
    assert inheritance.rule_version == "mastery-inheritance-v1"
    assert path_publish.path_type == "exam_408"
    assert path_disable.path_type == "exam_408"
    assert path_disable.reason == "disable failed first release safely"


def test_release_cli_rejects_nonproduction_environment_before_database_access(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(
        release_cli,
        "get_settings",
        lambda: SimpleNamespace(environment="test"),
    )
    monkeypatch.setattr(
        release_cli.sys,
        "argv",
        [
            "os-agent-release",
            "check-path",
            "--course-id",
            "course-id",
            "--path-type",
            "exam_408",
            "--content-version-id",
            "content-version-id",
            "--authorization",
            "/secure/release.json",
        ],
    )

    with pytest.raises(SystemExit) as exited:
        release_cli.main()

    assert exited.value.code == 2
    assert "release_environment_invalid" in capsys.readouterr().out
