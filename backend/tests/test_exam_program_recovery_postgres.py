from __future__ import annotations

import hashlib
import json
import os
import shlex
import subprocess
import sys
import zipfile
from datetime import UTC, datetime, timedelta
from pathlib import Path, PurePosixPath

from conftest import FIXTURE_CONSENT_POLICY_SHA256, FIXTURE_PEPPER
from scripts.original_408 import package_eighteen_year_candidate as packager
from sqlalchemy import select
from test_exam_training_postgres_integration import (
    ROOT,
    _legacy_hashes,
    _submit,
)
from test_exam_training_postgres_integration import (
    actors as actors_fixture,
)
from test_exam_training_postgres_integration import (
    pg as pg_fixture,
)

from os_agent_system.core.config import EXPECTED_ALEMBIC_REVISION
from os_agent_system.core.security import digest_access_token
from os_agent_system.modules.identity.models import AccessToken
from os_agent_system.modules.learning.exam_training_models import ExamPracticeSubmission

pg = pg_fixture
actors = actors_fixture
WORKER = ROOT / "scripts/original_408/archive_recovery_worker.py"
BANK = ROOT / "outputs/20261002-408-eighteen-year-bank"
FIXTURE_TOKEN = "program-recovery-public-synthetic-token"


def _extract(version: str, destination: Path, *, bank: Path = BANK) -> dict:
    manifest = json.loads((bank / f"release-candidate-manifest-{version}.json").read_text())
    archive_path = bank / manifest["archive"]
    assert hashlib.sha256(archive_path.read_bytes()).hexdigest() == manifest["archive_sha256"]
    expected = {item["path"]: item["sha256"] for item in manifest["files"]}
    destination.mkdir(mode=0o700)
    with zipfile.ZipFile(archive_path) as archive:
        names = archive.namelist()
        assert len(names) == len(set(names)) and set(names) == set(expected)
        for item in archive.infolist():
            path = PurePosixPath(item.filename)
            assert not path.is_absolute() and ".." not in path.parts
            assert (item.external_attr >> 16) & 0o170000 != 0o120000
            data = archive.read(item)
            assert hashlib.sha256(data).hexdigest() == expected[item.filename]
            if not item.filename.startswith(("backend/src/", "web/dist/")):
                continue
            target = destination / item.filename
            target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            target.write_bytes(data)
    return manifest


def _worker(
    actors: dict,
    source: Path,
    requests: list[dict],
    *,
    token: str = FIXTURE_TOKEN,
    rate_limit: int = 60,
    installed: bool = True,
    inject_overview_failure: bool = False,
) -> dict:
    runtime = actors["pg"]["runtime"]
    socket = str(runtime.engine.url.query["host"])
    payload = {
        "source": str(source),
        "socket": socket,
        "database_url": runtime.engine.url.render_as_string(),
        "fixture_pepper": FIXTURE_PEPPER,
        "fixture_token": token,
        "rate_limit": rate_limit,
        "policy_sha256": FIXTURE_CONSENT_POLICY_SHA256,
        "requests": requests,
        "installed": bool(installed and os.environ.get("OS_AGENT_EXAM_INSTALLED_WHEEL")),
        "profile": os.environ.get("OS_AGENT_EXAM_PROFILE", "darwin-local"),
        "inject_overview_failure": inject_overview_failure,
    }
    env = {k: v for k, v in os.environ.items() if not k.startswith(("OS_AGENT_", "PG", "PYTHON"))}
    env["PGPASSFILE"] = str(Path(socket).parent / "pgpass")
    result = subprocess.run(
        [os.environ.get("OS_AGENT_EXAM_WORKER_PYTHON", sys.executable), "-I", str(WORKER)],
        input=json.dumps(payload),
        text=True,
        capture_output=True,
        cwd=source,
        env=env,
        timeout=40,
    )
    output = json.loads(result.stdout)
    output["returncode"] = result.returncode
    return output


