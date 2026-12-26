import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import learning_preview
from learning_preview import learning_static_response


def test_fresh_copy_is_student_only_and_preserves_existing_course(tmp_path, monkeypatch):
    monkeypatch.setattr(learning_preview, "RUNTIME", tmp_path)
    existing = tmp_path / "judge-national-candidate.sqlite3"
    existing.write_bytes(b"do-not-open")
    workspace = learning_preview._fresh_student()
    assert workspace.parent == tmp_path
    assert workspace.stat().st_mode & 0o777 == 0o700
    assert existing.read_bytes() == b"do-not-open"
    assert not (workspace / "local-judge-code.txt").exists()
    with closing(sqlite3.connect((workspace / "course.sqlite3").as_uri() + "?mode=ro",
                                 uri=True)) as db:
        roles = db.execute(
            "SELECT r.code, ur.scope_type FROM user_roles ur JOIN users u ON u.id=ur.user_id "
            "JOIN roles r ON r.id=ur.role_id WHERE u.status='active'"
        ).fetchall()
        assert roles == [("student", "course")]
        assert not db.execute("PRAGMA foreign_key_check").fetchone()
        assert db.execute("SELECT COUNT(*) FROM question_attempts").fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM ai_interactions").fetchone()[0] == 0


def test_fresh_copy_rejects_mixing_runtime_modes():
    with pytest.raises(ValueError, match="separate"):
        learning_preview.build_preview(fresh=True, for_tutor_copy=True)
    with pytest.raises(ValueError, match="separate"):
        learning_preview.build_preview(fresh=True, before=True)


def test_cpu_comparison_keeps_source_and_both_learning_histories_independent(
    tmp_path: Path, monkeypatch
):
    monkeypatch.setattr(learning_preview, "RUNTIME", tmp_path)
    source = tmp_path / "sample.sqlite3"
    source.touch(mode=0o600, exist_ok=False)
    with closing(sqlite3.connect(source)) as db:
        db.execute("create table progress(id integer)")
        db.execute("insert into progress values (1)")
        db.commit()
    original = source.read_bytes()
    for number, variant in enumerate(("before", "after"), 2):
        target = learning_preview._cpu_snapshot(source, variant)
        with closing(sqlite3.connect(target)) as db:
            assert db.execute("select * from progress").fetchall() == [(1,)]
            db.execute("insert into progress values (?)", (number,))
            db.commit()
    for number, variant in enumerate(("before", "after"), 2):
        with closing(sqlite3.connect(learning_preview._cpu_snapshot(source, variant))) as db:
            assert db.execute("select * from progress").fetchall() == [(1,), (number,)]
    assert original == source.read_bytes()


def test_static_versions_do_not_turn_missing_modules_into_html(tmp_path: Path):
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<main>current lesson</main>")
    (tmp_path / "assets/old-a.js").write_text("export const retained = true;")
    (tmp_path / "assets/new-b.js").write_text("export const current = true;")
    (tmp_path / "build-version.json").write_text('{"version":"bbbbbbbbbbbbbbbb"}')
    app = FastAPI()

    @app.get("/{requested_path:path}")
    def frontend(requested_path: str):
        return learning_static_response(tmp_path, requested_path)

    with TestClient(app) as client:
        for resource in ["old-a.js", "new-b.js"]:
            response = client.get("/assets/" + resource)
            assert response.status_code == 200
            assert "javascript" in response.headers["content-type"]
            assert "immutable" in response.headers["cache-control"]
        missing = client.get("/assets/absent.js")
        assert missing.status_code == 404
        assert "text/html" not in missing.headers["content-type"]
        assert client.get("/build-version.json").headers["cache-control"] == "no-store"
        page = client.get("/learn/final/essentials/io-control")
        assert page.status_code == 200
        assert page.headers["cache-control"] == "no-store"
        assert "current lesson" in page.text
        assert client.get("/api/absent").status_code == 404