def _current_candidate(destination: Path) -> dict:
    wheel = os.environ.get("OS_AGENT_EXAM_INSTALLED_WHEEL")
    if wheel:
        manifest = _extract("v7", destination)
        package = destination / "backend/src/os_agent_system"
        package.rename(destination / "uninstalled-source-retained")
        env = {
            k: v
            for k, v in os.environ.items()
            if not k.startswith(("OS_AGENT_", "PG", "PYTHON", "UV_", "PIP_"))
        }
        installer = (
            [
                os.environ["OS_AGENT_EXAM_WORKER_PYTHON"],
                "-m",
                "pip",
                "--isolated",
                "--disable-pip-version-check",
                "install",
            ]
            if os.environ.get("OS_AGENT_EXAM_PROFILE") == "linux-isolated"
            else [
                "uv",
                "pip",
                "install",
                "--no-config",
                "--offline",
                "--no-index",
                "--no-deps",
                "--python",
                os.environ["OS_AGENT_EXAM_WORKER_PYTHON"],
            ]
        )
        if os.environ.get("OS_AGENT_EXAM_PROFILE") == "linux-isolated":
            installer += ["--no-index", "--no-deps"]
            env["PIP_CONFIG_FILE"] = "/dev/null"
        install = subprocess.run(
            [
                *installer,
                "--target",
                str(destination / "backend/src"),
                wheel,
            ],
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
            umask=0o022,
        )
        assert install.returncode == 0
        for item in manifest["files"]:
            if item["path"].startswith(("backend/src/", "web/dist/")):
                assert (
                    hashlib.sha256((destination / item["path"]).read_bytes()).hexdigest()
                    == item["sha256"]
                )
        return {
            item["path"]: item["sha256"]
            for item in manifest["files"]
            if item["path"].startswith(("backend/src/", "web/dist/"))
        }
    bank = (
        ROOT / "outputs/20261008-audit-fixes"
        / f"program-recovery-{destination.parent.parent.name}"
    )
    if not bank.exists():
        bank.mkdir(mode=0o700)
        packager.package("v7", output=bank, course=packager.OUTPUT / "course")
    manifest = _extract("v7", destination, bank=bank)
    return {
        item["path"]: item["sha256"]
        for item in manifest["files"]
        if item["path"].startswith(("backend/src/", "web/dist/"))
    }


def _fallback_candidate(destination: Path) -> None:
    bank = ROOT / "outputs/20261004-408-linux-acceptance"
    manifest = json.loads((bank / "baseline-manifest.json").read_text())
    expected = {f["path"]: f["sha256"] for f in manifest["files"]}
    raw = (bank / "production-baseline.zip").read_bytes()
    assert hashlib.sha256(raw).hexdigest() == manifest["baseline_archive_sha256"]
    destination.mkdir(mode=0o700)
    with zipfile.ZipFile(bank / "production-baseline.zip") as archive:
        assert len(archive.namelist()) == len(expected) and set(archive.namelist()) == set(expected)
        for name in archive.namelist():
            path = PurePosixPath(name)
            assert not path.is_absolute() and ".." not in path.parts
            data = archive.read(name)
            assert hashlib.sha256(data).hexdigest() == expected[name]
            target = destination / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
    config = destination / "backend/src/os_agent_system/core/config.py"
    text = config.read_text()
    before = 'EXPECTED_ALEMBIC_REVISION = "c9d4e8a1f2b3"'
    assert text.count(before) == 1
    config.write_text(text.replace(before, 'EXPECTED_ALEMBIC_REVISION = "c9d4e8a1f2b4"'))
    wheel = Path(os.environ["OS_AGENT_EXAM_FALLBACK_WHEEL"])
    build = json.loads((bank / "fallback-build.json").read_text())
    assert hashlib.sha256(wheel.read_bytes()).hexdigest() == build["wheel_sha256"]
    with zipfile.ZipFile(wheel) as archive:
        members = [n for n in archive.namelist() if n.startswith("os_agent_system/")]
        assert len(members) == 106
        for name in members:
            assert archive.read(name) == (destination / "backend/src" / name).read_bytes()
    (destination / "backend/src/os_agent_system").rename(destination / "baseline-source-retained")
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("OS_AGENT_", "PG", "PYTHON", "PIP_", "UV_"))
    }
    env["PIP_CONFIG_FILE"] = "/dev/null"
    installer = (
        [
            os.environ["OS_AGENT_EXAM_WORKER_PYTHON"],
            "-m",
            "pip",
            "--isolated",
            "--disable-pip-version-check",
            "install",
            "--no-index",
            "--no-deps",
        ]
        if os.environ.get("OS_AGENT_EXAM_PROFILE") == "linux-isolated"
        else [
            "uv",
            "pip",
            "install",
            "--no-config",
            "--offline",
            "--no-index",
            "--no-deps",
            "--python",
            os.environ["OS_AGENT_EXAM_WORKER_PYTHON"],
        ]
    )
    install = subprocess.run(
        [
            *installer,
            "--target",
            str(destination / "backend/src"),
            str(wheel),
        ],
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
        umask=0o022,
    )
    assert install.returncode == 0


def _snapshots(actors: dict) -> dict:
    with actors["pg"]["admin"].session_factory() as db:
        rows = db.scalars(
            select(ExamPracticeSubmission).where(
                ExamPracticeSubmission.user_id == actors["principal"].user_id
            )
        ).all()
        return {
            r.id: hashlib.sha256(
                json.dumps(
                    {
                        "answers": r.answers_snapshot,
                        "results": r.result_snapshot,
                        "self_reviews": r.self_reviews,
                        "reference_viewed": r.reference_viewed,
                        "fingerprint": r.fingerprint,
                    },
                    sort_keys=True,
                ).encode()
            ).hexdigest()
            for r in rows
        }


def test_real_candidate_process_failure_restore_keeps_schema_and_new_answers(actors: dict) -> None:
    socket = Path(actors["pg"]["runtime"].engine.url.query["host"])
    directory = socket.parent / "program-recovery"
    directory.mkdir(mode=0o700)
    active = directory / "active"
    fallback = directory / "fallback"
    old = directory / "old-v6"
    v6 = _extract("v6", old)
    current = _current_candidate(active)
    assert _current_candidate(fallback) == current
    with actors["pg"]["admin"].session_factory.begin() as db:
        db.get(AccessToken, actors["principal"].access_token_id).token_digest = digest_access_token(
            FIXTURE_TOKEN, FIXTURE_PEPPER
        )
    attempt, submitted = _submit(actors)
    source_id = attempt.questions[0].source_id
    before = _snapshots(actors)
    path = f"/api/v1/learning/exam-408/practice-attempts/{attempt.id}"
    requests = [{"method": "GET", "path": path}]
    old_failure = _worker(actors, old, requests, installed=False)
    if EXPECTED_ALEMBIC_REVISION == "c9d4e8a1f2b4":
        assert old_failure == {
            "status": "failed", "category": "OperationalError",
            "sqlstate": "57014", "returncode": 3,
        }, old_failure
    else:
        # The old b4 artifact must refuse the newer schema before API access.
        assert old_failure == {
            "status": "failed", "category": "AssertionError",
            "sqlstate": None, "returncode": 3,
        }, old_failure
    assert _snapshots(actors) == before
    first = _worker(actors, active, requests)
    assert first["returncode"] == 0 and first["responses"][0]["status_code"] == 200, first
    assert first["runtime_resources_loaded"]
    assert first["responses"][0]["submission_ids"] == [submitted["submission_id"]]

    # Retain the damaged copy; neither the archives nor the database are rolled back.
    main = active / "backend/src/os_agent_system/main.py"
    main.rename(main.with_suffix(".py.retained"))
    failed = _worker(actors, active, requests)
    assert failed == {
        "status": "failed",
        "category": "ImportError",
        "sqlstate": None,
        "returncode": 3,
    }, failed
    assert _snapshots(actors) == before
    active.rename(directory / "damaged-retained")
    fallback.rename(active)
    recovered = _worker(
        actors,
        active,
        [
            *requests,
            {
                "method": "PUT",
                "path": f"{path}/answers/{source_id}/draft",
                "json": {"expected_revision": 1, "response": {"1": "恢复后继续复盘"}},
            },
            {
                "method": "POST",
                "path": path + "/submit",
                "json": {"expected_revision": 2},
                "headers": {"Idempotency-Key": "recovery-submit"},
            },
        ],
    )
    assert recovered["returncode"] == 0, recovered
    assert [r["status_code"] for r in recovered["responses"]] == [200, 200, 200], recovered
    assert recovered["responses"][0]["submission_ids"] == [submitted["submission_id"]]
    after_recovery = _snapshots(actors)
    assert len(after_recovery) == 2
    assert all(after_recovery[k] == v for k, v in before.items())
    active.rename(directory / "fallback-retained")
    assert _current_candidate(active) == current
    forward = _worker(actors, active, requests)
    assert forward["returncode"] == 0 and forward["responses"][0]["status_code"] == 200, forward
    assert set(forward["responses"][0]["submission_ids"]) == set(after_recovery)
    assert _snapshots(actors) == after_recovery
    functional = []
    if os.environ.get("OS_AGENT_EXAM_FALLBACK_WHEEL"):
        from os_agent_system.modules.content.models import Course, Enrollment, Role, User, UserRole
        from os_agent_system.modules.pilot.models import PilotConsentEvent

        legacy_token = "functional-recovery-public-legacy-fixture-token"
        with actors["pg"]["admin"].session_factory.begin() as db:
            legacy_user = db.scalar(
                select(User).where(User.display_name == "Synthetic pre-b4 history")
            )
            legacy_course = db.scalar(select(Course).where(Course.code == "PG-LEGACY"))
            student_role = db.scalar(select(Role).where(Role.code == "student"))
            legacy_course_id = legacy_course.id
            db.add_all(
                [
                    AccessToken(
                        user_id=legacy_user.id,
                        label="functional-fixture",
                        token_digest=digest_access_token(legacy_token, FIXTURE_PEPPER),
                        expires_at=datetime.now(UTC) + timedelta(hours=1),
                    ),
                    UserRole(
                        user_id=legacy_user.id,
                        role_id=student_role.id,
                        scope_type="course",
                        scope_id=legacy_course_id,
                    ),
                    Enrollment(user_id=legacy_user.id, course_id=legacy_course_id),
                    PilotConsentEvent(
                        user_id=legacy_user.id,
                        consent_version="pilot-consent-v1",
                        policy_sha256=FIXTURE_CONSENT_POLICY_SHA256,
                        decision="granted",
                        adult_confirmed=True,
                    ),
                ]
            )
        overview_requests = [
            {"method": "GET", "path": "/api/v1/learning/history?course_id=" + legacy_course_id}
        ]
        functional_failure = _worker(
            actors, active, overview_requests, token=legacy_token, inject_overview_failure=True
        )
        assert functional_failure["responses"][0]["status_code"] == 503
        conservative = directory / "conservative-b4"
        _fallback_candidate(conservative)
        recovered_overview = _worker(actors, conservative, overview_requests, token=legacy_token)
        assert recovered_overview["returncode"] == 0, recovered_overview
        assert recovered_overview["responses"][0]["status_code"] == 200, recovered_overview
        assert recovered_overview["responses"][0]["response_keys"] != ["detail"], recovered_overview
        assert recovered_overview["responses"][0]["history_attempts_count"] > 0, recovered_overview
        assert 0.7 in recovered_overview["responses"][0]["history_scores"], recovered_overview
        assert _snapshots(actors) == after_recovery
        forward_after_functional = _worker(actors, active, requests)
        assert forward_after_functional["responses"][0]["status_code"] == 200
        assert set(forward_after_functional["responses"][0]["submission_ids"]) == set(
            after_recovery
        )
        functional = [functional_failure, recovered_overview, forward_after_functional]
    foreign_token = "program-recovery-other-public-fixture-token"
    with actors["pg"]["admin"].session_factory.begin() as db:
        db.get(AccessToken, actors["other"].access_token_id).token_digest = digest_access_token(
            foreign_token, FIXTURE_PEPPER
        )
    foreign = _worker(actors, active, requests * 2, token=foreign_token, rate_limit=1)
    assert [r["status_code"] for r in foreign["responses"]] == [404, 429], foreign
    with actors["pg"]["admin"].session_factory.begin() as db:
        db.get(AccessToken, actors["principal"].access_token_id).revoked_at = datetime.now(UTC)
    rejected = _worker(
        actors,
        active,
        [
            *requests,
            {
                "method": "GET",
                "path": path,
                "authenticated": False,
            },
        ],
    )
    assert [r["status_code"] for r in rejected["responses"]] == [401, 401], rejected
    assert _snapshots(actors) == after_recovery
    assert _legacy_hashes(actors["pg"]["admin"]) == actors["pg"]["legacy"]
    assert len({first["pid"], recovered["pid"], forward["pid"]}) == 3
    assert (
        first["loaded_main_sha256"]
        == recovered["loaded_main_sha256"]
        == forward["loaded_main_sha256"]
    )
    assert first["web_index_sha256"] == recovered["web_index_sha256"]
    assert first["web_index_sha256"] == forward["web_index_sha256"]
    evidence = {
        "old_v6_archive_sha256": v6["archive_sha256"],
        "current_candidate_source_sha256": current,
        "recovery_archive_sha256": json.loads(
            (ROOT / "outputs/20261008-audit-fixes"
             / f"program-recovery-{directory.parent.name}"
             / "release-candidate-manifest-v7.json").read_text()
        )["archive_sha256"]
        if not os.environ.get("OS_AGENT_EXAM_INSTALLED_WHEEL")
        else None,
        "installed_wheel": bool(os.environ.get("OS_AGENT_EXAM_INSTALLED_WHEEL")),
        "phases": [old_failure, first, failed, recovered, forward, foreign, rejected],
        "functional_fallback_phases": functional,
        "functional_fallback_verified": bool(functional),
        "original_snapshots_kept": True,
        "recovery_submission_kept": True,
        "formal_and_ai_history_kept": True,
        "schema_revision_kept": EXPECTED_ALEMBIC_REVISION,
        "recovery_restores_verified_same_version": True,
        "production_recovery_verified": False,
    }
    (directory / "result.json").write_text(
        json.dumps(evidence, ensure_ascii=False, indent=2) + "\n"
    )


def test_target_preflight_sql_is_read_only_metadata(pg: dict) -> None:
    script = (
        ROOT / "outputs/20261004-408-installed-release/readonly-target-preflight.sh"
    ).read_text()
    sql = script.split("<<'SQL'\n", 1)[1].split("\nSQL", 1)[0]
    before = _legacy_hashes(pg["admin"])
    command = ["psql", "-X", "-A", "-t", *pg["grant_command"][3:-2]]
    contaminated = dict(os.environ, PGSERVICE="")
    failure = subprocess.run(
        command, input=sql, env=contaminated, text=True, capture_output=True, timeout=10
    )
    assert failure.returncode == 2 and "definition of service" in failure.stderr
    flags = script.split("os-agent-postgres env", 1)[1].split("psql", 1)[0]
    cleared = shlex.split(flags.replace(chr(92) + chr(10), " "))
    result = subprocess.run(
        ["env", *cleared, *command],
        input=sql,
        env=contaminated,
        text=True,
        capture_output=True,
        timeout=10,
    )
    assert result.returncode == 0
    assert "\non\n" in result.stdout
    metadata = [json.loads(line) for line in result.stdout.splitlines() if line.startswith("{")]
    assert metadata[0]["revision"] == EXPECTED_ALEMBIC_REVISION
    assert metadata[0]["runtime_raw_token_read"] is False
    assert _legacy_hashes(pg["admin"]) == before
