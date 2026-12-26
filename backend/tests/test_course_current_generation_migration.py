from __future__ import annotations

import importlib.util
import os
import re
from pathlib import Path
from uuid import uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import Column, Index, MetaData, String, Table, create_engine, inspect, text
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.schema import CreateIndex, CreateTable

from os_agent_system.core.database import Base
from os_agent_system.modules.content.models import CoursePathContentBinding
from os_agent_system.modules.learning.models import (
    MasteryInheritanceRecheckAssignment,
    MasteryInheritanceRecheckAssignmentRun,
    MasteryInheritanceReview,
    MasteryInheritanceReviewDisposition,
    MasteryState,
    ReviewSchedule,
    WrongBookEntry,
)

MIGRATION_PATH = (
    Path(__file__).resolve().parents[1]
    / "migrations/versions/a5c7e9f1b3d4_course_current_generations.py"
)


def _migration_module():
    assert MIGRATION_PATH.exists()
    spec = importlib.util.spec_from_file_location(
        "course_current_generation_migration", MIGRATION_PATH
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run_migration(connection: Connection, migration: object, method: str) -> None:
    connection.commit()
    context = MigrationContext.configure(
        connection,
        opts={"transaction_per_migration": True},
    )
    with context.begin_transaction(_per_migration=True):
        migration.op = Operations(context)  # type: ignore[attr-defined]
        getattr(migration, method)()


def _pre_upgrade_tables(connection: Connection) -> None:
    connection.execute(text("PRAGMA foreign_keys=ON"))
    connection.execute(text("CREATE TABLE users (id TEXT PRIMARY KEY)"))
    connection.execute(text("CREATE TABLE content_versions (id TEXT PRIMARY KEY)"))
    connection.execute(
        text(
            "CREATE TABLE courses ("
            "id TEXT PRIMARY KEY, status TEXT NOT NULL, "
            "current_content_version_id TEXT)"
        )
    )
    connection.execute(
        text(
            "CREATE TABLE course_path_content_bindings ("
            "id TEXT PRIMARY KEY, course_id TEXT NOT NULL, path_type TEXT NOT NULL, "
            "content_version_id TEXT NOT NULL, status TEXT NOT NULL, "
            "bound_at DATETIME NOT NULL, bound_by_user_id TEXT, "
            "CONSTRAINT ck_course_path_content_bindings_exam_408_path "
            "CHECK (path_type = 'exam_408'), "
            "CONSTRAINT ck_course_path_content_bindings_status "
            "CHECK (status IN ('draft', 'active', 'retired')), "
            "FOREIGN KEY(course_id) REFERENCES courses(id) ON DELETE RESTRICT, "
            "FOREIGN KEY(content_version_id) REFERENCES content_versions(id) "
            "ON DELETE RESTRICT, "
            "FOREIGN KEY(bound_by_user_id) REFERENCES users(id) ON DELETE SET NULL)"
        )
    )
    connection.execute(
        text(
            "CREATE UNIQUE INDEX uq_course_path_content_bindings_active "
            "ON course_path_content_bindings(course_id, path_type) "
            "WHERE status = 'active'"
        )
    )
    connection.execute(
        text(
            "CREATE UNIQUE INDEX uq_course_path_content_bindings_draft "
            "ON course_path_content_bindings(course_id, path_type) "
            "WHERE status = 'draft'"
        )
    )
    connection.execute(
        text(
            "CREATE TABLE learning_paths ("
            "id TEXT PRIMARY KEY, user_id TEXT NOT NULL, course_id TEXT NOT NULL, "
            "content_version_id TEXT NOT NULL, path_type TEXT NOT NULL, "
            "status TEXT NOT NULL DEFAULT 'active', "
            "CONSTRAINT uq_learning_paths_user_course_version_path "
            "UNIQUE(user_id, course_id, content_version_id, path_type), "
            "FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE, "
            "FOREIGN KEY(course_id) REFERENCES courses(id) ON DELETE CASCADE, "
            "FOREIGN KEY(content_version_id) REFERENCES content_versions(id))"
        )
    )
    connection.execute(
        text(
            "CREATE TABLE learning_sessions ("
            "id TEXT PRIMARY KEY, user_id TEXT NOT NULL, course_id TEXT NOT NULL, "
            "content_version_id TEXT NOT NULL, course_path_binding_id TEXT, "
            "learning_path_id TEXT, status TEXT NOT NULL, ended_at DATETIME, "
            "FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE, "
            "FOREIGN KEY(course_id) REFERENCES courses(id) ON DELETE CASCADE, "
            "FOREIGN KEY(content_version_id) REFERENCES content_versions(id), "
            "CONSTRAINT fk_learning_sessions_path_binding "
            "FOREIGN KEY(course_path_binding_id) "
            "REFERENCES course_path_content_bindings(id) ON DELETE RESTRICT, "
            "FOREIGN KEY(learning_path_id) REFERENCES learning_paths(id))"
        )
    )
    connection.execute(
        text(
            "CREATE TABLE stage_attempts ("
            "id TEXT PRIMARY KEY, session_id TEXT NOT NULL, user_id TEXT NOT NULL, "
            "course_id TEXT NOT NULL, content_version_id TEXT NOT NULL, "
            "path_type TEXT NOT NULL, stage_source_id TEXT NOT NULL DEFAULT 'STG-01-1', "
            "attempt_number INTEGER NOT NULL DEFAULT 1, "
            "CONSTRAINT uq_stage_attempts_path_budget "
            "UNIQUE(user_id, course_id, content_version_id, path_type, "
            "stage_source_id, attempt_number), "
            "FOREIGN KEY(session_id) REFERENCES learning_sessions(id) ON DELETE CASCADE, "
            "FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE, "
            "FOREIGN KEY(course_id) REFERENCES courses(id) ON DELETE CASCADE, "
            "FOREIGN KEY(content_version_id) REFERENCES content_versions(id))"
        )
    )
    connection.execute(
        text(
            "CREATE TABLE ai_interactions ("
            "id TEXT PRIMARY KEY, user_id TEXT, content_version_id TEXT NOT NULL, "
            "course_id TEXT, purpose TEXT NOT NULL, "
            "FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE SET NULL, "
            "FOREIGN KEY(content_version_id) REFERENCES content_versions(id), "
            "FOREIGN KEY(course_id) REFERENCES courses(id) ON DELETE SET NULL)"
        )
    )
    connection.execute(
        text(
            "CREATE TABLE ai_citations ("
            "id TEXT PRIMARY KEY, interaction_id TEXT NOT NULL, evidence_id TEXT, "
            "FOREIGN KEY(interaction_id) REFERENCES ai_interactions(id) ON DELETE CASCADE)"
        )
    )
    connection.execute(
        text(
            "CREATE TABLE question_attempts ("
            "id TEXT PRIMARY KEY, session_id TEXT NOT NULL, "
            "stage_attempt_id TEXT NOT NULL, user_id TEXT NOT NULL, "
            "course_id TEXT NOT NULL, content_version_id TEXT NOT NULL, "
            "FOREIGN KEY(session_id) REFERENCES learning_sessions(id) ON DELETE CASCADE, "
            "FOREIGN KEY(stage_attempt_id) REFERENCES stage_attempts(id), "
            "FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE, "
            "FOREIGN KEY(course_id) REFERENCES courses(id) ON DELETE CASCADE, "
            "FOREIGN KEY(content_version_id) REFERENCES content_versions(id))"
        )
    )
    connection.execute(
        text(
            "CREATE TABLE mastery_states ("
            "id TEXT PRIMARY KEY, user_id TEXT NOT NULL, course_id TEXT NOT NULL, "
            "content_version_id TEXT NOT NULL, knowledge_point_source_id TEXT NOT NULL, "
            "last_attempt_id TEXT, "
            "CONSTRAINT uq_mastery_states_user_id "
            "UNIQUE(user_id, course_id, content_version_id, knowledge_point_source_id), "
            "FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE, "
            "FOREIGN KEY(course_id) REFERENCES courses(id) ON DELETE CASCADE, "
            "FOREIGN KEY(content_version_id) REFERENCES content_versions(id), "
            "FOREIGN KEY(last_attempt_id) REFERENCES question_attempts(id))"
        )
    )
    connection.execute(
        text(
            "CREATE TABLE mastery_inheritance_reviews ("
            "id TEXT PRIMARY KEY, review_key TEXT NOT NULL, course_id TEXT NOT NULL, "
            "source_content_version_id TEXT NOT NULL, target_content_version_id TEXT NOT NULL, "
            "source_knowledge_point_source_id TEXT, "
            "target_knowledge_point_source_id TEXT NOT NULL, "
            "reason_code TEXT NOT NULL, rule_version TEXT NOT NULL, status TEXT NOT NULL, "
            "reviewed_by_user_id TEXT, note TEXT, created_at DATETIME NOT NULL, "
            "reviewed_at DATETIME NOT NULL, "
            "CONSTRAINT uq_mastery_inheritance_reviews_key UNIQUE(review_key), "
            "FOREIGN KEY(course_id) REFERENCES courses(id) ON DELETE CASCADE, "
            "FOREIGN KEY(source_content_version_id) REFERENCES content_versions(id) "
            "ON DELETE RESTRICT, "
            "FOREIGN KEY(target_content_version_id) REFERENCES content_versions(id) "
            "ON DELETE RESTRICT, "
            "FOREIGN KEY(reviewed_by_user_id) REFERENCES users(id) ON DELETE SET NULL)"
        )
    )
    connection.execute(
        text(
            "CREATE TABLE mastery_inheritance_review_dispositions ("
            "id TEXT PRIMARY KEY, review_id TEXT NOT NULL, course_id TEXT NOT NULL, "
            "client_event_id TEXT NOT NULL, action TEXT NOT NULL, note TEXT, "
            "supersedes_disposition_id TEXT, decided_by_user_id TEXT, "
            "decided_at DATETIME NOT NULL, "
            "CONSTRAINT uq_mastery_inheritance_review_dispositions_event "
            "UNIQUE(review_id, client_event_id), "
            "FOREIGN KEY(review_id) REFERENCES mastery_inheritance_reviews(id) ON DELETE CASCADE, "
            "FOREIGN KEY(course_id) REFERENCES courses(id) ON DELETE CASCADE, "
            "FOREIGN KEY(supersedes_disposition_id) REFERENCES "
            "mastery_inheritance_review_dispositions(id) ON DELETE RESTRICT, "
            "FOREIGN KEY(decided_by_user_id) REFERENCES users(id) ON DELETE SET NULL)"
        )
    )
    connection.execute(
        text(
            "CREATE TABLE mastery_inheritance_recheck_assignment_runs ("
            "id TEXT PRIMARY KEY, review_disposition_id TEXT NOT NULL, course_id TEXT NOT NULL, "
            "target_content_version_id TEXT NOT NULL, "
            "target_knowledge_point_source_id TEXT NOT NULL, "
            "stage_source_id TEXT NOT NULL, client_event_id TEXT NOT NULL, "
            "due_at DATETIME NOT NULL, "
            "status TEXT NOT NULL, eligible_learner_count INTEGER NOT NULL, "
            "assigned_learner_count INTEGER NOT NULL, assigned_by_user_id TEXT, "
            "created_at DATETIME NOT NULL, "
            "CONSTRAINT uq_mastery_inheritance_recheck_assignment_runs_disposition "
            "UNIQUE(review_disposition_id), "
            "CONSTRAINT uq_mastery_inheritance_recheck_assignment_runs_event "
            "UNIQUE(review_disposition_id, client_event_id), "
            "FOREIGN KEY(review_disposition_id) REFERENCES "
            "mastery_inheritance_review_dispositions(id) ON DELETE RESTRICT, "
            "FOREIGN KEY(course_id) REFERENCES courses(id) ON DELETE CASCADE, "
            "FOREIGN KEY(target_content_version_id) REFERENCES content_versions(id) "
            "ON DELETE RESTRICT, "
            "FOREIGN KEY(assigned_by_user_id) REFERENCES users(id) ON DELETE SET NULL)"
        )
    )
    connection.execute(
        text(
            "CREATE TABLE mastery_inheritance_recheck_assignments ("
            "id TEXT PRIMARY KEY, assignment_run_id TEXT NOT NULL, user_id TEXT NOT NULL, "
            "course_id TEXT NOT NULL, target_content_version_id TEXT NOT NULL, "
            "target_knowledge_point_source_id TEXT NOT NULL, stage_source_id TEXT NOT NULL, "
            "status TEXT NOT NULL, assigned_at DATETIME NOT NULL, completed_at DATETIME, "
            "completion_attempt_id TEXT, cancelled_at DATETIME, cancellation_reason_code TEXT, "
            "CONSTRAINT uq_mastery_inheritance_recheck_assignments_run_user "
            "UNIQUE(assignment_run_id, user_id), "
            "FOREIGN KEY(assignment_run_id) REFERENCES "
            "mastery_inheritance_recheck_assignment_runs(id) ON DELETE CASCADE, "
            "FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE, "
            "FOREIGN KEY(course_id) REFERENCES courses(id) ON DELETE CASCADE, "
            "FOREIGN KEY(target_content_version_id) REFERENCES content_versions(id) "
            "ON DELETE RESTRICT, "
            "FOREIGN KEY(completion_attempt_id) REFERENCES question_attempts(id) "
            "ON DELETE RESTRICT)"
        )
    )
    connection.execute(
        text(
            "CREATE TABLE wrong_book_entries ("
            "id TEXT PRIMARY KEY, user_id TEXT NOT NULL, course_id TEXT NOT NULL, "
            "content_version_id TEXT NOT NULL, question_source_id TEXT NOT NULL, "
            "last_attempt_id TEXT NOT NULL, "
            "CONSTRAINT uq_wrong_book_entries_user_course_content_question "
            "UNIQUE(user_id, course_id, content_version_id, question_source_id), "
            "FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE, "
            "FOREIGN KEY(course_id) REFERENCES courses(id) ON DELETE CASCADE, "
            "FOREIGN KEY(content_version_id) REFERENCES content_versions(id), "
            "FOREIGN KEY(last_attempt_id) REFERENCES question_attempts(id))"
        )
    )
    connection.execute(
        text(
            "CREATE TABLE review_schedules ("
            "id TEXT PRIMARY KEY, user_id TEXT NOT NULL, course_id TEXT NOT NULL, "
            "content_version_id TEXT NOT NULL, knowledge_point_source_id TEXT NOT NULL, "
            "CONSTRAINT uq_review_schedules_course_point "
            "UNIQUE(user_id, course_id, content_version_id, knowledge_point_source_id), "
            "FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE, "
            "FOREIGN KEY(course_id) REFERENCES courses(id) ON DELETE CASCADE, "
            "FOREIGN KEY(content_version_id) REFERENCES content_versions(id))"
        )
    )


def _seed_upgrade_fixture(connection: Connection) -> None:
    connection.execute(
        text("INSERT INTO users (id) VALUES ('qa-user'), ('other-user')")
    )
    connection.execute(
        text(
            "INSERT INTO content_versions (id) VALUES "
            "('current-version'), ('second-current-version'), ('old-version'), "
            "('inactive-version')"
        )
    )
    connection.execute(
        text(
            "INSERT INTO courses (id, status, current_content_version_id) VALUES "
            "('current-course', 'active', 'current-version'), "
            "('second-current-course', 'active', 'second-current-version'), "
            "('no-pointer-course', 'active', NULL), "
            "('inactive-course', 'inactive', 'inactive-version')"
        )
    )
    connection.execute(
        text(
            "INSERT INTO course_path_content_bindings "
            "(id, course_id, path_type, content_version_id, status, bound_at) VALUES "
            "('exam-binding', 'current-course', 'exam_408', 'current-version', "
            "'active', CURRENT_TIMESTAMP)"
        )
    )
    connection.execute(
        text(
            "INSERT INTO learning_paths "
            "(id, user_id, course_id, content_version_id, path_type, status) VALUES "
            "('beginner-path', 'qa-user', 'current-course', 'current-version', "
            "'beginner', 'active'), "
            "('final-review-path', 'qa-user', 'current-course', 'current-version', "
            "'final_review', 'active'), "
            "('exam-path', 'qa-user', 'current-course', 'current-version', "
            "'exam_408', 'active'), "
            "('exam-only-path', 'other-user', 'current-course', 'current-version', "
            "'exam_408', 'active'), "
            "('cross-scope-path', 'other-user', 'second-current-course', "
            "'second-current-version', 'beginner', 'active'), "
            "('inactive-path', 'other-user', 'current-course', 'current-version', "
            "'final_review', 'inactive'), "
            "('wrong-version-path', 'qa-user', 'current-course', 'old-version', "
            "'beginner', 'active'), "
            "('no-pointer-path', 'qa-user', 'no-pointer-course', 'old-version', "
            "'beginner', 'active'), "
            "('wrong-user-path', 'other-user', 'current-course', 'current-version', "
            "'beginner', 'active')"
        )
    )
    connection.execute(
        text(
            "INSERT INTO learning_sessions "
            "(id, user_id, course_id, content_version_id, course_path_binding_id, "
            "learning_path_id, status, ended_at) VALUES "
            "('beginner-session', 'qa-user', 'current-course', 'current-version', NULL, "
            "'beginner-path', 'active', NULL), "
            "('final-session', 'qa-user', 'current-course', 'current-version', NULL, NULL, "
            "'active', NULL), "
            "('ambiguous-session', 'qa-user', 'current-course', 'current-version', NULL, NULL, "
            "'active', NULL), "
            "('conflicting-session', 'qa-user', 'current-course', 'current-version', NULL, "
            "'beginner-path', 'active', NULL), "
            "('wrong-version-session', 'qa-user', 'current-course', 'old-version', NULL, "
            "'beginner-path', 'active', NULL), "
            "('ended-active-session', 'qa-user', 'current-course', 'current-version', NULL, "
            "'beginner-path', 'active', CURRENT_TIMESTAMP), "
            "('inactive-open-session', 'qa-user', 'current-course', 'current-version', NULL, "
            "'beginner-path', 'ended', NULL), "
            "('exam-only-session', 'qa-user', 'current-course', 'current-version', NULL, "
            "'exam-only-path', 'active', NULL), "
            "('mixed-exam-session', 'qa-user', 'current-course', 'current-version', NULL, "
            "'beginner-path', 'active', NULL), "
            "('exam-session', 'qa-user', 'current-course', 'current-version', "
            "'exam-binding', 'exam-path', 'active', NULL), "
            "('cross-path-session', 'qa-user', 'current-course', 'current-version', "
            "NULL, 'cross-scope-path', 'active', NULL), "
            "('wrong-user-path-session', 'qa-user', 'current-course', 'current-version', "
            "NULL, 'wrong-user-path', 'active', NULL), "
            "('cross-attempt-session', 'qa-user', 'current-course', 'current-version', "
            "NULL, NULL, 'active', NULL), "
            "('inactive-path-only-session', 'other-user', 'current-course', "
            "'current-version', NULL, 'inactive-path', 'active', NULL), "
            "('wrong-scope-evidence-session', 'qa-user', 'current-course', "
            "'current-version', NULL, 'beginner-path', 'active', NULL), "
            "('cross-user-exam-path-session', 'qa-user', 'current-course', "
            "'current-version', NULL, 'exam-only-path', 'active', NULL)"
        )
    )
    connection.execute(
        text(
            "INSERT INTO stage_attempts "
            "(id, session_id, user_id, course_id, content_version_id, path_type, "
            "stage_source_id, attempt_number) VALUES "
            "('final-attempt', 'final-session', 'qa-user', 'current-course', "
            "'current-version', 'final_review', 'STG-final', 1), "
            "('beginner-attempt', 'beginner-session', 'qa-user', 'current-course', "
            "'current-version', 'beginner', 'STG-beginner', 1), "
            "('conflict-attempt', 'conflicting-session', 'qa-user', 'current-course', "
            "'current-version', 'final_review', 'STG-conflict', 1), "
            "('mixed-exam-attempt', 'mixed-exam-session', 'qa-user', 'current-course', "
            "'current-version', 'exam_408', 'STG-mixed', 1), "
            "('cross-attempt', 'cross-attempt-session', 'other-user', "
            "'second-current-course', 'second-current-version', 'final_review', 'STG-cross', 1), "
            "('exam-attempt', 'exam-session', 'qa-user', 'current-course', "
            "'current-version', 'exam_408', 'STG-exam-recovery', 2), "
            "('exam-mismatch-attempt', 'exam-session', 'qa-user', 'current-course', "
            "'current-version', 'final_review', 'STG-exam-mismatch', 1), "
            "('wrong-scope-evidence-attempt', 'wrong-scope-evidence-session', "
            "'other-user', 'second-current-course', 'second-current-version', "
            "'final_review', 'STG-wrong-scope', 1), "
            "('cross-user-exam-path-attempt', 'cross-user-exam-path-session', "
            "'qa-user', 'current-course', 'current-version', 'beginner', "
            "'STG-cross-user-exam-path', 1)"
        )
    )
    connection.execute(
        text(
            "INSERT INTO ai_interactions "
            "(id, user_id, content_version_id, course_id, purpose) VALUES "
            "('legacy-interaction', 'qa-user', 'current-version', 'current-course', "
            "'legacy-qa')"
        )
    )
    connection.execute(
        text(
            "INSERT INTO ai_citations (id, interaction_id, evidence_id) VALUES "
            "('legacy-citation', 'legacy-interaction', 'evidence-1')"
        )
    )
    connection.execute(
        text(
            "INSERT INTO question_attempts "
            "(id, session_id, stage_attempt_id, user_id, course_id, content_version_id) VALUES "
            "('exact-question-attempt', 'beginner-session', 'beginner-attempt', 'qa-user', "
            "'current-course', 'current-version'), "
            "('mismatched-question-attempt', 'beginner-session', 'beginner-attempt', 'other-user', "
            "'current-course', 'current-version'), "
            "('session-mismatched-question-attempt', 'conflicting-session', 'beginner-attempt', "
            "'qa-user', 'current-course', 'current-version')"
        )
    )
    connection.execute(
        text(
            "INSERT INTO mastery_states "
            "(id, user_id, course_id, content_version_id, knowledge_point_source_id, "
            "last_attempt_id) VALUES "
            "('mastery-exact', 'qa-user', 'current-course', 'current-version', "
            "'KP-exact', 'exact-question-attempt'), "
            "('mastery-mismatched', 'qa-user', 'current-course', 'current-version', "
            "'KP-mismatched', 'mismatched-question-attempt'), "
            "('mastery-session-mismatched', 'qa-user', 'current-course', 'current-version', "
            "'KP-session-mismatched', 'session-mismatched-question-attempt'), "
            "('mastery-null', 'qa-user', 'current-course', 'current-version', "
            "'KP-null', NULL)"
        )
    )
    connection.execute(
        text(
            "INSERT INTO wrong_book_entries "
            "(id, user_id, course_id, content_version_id, question_source_id, "
            "last_attempt_id) VALUES "
            "('wrong-exact', 'qa-user', 'current-course', 'current-version', "
            "'Q-exact', 'exact-question-attempt'), "
            "('wrong-mismatched', 'qa-user', 'current-course', 'current-version', "
            "'Q-mismatched', 'mismatched-question-attempt'), "
            "('wrong-session-mismatched', 'qa-user', 'current-course', 'current-version', "
            "'Q-session-mismatched', 'session-mismatched-question-attempt')"
        )
    )
    connection.execute(
        text(
            "INSERT INTO mastery_inheritance_reviews "
            "(id, review_key, course_id, source_content_version_id, target_content_version_id, "
            "target_knowledge_point_source_id, reason_code, rule_version, status, "
            "created_at, reviewed_at) VALUES "
            "('legacy-review', 'legacy-review-key', 'current-course', 'old-version', "
            "'current-version', 'KP-recheck', 'legacy', 'v1', 'acknowledged', "
            "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
        )
    )
    connection.execute(
        text(
            "INSERT INTO mastery_inheritance_review_dispositions "
            "(id, review_id, course_id, client_event_id, action, decided_at) VALUES "
            "('legacy-disposition', 'legacy-review', 'current-course', "
            "'legacy-disposition-event', 'none', CURRENT_TIMESTAMP)"
        )
    )
    connection.execute(
        text(
            "INSERT INTO mastery_inheritance_recheck_assignment_runs "
            "(id, review_disposition_id, course_id, target_content_version_id, "
            "target_knowledge_point_source_id, stage_source_id, client_event_id, due_at, "
            "status, eligible_learner_count, assigned_learner_count, "
            "assigned_by_user_id, created_at) "
            "VALUES ('legacy-run', 'legacy-disposition', 'current-course', 'current-version', "
            "'KP-recheck', 'STG-recheck', 'legacy-run-event', CURRENT_TIMESTAMP, 'assigned', "
            "1, 1, 'qa-user', CURRENT_TIMESTAMP)"
        )
    )
    connection.execute(
        text(
            "INSERT INTO mastery_inheritance_recheck_assignments "
            "(id, assignment_run_id, user_id, course_id, target_content_version_id, "
            "target_knowledge_point_source_id, stage_source_id, status, assigned_at) "
            "VALUES ('legacy-assignment', 'legacy-run', 'qa-user', 'current-course', "
            "'current-version', 'KP-recheck', 'STG-recheck', 'assigned', CURRENT_TIMESTAMP)"
        )
    )
    connection.execute(
        text(
            "INSERT INTO review_schedules "
            "(id, user_id, course_id, content_version_id, knowledge_point_source_id) "
            "VALUES ('review-legacy', 'qa-user', 'current-course', "
            "'current-version', 'KP-review')"
        )
    )


def _binding_id(connection: Connection) -> str:
    return _course_current_binding_id(connection, "current-course")


def _course_current_binding_id(connection: Connection, course_id: str) -> str:
    binding_id = connection.scalar(
        text(
            "SELECT id FROM course_path_content_bindings "
            "WHERE course_id = :course_id AND path_type = 'course_current' "
            "AND status = 'active'"
        ),
        {"course_id": course_id},
    )
    assert isinstance(binding_id, str)
    return binding_id


def _session_binding(connection: Connection, session_id: str) -> str | None:
    binding_id = connection.scalar(
        text(
            "SELECT course_path_binding_id FROM learning_sessions "
            "WHERE id = :session_id"
        ),
        {"session_id": session_id},
    )
    assert binding_id is None or isinstance(binding_id, str)
    return binding_id


def _path_binding(connection: Connection, path_id: str) -> str | None:
    binding_id = connection.scalar(
        text(
            "SELECT course_path_binding_id FROM learning_paths "
            "WHERE id = :path_id"
        ),
        {"path_id": path_id},
    )
    assert binding_id is None or isinstance(binding_id, str)
    return binding_id


def _attempt_binding(connection: Connection, attempt_id: str) -> str | None:
    binding_id = connection.scalar(
        text(
            "SELECT course_path_binding_id FROM stage_attempts "
            "WHERE id = :attempt_id"
        ),
        {"attempt_id": attempt_id},
    )
    assert binding_id is None or isinstance(binding_id, str)
    return binding_id


def _clear_derived_state_bindings(connection: Connection) -> None:
    for table_name in ("mastery_states", "wrong_book_entries", "review_schedules"):
        connection.execute(
            text(f"UPDATE {table_name} SET course_path_binding_id = NULL")
        )


def _clear_task_one_binding_references(
    connection: Connection,
    *,
    except_session_id: str | None = None,
) -> None:
    session_predicate = "" if except_session_id is None else " WHERE id != :session_id"
    connection.execute(
        text(f"UPDATE learning_sessions SET course_path_binding_id = NULL{session_predicate}"),
        {} if except_session_id is None else {"session_id": except_session_id},
    )
    for table_name in (
        "learning_paths",
        "stage_attempts",
        "ai_interactions",
        "mastery_states",
        "wrong_book_entries",
        "review_schedules",
        "mastery_inheritance_reviews",
        "mastery_inheritance_review_dispositions",
        "mastery_inheritance_recheck_assignment_runs",
        "mastery_inheritance_recheck_assignments",
    ):
        connection.execute(
            text(f"UPDATE {table_name} SET course_path_binding_id = NULL")
        )


def test_models_declare_course_current_and_review_qa_contract() -> None:
    checks = {
        constraint.sqltext.text
        for constraint in CoursePathContentBinding.__table__.constraints
        if getattr(constraint, "sqltext", None) is not None
    }
    assert "path_type IN ('exam_408', 'course_current')" in checks
    assert "content_review_qa_authorizations" in Base.metadata.tables
    for model, legacy_key, generation_key in (
        (
            MasteryState,
            "uq_mastery_states_unbound_legacy",
            "uq_mastery_states_bound_generation",
        ),
        (
            WrongBookEntry,
            "uq_wrong_book_entries_unbound_legacy",
            "uq_wrong_book_entries_bound_generation",
        ),
        (
            ReviewSchedule,
            "uq_review_schedules_unbound_legacy",
            "uq_review_schedules_bound_generation",
        ),
    ):
        assert "course_path_binding_id" in model.__table__.c
        assert {index.name for index in model.__table__.indexes} >= {
            legacy_key,
            generation_key,
        }
    for model, index_name in (
        (
            MasteryInheritanceReview,
            "ix_mir_reviews_course_path_binding_id",
        ),
        (
            MasteryInheritanceReviewDisposition,
            "ix_mird_course_path_binding_id",
        ),
        (
            MasteryInheritanceRecheckAssignmentRun,
            "ix_mira_runs_course_path_binding_id",
        ),
        (
            MasteryInheritanceRecheckAssignment,
            "ix_mira_assignments_course_path_binding_id",
        ),
    ):
        assert "course_path_binding_id" in model.__table__.c
        assert {index.name for index in model.__table__.indexes} >= {index_name}
    assert any(
        constraint.name == "uq_mir_review_chain_key"
        and tuple(column.name for column in constraint.columns)
        == ("id", "binding_chain_key")
        for constraint in MasteryInheritanceReview.__table__.constraints
    )
    assert any(
        constraint.name == "fk_mird_review_chain"
        and tuple(column.name for column in constraint.columns)
        == ("review_id", "review_binding_key")
        for constraint in MasteryInheritanceReviewDisposition.__table__.constraints
    )
    assert any(
        constraint.name == "fk_mira_run_disp_chain"
        and tuple(column.name for column in constraint.columns)
        == ("review_disposition_id", "disposition_binding_key")
        for constraint in MasteryInheritanceRecheckAssignmentRun.__table__.constraints
    )
    assert any(
        constraint.name == "fk_mira_assignment_run_chain"
        and tuple(column.name for column in constraint.columns)
        == ("assignment_run_id", "run_binding_key")
        for constraint in MasteryInheritanceRecheckAssignment.__table__.constraints
    )
    assert {index.name for index in MasteryInheritanceReview.__table__.indexes} >= {
        "uq_mir_reviews_bound_generation_key",
        "uq_mir_reviews_unbound_legacy_key",
    }


def test_migration_is_the_single_successor_of_plan_one_head() -> None:
    migration = _migration_module()

    assert migration.revision == "a5c7e9f1b3d4"
    assert migration.down_revision == "c5e7f9a1b3d4"


def test_migration_identifiers_fit_postgresql_limit() -> None:
    identifiers = re.findall(
        r'"((?:ck|fk|ix|pk|uq)_[a-z0-9_]+)"',
        MIGRATION_PATH.read_text(),
    )

    assert identifiers
    assert all(len(identifier) <= 63 for identifier in identifiers), identifiers


def test_downgrade_drops_provenance_chain_from_child_to_parent() -> None:
    downgrade_source = MIGRATION_PATH.read_text().split("def downgrade() -> None:", 1)[1]
    drop_order = (
        "fk_mira_assignment_run_chain",
        "fk_mira_run_disp_chain",
        "uq_mira_run_chain_key",
        "fk_mird_review_chain",
        "uq_mird_chain_key",
        "uq_mir_review_chain_key",
    )
    positions = [downgrade_source.index(name) for name in drop_order]

    assert positions == sorted(positions)


def test_actual_postgresql_provenance_chain_teardown_is_rollback_only() -> None:
    database_url = os.environ.get("OS_AGENT_POSTGRES_TEST_URL")
    if database_url is None:
        pytest.skip("OS_AGENT_POSTGRES_TEST_URL is required for PostgreSQL DDL probe")

    engine = create_engine(database_url)
    schema_name = f"a5_chain_{uuid4().hex}"
    try:
        with engine.connect() as connection:
            transaction = connection.begin()
            try:
                connection.execute(text(f'CREATE SCHEMA "{schema_name}"'))
                connection.execute(text(f'SET LOCAL search_path TO "{schema_name}"'))
                connection.execute(
                    text(
                        "CREATE TABLE reviews ("
                        "id VARCHAR(36) PRIMARY KEY, binding_chain_key VARCHAR(38) NOT NULL, "
                        "CONSTRAINT uq_mir_review_chain_key UNIQUE(id, binding_chain_key))"
                    )
                )
                connection.execute(
                    text(
                        "CREATE TABLE dispositions ("
                        "id VARCHAR(36) PRIMARY KEY, review_id VARCHAR(36) NOT NULL, "
                        "review_binding_key VARCHAR(38) NOT NULL, "
                        "binding_chain_key VARCHAR(38) NOT NULL, "
                        "CONSTRAINT uq_mird_chain_key UNIQUE(id, binding_chain_key), "
                        "CONSTRAINT fk_mird_review_chain FOREIGN KEY "
                        "(review_id, review_binding_key) REFERENCES reviews "
                        "(id, binding_chain_key))"
                    )
                )
                connection.execute(
                    text(
                        "CREATE TABLE runs ("
                        "id VARCHAR(36) PRIMARY KEY, review_disposition_id VARCHAR(36) NOT NULL, "
                        "disposition_binding_key VARCHAR(38) NOT NULL, "
                        "binding_chain_key VARCHAR(38) NOT NULL, "
                        "CONSTRAINT uq_mira_run_chain_key UNIQUE(id, binding_chain_key), "
                        "CONSTRAINT fk_mira_run_disp_chain FOREIGN KEY "
                        "(review_disposition_id, disposition_binding_key) REFERENCES dispositions "
                        "(id, binding_chain_key))"
                    )
                )
                connection.execute(
                    text(
                        "CREATE TABLE assignments ("
                        "id VARCHAR(36) PRIMARY KEY, assignment_run_id VARCHAR(36) NOT NULL, "
                        "run_binding_key VARCHAR(38) NOT NULL, "
                        "CONSTRAINT fk_mira_assignment_run_chain FOREIGN KEY "
                        "(assignment_run_id, run_binding_key) REFERENCES runs "
                        "(id, binding_chain_key))"
                    )
                )

                for statement in (
                    "ALTER TABLE assignments DROP CONSTRAINT fk_mira_assignment_run_chain",
                    "ALTER TABLE runs DROP CONSTRAINT fk_mira_run_disp_chain",
                    "ALTER TABLE runs DROP CONSTRAINT uq_mira_run_chain_key",
                    "ALTER TABLE dispositions DROP CONSTRAINT fk_mird_review_chain",
                    "ALTER TABLE dispositions DROP CONSTRAINT uq_mird_chain_key",
                    "ALTER TABLE reviews DROP CONSTRAINT uq_mir_review_chain_key",
                ):
                    connection.execute(text(statement))
            finally:
                transaction.rollback()
    finally:
        engine.dispose()


@pytest.mark.parametrize("dialect", [postgresql.dialect(), sqlite.dialect()])
def test_binding_reference_indexes_are_exact_for_postgresql_and_sqlite(
    dialect: object,
) -> None:
    source = MIGRATION_PATH.read_text()
    for table_name, index_name in (
        ("learning_paths", "ix_learning_paths_course_path_binding_id"),
        ("stage_attempts", "ix_stage_attempts_course_path_binding_id"),
        ("mastery_states", "ix_mastery_states_course_path_binding_id"),
        ("wrong_book_entries", "ix_wrong_book_entries_course_path_binding_id"),
        ("review_schedules", "ix_review_schedules_course_path_binding_id"),
        ("mastery_inheritance_reviews", "ix_mir_reviews_course_path_binding_id"),
        (
            "mastery_inheritance_review_dispositions",
            "ix_mird_course_path_binding_id",
        ),
        (
            "mastery_inheritance_recheck_assignment_runs",
            "ix_mira_runs_course_path_binding_id",
        ),
        (
            "mastery_inheritance_recheck_assignments",
            "ix_mira_assignments_course_path_binding_id",
        ),
    ):
        table = Table(
            table_name,
            MetaData(),
            Column("course_path_binding_id", String(36)),
        )
        assert source.count(f'"{index_name}"') == 2
        assert str(
            CreateIndex(
                Index(index_name, table.c.course_path_binding_id)
            ).compile(dialect=dialect)
        ) == f"CREATE INDEX {index_name} ON {table_name} (course_path_binding_id)"


@pytest.mark.parametrize("dialect", [postgresql.dialect(), sqlite.dialect()])
def test_binding_chain_generated_keys_are_null_safe_for_both_dialects(
    dialect: object,
) -> None:
    source = MIGRATION_PATH.read_text()
    for model, columns in (
        (MasteryInheritanceReview, ("binding_chain_key",)),
        (
            MasteryInheritanceReviewDisposition,
            ("review_binding_key", "binding_chain_key"),
        ),
        (
            MasteryInheritanceRecheckAssignmentRun,
            ("disposition_binding_key", "binding_chain_key"),
        ),
        (MasteryInheritanceRecheckAssignment, ("run_binding_key",)),
    ):
        rendered = str(CreateTable(model.__table__).compile(dialect=dialect))
        for column_name in columns:
            assert column_name in rendered
        assert "GENERATED ALWAYS AS" in rendered
        assert "'b:'" in rendered
        assert "'l:'" in rendered
    assert source.count("'b:'") == source.count("'l:'") == 6


def test_sqlite_per_migration_upgrade_reopens_with_schema_seed_and_version(
    tmp_path: Path,
) -> None:
    database_path = tmp_path / "course-current-migration.db"
    engine = create_engine(f"sqlite:///{database_path}")
    migration = _migration_module()
    try:
        with engine.connect() as connection:
            _pre_upgrade_tables(connection)
            _seed_upgrade_fixture(connection)
            connection.execute(
                text("CREATE TABLE alembic_version (version_num TEXT NOT NULL)")
            )
            connection.execute(
                text(
                    "INSERT INTO alembic_version (version_num) "
                    "VALUES ('c5e7f9a1b3d4')"
                )
            )
            connection.commit()
            context = MigrationContext.configure(
                connection,
                opts={"transaction_per_migration": True},
            )
            with context.begin_transaction(_per_migration=True):
                migration.op = Operations(context)
                migration.upgrade()
                connection.execute(
                    text(
                        "UPDATE alembic_version SET version_num = 'a5c7e9f1b3d4'"
                    )
                )

        with engine.connect() as reopened:
            assert reopened.scalar(text("PRAGMA foreign_keys")) == 1
            assert "content_review_qa_authorizations" in inspect(
                reopened
            ).get_table_names()
            assert reopened.scalar(
                text(
                    "SELECT COUNT(*) FROM course_path_content_bindings "
                    "WHERE path_type = 'course_current' AND status = 'active'"
                )
            ) == 2
            assert {
                item[0]
                for item in reopened.execute(
                    text(
                        "SELECT name FROM sqlite_master WHERE type = 'index' "
                        "AND name IN ('ix_learning_paths_course_path_binding_id', "
                        "'ix_stage_attempts_course_path_binding_id', "
                        "'ix_mastery_states_course_path_binding_id', "
                        "'ix_wrong_book_entries_course_path_binding_id', "
                        "'ix_review_schedules_course_path_binding_id', "
                        "'ix_mir_reviews_course_path_binding_id', "
                        "'ix_mird_course_path_binding_id', "
                        "'ix_mira_runs_course_path_binding_id', "
                        "'ix_mira_assignments_course_path_binding_id')"
                    )
                )
            } == {
                "ix_learning_paths_course_path_binding_id",
                "ix_stage_attempts_course_path_binding_id",
                "ix_mastery_states_course_path_binding_id",
                "ix_wrong_book_entries_course_path_binding_id",
                "ix_review_schedules_course_path_binding_id",
                "ix_mir_reviews_course_path_binding_id",
                "ix_mird_course_path_binding_id",
                "ix_mira_runs_course_path_binding_id",
                "ix_mira_assignments_course_path_binding_id",
            }
            assert reopened.scalar(text("SELECT version_num FROM alembic_version")) == (
                "a5c7e9f1b3d4"
            )
    finally:
        engine.dispose()


def test_sqlite_per_migration_safe_downgrade_reopens_with_version(
    tmp_path: Path,
) -> None:
    database_path = tmp_path / "course-current-downgrade.db"
    engine = create_engine(f"sqlite:///{database_path}")
    migration = _migration_module()
    try:
        with engine.connect() as connection:
            _pre_upgrade_tables(connection)
            _seed_upgrade_fixture(connection)
            connection.execute(
                text("CREATE TABLE alembic_version (version_num TEXT NOT NULL)")
            )
            connection.execute(
                text(
                    "INSERT INTO alembic_version (version_num) "
                    "VALUES ('c5e7f9a1b3d4')"
                )
            )
            connection.commit()
            upgrade_context = MigrationContext.configure(
                connection,
                opts={"transaction_per_migration": True},
            )
            with upgrade_context.begin_transaction(_per_migration=True):
                migration.op = Operations(upgrade_context)
                migration.upgrade()
                connection.execute(
                    text(
                        "UPDATE alembic_version SET version_num = 'a5c7e9f1b3d4'"
                    )
                )
            _clear_task_one_binding_references(connection)
            connection.commit()
            downgrade_context = MigrationContext.configure(
                connection,
                opts={"transaction_per_migration": True},
            )
            with downgrade_context.begin_transaction(_per_migration=True):
                migration.op = Operations(downgrade_context)
                migration.downgrade()
                connection.execute(
                    text(
                        "UPDATE alembic_version SET version_num = 'c5e7f9a1b3d4'"
                    )
                )

        with engine.connect() as reopened:
            assert reopened.scalar(text("PRAGMA foreign_keys")) == 1
            assert "content_review_qa_authorizations" not in inspect(
                reopened
            ).get_table_names()
            assert reopened.scalar(
                text(
                    "SELECT COUNT(*) FROM course_path_content_bindings "
                    "WHERE id = 'exam-binding' AND path_type = 'exam_408'"
                )
            ) == 1
            assert reopened.scalar(text("SELECT version_num FROM alembic_version")) == (
                "c5e7f9a1b3d4"
            )
            assert {
                item[0]
                for item in reopened.execute(
                    text(
                        "SELECT name FROM sqlite_master WHERE type = 'index' "
                        "AND name IN ('ix_learning_paths_course_path_binding_id', "
                        "'ix_stage_attempts_course_path_binding_id', "
                        "'ix_mir_reviews_course_path_binding_id', "
                        "'ix_mird_course_path_binding_id', "
                        "'ix_mira_runs_course_path_binding_id', "
                        "'ix_mira_assignments_course_path_binding_id')"
                    )
                )
            } == set()
            assert reopened.execute(
                text(
                    "SELECT id, review_key FROM mastery_inheritance_reviews "
                    "WHERE id = 'legacy-review'"
                )
            ).one() == ("legacy-review", "legacy-review-key")
            assert reopened.execute(
                text(
                    "SELECT id, review_id FROM "
                    "mastery_inheritance_review_dispositions "
                    "WHERE id = 'legacy-disposition'"
                )
            ).one() == ("legacy-disposition", "legacy-review")
            assert reopened.execute(
                text(
                    "SELECT id, review_disposition_id, course_id, target_content_version_id "
                    "FROM mastery_inheritance_recheck_assignment_runs"
                )
            ).one() == (
                "legacy-run",
                "legacy-disposition",
                "current-course",
                "current-version",
            )
            assert reopened.execute(
                text(
                    "SELECT id, assignment_run_id, user_id, course_id, target_content_version_id "
                    "FROM mastery_inheritance_recheck_assignments"
                )
            ).one() == (
                "legacy-assignment",
                "legacy-run",
                "qa-user",
                "current-course",
                "current-version",
            )
    finally:
        engine.dispose()


def test_upgrade_seeds_one_current_binding_and_binds_only_unambiguous_open_sessions(
    sqlite_engine: Engine,
) -> None:
    migration = _migration_module()
    with sqlite_engine.connect() as connection:
        _pre_upgrade_tables(connection)
        _seed_upgrade_fixture(connection)
        _run_migration(connection, migration, "upgrade")

        binding_id = _binding_id(connection)
        assert connection.scalar(text("PRAGMA foreign_keys")) == 1
        assert any(
            row[2] == "course_path_content_bindings"
            and row[3] == "course_path_binding_id"
            and row[6] == "RESTRICT"
            for row in connection.execute(
                text("PRAGMA foreign_key_list(learning_sessions)")
            )
        )
        assert connection.scalar(
            text(
                "SELECT COUNT(*) FROM course_path_content_bindings "
                "WHERE path_type = 'course_current' AND status = 'active'"
            )
        ) == 2
        assert connection.scalar(
            text(
                "SELECT content_version_id FROM course_path_content_bindings "
                "WHERE id = :binding_id"
            ),
            {"binding_id": binding_id},
        ) == "current-version"
        second_binding_id = _course_current_binding_id(
            connection,
            "second-current-course",
        )
        assert connection.scalar(
            text(
                "SELECT content_version_id FROM course_path_content_bindings "
                "WHERE id = :binding_id"
            ),
            {"binding_id": second_binding_id},
        ) == "second-current-version"
        assert _session_binding(connection, "beginner-session") == binding_id
        assert _session_binding(connection, "final-session") == binding_id
        assert _session_binding(connection, "ambiguous-session") is None
        assert _session_binding(connection, "conflicting-session") is None
        assert _session_binding(connection, "wrong-version-session") is None
        assert _session_binding(connection, "ended-active-session") is None
        assert _session_binding(connection, "inactive-open-session") is None
        assert _session_binding(connection, "exam-only-session") is None
        assert _session_binding(connection, "mixed-exam-session") is None
        assert _session_binding(connection, "cross-path-session") is None
        assert _session_binding(connection, "wrong-user-path-session") is None
        assert _session_binding(connection, "cross-attempt-session") is None
        assert _session_binding(connection, "inactive-path-only-session") is None
        assert _session_binding(connection, "wrong-scope-evidence-session") is None
        assert _session_binding(connection, "cross-user-exam-path-session") is None
        assert _session_binding(connection, "exam-session") == "exam-binding"
        assert _attempt_binding(connection, "beginner-attempt") == binding_id
        assert _attempt_binding(connection, "final-attempt") == binding_id
        assert _attempt_binding(connection, "exam-attempt") == "exam-binding"
        assert _attempt_binding(connection, "exam-mismatch-attempt") is None
        assert _attempt_binding(connection, "conflict-attempt") is None
        assert _attempt_binding(connection, "mixed-exam-attempt") is None
        assert _attempt_binding(connection, "cross-attempt") is None
        assert _attempt_binding(connection, "wrong-scope-evidence-attempt") is None
        assert _attempt_binding(connection, "cross-user-exam-path-attempt") is None
        assert _path_binding(connection, "beginner-path") == binding_id
        assert _path_binding(connection, "final-review-path") == binding_id
        assert _path_binding(connection, "exam-path") is None
        assert _path_binding(connection, "inactive-path") is None
        assert _path_binding(connection, "wrong-version-path") is None
        assert _path_binding(connection, "no-pointer-path") is None
        assert _path_binding(connection, "cross-scope-path") == second_binding_id
        assert _path_binding(connection, "wrong-user-path") == binding_id


def test_upgrade_preserves_one_active_and_one_draft_binding_per_path(
    sqlite_engine: Engine,
) -> None:
    migration = _migration_module()
    with sqlite_engine.connect() as connection:
        _pre_upgrade_tables(connection)
        _seed_upgrade_fixture(connection)
        _run_migration(connection, migration, "upgrade")

        binding_id = _binding_id(connection)
        with pytest.raises(IntegrityError):
            connection.execute(
                text(
                    "INSERT INTO course_path_content_bindings "
                    "(id, course_id, path_type, content_version_id, status, bound_at) "
                    "VALUES ('duplicate-active', 'current-course', 'course_current', "
                    "'old-version', 'active', CURRENT_TIMESTAMP)"
                )
            )
        connection.execute(
            text(
                "INSERT INTO course_path_content_bindings "
                "(id, course_id, path_type, content_version_id, status, bound_at) "
                "VALUES ('draft-one', 'current-course', 'course_current', "
                "'old-version', 'draft', CURRENT_TIMESTAMP)"
            )
        )
        with pytest.raises(IntegrityError):
            connection.execute(
                text(
                    "INSERT INTO course_path_content_bindings "
                    "(id, course_id, path_type, content_version_id, status, bound_at) "
                    "VALUES ('draft-two', 'current-course', 'course_current', "
                    "'inactive-version', 'draft', CURRENT_TIMESTAMP)"
                )
            )
        assert binding_id != "exam-binding"


def test_learning_path_generation_indexes_allow_distinct_bindings_only(
    sqlite_engine: Engine,
) -> None:
    migration = _migration_module()
    with sqlite_engine.connect() as connection:
        _pre_upgrade_tables(connection)
        _seed_upgrade_fixture(connection)
        _run_migration(connection, migration, "upgrade")
        active_binding_id = _binding_id(connection)
        connection.execute(
            text(
                "INSERT INTO course_path_content_bindings "
                "(id, course_id, path_type, content_version_id, status, bound_at) "
                "VALUES ('same-version-draft', 'current-course', 'course_current', "
                "'current-version', 'draft', CURRENT_TIMESTAMP)"
            )
        )
        connection.execute(
            text(
                "INSERT INTO learning_paths "
                "(id, user_id, course_id, content_version_id, "
                "course_path_binding_id, path_type) VALUES "
                "('a2-path', 'qa-user', 'current-course', 'current-version', "
                "'same-version-draft', 'beginner')"
            )
        )
        with pytest.raises(IntegrityError):
            connection.execute(
                text(
                    "INSERT INTO learning_paths "
                    "(id, user_id, course_id, content_version_id, "
                    "course_path_binding_id, path_type) VALUES "
                    "('a1-duplicate', 'qa-user', 'current-course', 'current-version', "
                    ":binding_id, 'beginner')"
                ),
                {"binding_id": active_binding_id},
            )
        with pytest.raises(IntegrityError):
            connection.execute(
                text(
                    "INSERT INTO learning_paths "
                    "(id, user_id, course_id, content_version_id, path_type) VALUES "
                    "('exam-duplicate', 'qa-user', 'current-course', 'current-version', "
                    "'exam_408')"
                )
            )


def test_upgrade_preserves_pre_a5_rows_and_creates_exact_generation_schema(
    sqlite_engine: Engine,
) -> None:
    migration = _migration_module()
    with sqlite_engine.connect() as connection:
        _pre_upgrade_tables(connection)
        _seed_upgrade_fixture(connection)
        _run_migration(connection, migration, "upgrade")

        schema = inspect(connection)
        for table_name in (
            "learning_paths",
            "stage_attempts",
            "ai_interactions",
            "mastery_inheritance_reviews",
            "mastery_inheritance_review_dispositions",
            "mastery_inheritance_recheck_assignment_runs",
            "mastery_inheritance_recheck_assignments",
        ):
            column = {
                item["name"]: item
                for item in schema.get_columns(table_name)
            }["course_path_binding_id"]
            assert column["nullable"] is True
            assert [
                (
                    tuple(item["constrained_columns"]),
                    item["referred_table"],
                    tuple(item["referred_columns"]),
                    item["options"].get("ondelete"),
                )
                for item in schema.get_foreign_keys(table_name)
                if item["name"]
                == {
                    "learning_paths": "fk_learning_paths_path_binding",
                    "stage_attempts": "fk_stage_attempts_path_binding",
                    "ai_interactions": "fk_ai_interactions_path_binding",
                    "mastery_inheritance_reviews": "fk_mir_review_path_binding",
                    "mastery_inheritance_review_dispositions": "fk_mird_path_binding",
                    "mastery_inheritance_recheck_assignment_runs": "fk_mira_runs_path_binding",
                    "mastery_inheritance_recheck_assignments": "fk_mira_assignments_path_binding",
                }[table_name]
            ] == [
                (
                    ("course_path_binding_id",),
                    "course_path_content_bindings",
                    ("id",),
                    "RESTRICT",
                )
            ]

        index_sql = {
            table_name: {
                str(row[0]): str(row[1])
                for row in connection.execute(
                    text(
                        "SELECT name, sql FROM sqlite_master "
                        "WHERE type = 'index' AND tbl_name = :table_name AND sql IS NOT NULL"
                    ),
                    {"table_name": table_name},
                )
            }
            for table_name in (
                "learning_paths",
                "stage_attempts",
                "ai_interactions",
                "mastery_inheritance_reviews",
                "mastery_inheritance_review_dispositions",
                "mastery_inheritance_recheck_assignment_runs",
                "mastery_inheritance_recheck_assignments",
            )
        }
        assert index_sql["learning_paths"] == {
            "ix_learning_paths_course_path_binding_id": (
                "CREATE INDEX ix_learning_paths_course_path_binding_id "
                "ON learning_paths (course_path_binding_id)"
            ),
            "uq_learning_paths_bound_generation": (
                "CREATE UNIQUE INDEX uq_learning_paths_bound_generation ON learning_paths "
                "(user_id, course_id, course_path_binding_id, path_type) "
                "WHERE course_path_binding_id IS NOT NULL"
            ),
            "uq_learning_paths_unbound_legacy": (
                "CREATE UNIQUE INDEX uq_learning_paths_unbound_legacy ON learning_paths "
                "(user_id, course_id, content_version_id, path_type) "
                "WHERE course_path_binding_id IS NULL"
            ),
        }
        assert index_sql["stage_attempts"] == {
            "ix_stage_attempts_course_path_binding_id": (
                "CREATE INDEX ix_stage_attempts_course_path_binding_id "
                "ON stage_attempts (course_path_binding_id)"
            ),
            "uq_stage_attempts_bound_generation_budget": (
                "CREATE UNIQUE INDEX uq_stage_attempts_bound_generation_budget "
                "ON stage_attempts (user_id, course_id, course_path_binding_id, "
                "path_type, stage_source_id, attempt_number) "
                "WHERE course_path_binding_id IS NOT NULL"
            ),
            "uq_stage_attempts_unbound_legacy_budget": (
                "CREATE UNIQUE INDEX uq_stage_attempts_unbound_legacy_budget "
                "ON stage_attempts (user_id, course_id, content_version_id, path_type, "
                "stage_source_id, attempt_number) WHERE course_path_binding_id IS NULL"
            ),
        }
        assert index_sql["ai_interactions"] == {
            "ix_ai_interactions_course_path_binding_id": (
                "CREATE INDEX ix_ai_interactions_course_path_binding_id "
                "ON ai_interactions (course_path_binding_id)"
            )
        }
        assert index_sql["mastery_inheritance_reviews"] == {
            "ix_mir_reviews_course_path_binding_id": (
                "CREATE INDEX ix_mir_reviews_course_path_binding_id "
                "ON mastery_inheritance_reviews (course_path_binding_id)"
            ),
            "uq_mir_reviews_bound_generation_key": (
                "CREATE UNIQUE INDEX uq_mir_reviews_bound_generation_key "
                "ON mastery_inheritance_reviews (review_key, course_path_binding_id) "
                "WHERE course_path_binding_id IS NOT NULL"
            ),
            "uq_mir_reviews_unbound_legacy_key": (
                "CREATE UNIQUE INDEX uq_mir_reviews_unbound_legacy_key "
                "ON mastery_inheritance_reviews (review_key) "
                "WHERE course_path_binding_id IS NULL"
            ),
        }
        assert index_sql["mastery_inheritance_review_dispositions"] == {
            "ix_mird_course_path_binding_id": (
                "CREATE INDEX ix_mird_course_path_binding_id "
                "ON mastery_inheritance_review_dispositions (course_path_binding_id)"
            )
        }
        assert index_sql["mastery_inheritance_recheck_assignment_runs"] == {
            "ix_mira_runs_course_path_binding_id": (
                "CREATE INDEX ix_mira_runs_course_path_binding_id "
                "ON mastery_inheritance_recheck_assignment_runs (course_path_binding_id)"
            )
        }
        assert index_sql["mastery_inheritance_recheck_assignments"] == {
            "ix_mira_assignments_course_path_binding_id": (
                "CREATE INDEX ix_mira_assignments_course_path_binding_id "
                "ON mastery_inheritance_recheck_assignments (course_path_binding_id)"
            )
        }
        assert connection.execute(
            text(
                "SELECT id, user_id, content_version_id, course_id, purpose, "
                "course_path_binding_id FROM ai_interactions"
            )
        ).one() == (
            "legacy-interaction",
            "qa-user",
            "current-version",
            "current-course",
            "legacy-qa",
            None,
        )
        assert connection.execute(
            text("SELECT id, interaction_id, evidence_id FROM ai_citations")
        ).one() == ("legacy-citation", "legacy-interaction", "evidence-1")
        assert connection.execute(
            text(
                "SELECT course_path_binding_id FROM mastery_inheritance_reviews "
                "WHERE id = 'legacy-review'"
            )
        ).scalar_one() is None
        assert connection.execute(
            text(
                "SELECT course_path_binding_id FROM "
                "mastery_inheritance_review_dispositions "
                "WHERE id = 'legacy-disposition'"
            )
        ).scalar_one() is None
        assert {
            constraint["name"]: tuple(constraint["column_names"])
            for constraint in schema.get_unique_constraints("mastery_inheritance_reviews")
        } == {
            "uq_mir_review_chain_key": ("id", "binding_chain_key"),
        }
        assert any(
            tuple(foreign_key["constrained_columns"])
            == ("review_id", "review_binding_key")
            and foreign_key["referred_table"] == "mastery_inheritance_reviews"
            and tuple(foreign_key["referred_columns"])
            == ("id", "binding_chain_key")
            and foreign_key["options"].get("ondelete") == "CASCADE"
            for foreign_key in schema.get_foreign_keys(
                "mastery_inheritance_review_dispositions"
            )
        )
        assert connection.scalar(text("SELECT COUNT(*) FROM stage_attempts")) == 9
        assert connection.scalar(
            text(
                "SELECT COUNT(*) FROM stage_attempts "
                "WHERE course_path_binding_id IS NULL"
            )
        ) == 6
        assert connection.execute(
            text(
                "SELECT course_path_binding_id "
                "FROM mastery_inheritance_recheck_assignment_runs WHERE id = 'legacy-run'"
            )
        ).scalar_one() is None
        assert connection.execute(
            text(
                "SELECT course_path_binding_id "
                "FROM mastery_inheritance_recheck_assignments WHERE id = 'legacy-assignment'"
            )
        ).scalar_one() is None
        assert connection.execute(
            text(
                "SELECT session_id, user_id, course_id, content_version_id, path_type, "
                "stage_source_id, attempt_number, course_path_binding_id "
                "FROM stage_attempts WHERE id = 'exam-attempt'"
            )
        ).one() == (
            "exam-session",
            "qa-user",
            "current-course",
            "current-version",
            "exam_408",
            "STG-exam-recovery",
            2,
            "exam-binding",
        )


def test_review_generation_bindings_restrict_and_match_parent(
    sqlite_engine: Engine,
) -> None:
    migration = _migration_module()
    with sqlite_engine.connect() as connection:
        _pre_upgrade_tables(connection)
        _seed_upgrade_fixture(connection)
        _run_migration(connection, migration, "upgrade")

        binding_id = _binding_id(connection)
        connection.execute(
            text(
                "INSERT INTO course_path_content_bindings "
                "(id, course_id, path_type, content_version_id, status, bound_at) "
                "VALUES ('review-draft-binding', 'current-course', 'course_current', "
                "'current-version', 'draft', CURRENT_TIMESTAMP)"
            )
        )
        review_sql = text(
            "INSERT INTO mastery_inheritance_reviews "
            "(id, review_key, course_id, course_path_binding_id, "
            "source_content_version_id, target_content_version_id, "
            "target_knowledge_point_source_id, reason_code, rule_version, status, "
            "created_at, reviewed_at) VALUES "
            "(:id, :review_key, 'current-course', :binding_id, 'old-version', "
            "'current-version', 'KP-recheck', 'review', 'v1', 'acknowledged', "
            "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
        )
        connection.execute(
            review_sql,
            {"id": "bound-review", "review_key": "bound-review-key", "binding_id": binding_id},
        )
        disposition_sql = text(
            "INSERT INTO mastery_inheritance_review_dispositions "
            "(id, review_id, course_id, course_path_binding_id, client_event_id, action, "
            "decided_at) VALUES "
            "(:id, 'bound-review', 'current-course', :binding_id, :event_id, 'none', "
            "CURRENT_TIMESTAMP)"
        )
        connection.execute(
            disposition_sql,
            {"id": "matching-disposition", "binding_id": binding_id, "event_id": "match"},
        )
        with pytest.raises(IntegrityError):
            connection.execute(
                disposition_sql,
                {"id": "null-disposition", "binding_id": None, "event_id": "null"},
            )
        with pytest.raises(IntegrityError):
            connection.execute(
                disposition_sql,
                {
                    "id": "mismatched-disposition",
                    "binding_id": "review-draft-binding",
                    "event_id": "mismatch",
                },
            )
        connection.execute(
            review_sql,
            {
                "id": binding_id,
                "review_key": "collision-review-key",
                "binding_id": None,
            },
        )
        with pytest.raises(IntegrityError):
            connection.execute(
                text(
                    "INSERT INTO mastery_inheritance_review_dispositions "
                    "(id, review_id, course_id, course_path_binding_id, client_event_id, "
                    "action, decided_at) VALUES "
                    "('collision-disposition', :review_id, 'current-course', "
                    ":binding_id, 'collision', 'none', CURRENT_TIMESTAMP)"
                ),
                {"review_id": binding_id, "binding_id": binding_id},
            )
        run_sql = text(
            "INSERT INTO mastery_inheritance_recheck_assignment_runs "
            "(id, review_disposition_id, course_id, course_path_binding_id, "
            "target_content_version_id, target_knowledge_point_source_id, stage_source_id, "
            "client_event_id, due_at, status, eligible_learner_count, "
            "assigned_learner_count, created_at) VALUES "
            "(:id, 'matching-disposition', 'current-course', :binding_id, "
            "'current-version', 'KP-recheck', 'STG-recheck', :event_id, "
            "CURRENT_TIMESTAMP, 'assigned', 1, 1, CURRENT_TIMESTAMP)"
        )
        with pytest.raises(IntegrityError):
            connection.execute(
                run_sql,
                {"id": "null-run", "binding_id": None, "event_id": "null-run"},
            )
        with pytest.raises(IntegrityError):
            connection.execute(
                run_sql,
                {
                    "id": "mismatched-run",
                    "binding_id": "review-draft-binding",
                    "event_id": "mismatched-run",
                },
            )
        connection.execute(
            run_sql,
            {"id": "matching-run", "binding_id": binding_id, "event_id": "match-run"},
        )
        assignment_sql = text(
            "INSERT INTO mastery_inheritance_recheck_assignments "
            "(id, assignment_run_id, user_id, course_id, course_path_binding_id, "
            "target_content_version_id, target_knowledge_point_source_id, stage_source_id, "
            "status, assigned_at) VALUES "
            "(:id, 'matching-run', 'qa-user', 'current-course', :binding_id, "
            "'current-version', 'KP-recheck', 'STG-recheck', 'assigned', "
            "CURRENT_TIMESTAMP)"
        )
        with pytest.raises(IntegrityError):
            connection.execute(assignment_sql, {"id": "null-assignment", "binding_id": None})
        with pytest.raises(IntegrityError):
            connection.execute(
                assignment_sql,
                {"id": "mismatched-assignment", "binding_id": "review-draft-binding"},
            )
        connection.execute(
            assignment_sql,
            {"id": "matching-assignment", "binding_id": binding_id},
        )
        assert connection.execute(
            text(
                "SELECT course_path_binding_id, binding_chain_key "
                "FROM mastery_inheritance_reviews WHERE id = 'legacy-review'"
            )
        ).one() == (None, "l:legacy-review")
        assert connection.execute(
            text(
                "SELECT course_path_binding_id, review_binding_key, binding_chain_key "
                "FROM mastery_inheritance_review_dispositions "
                "WHERE id = 'legacy-disposition'"
            )
        ).one() == (None, "l:legacy-review", "l:legacy-disposition")
        assert connection.execute(
            text(
                "SELECT course_path_binding_id, disposition_binding_key, binding_chain_key "
                "FROM mastery_inheritance_recheck_assignment_runs WHERE id = 'legacy-run'"
            )
        ).one() == (None, "l:legacy-disposition", "l:legacy-run")
        assert connection.execute(
            text(
                "SELECT course_path_binding_id, run_binding_key "
                "FROM mastery_inheritance_recheck_assignments WHERE id = 'legacy-assignment'"
            )
        ).one() == (None, "l:legacy-run")
        with pytest.raises(IntegrityError):
            connection.execute(
                text(
                    "DELETE FROM course_path_content_bindings WHERE id = :binding_id"
                ),
                {"binding_id": binding_id},
            )


def test_review_keys_are_unique_per_generation_and_for_legacy_null_rows(
    sqlite_engine: Engine,
) -> None:
    migration = _migration_module()
    with sqlite_engine.connect() as connection:
        _pre_upgrade_tables(connection)
        _seed_upgrade_fixture(connection)
        _run_migration(connection, migration, "upgrade")
        binding_id = _binding_id(connection)
        connection.execute(
            text(
                "INSERT INTO course_path_content_bindings "
                "(id, course_id, path_type, content_version_id, status, bound_at) "
                "VALUES ('review-generation-a2', 'current-course', 'course_current', "
                "'current-version', 'draft', CURRENT_TIMESTAMP)"
            )
        )
        review_sql = text(
            "INSERT INTO mastery_inheritance_reviews "
            "(id, review_key, course_id, course_path_binding_id, "
            "source_content_version_id, target_content_version_id, "
            "target_knowledge_point_source_id, reason_code, rule_version, status, "
            "created_at, reviewed_at) VALUES "
            "(:id, :review_key, 'current-course', :binding_id, 'old-version', "
            "'current-version', 'KP-recheck', 'review', 'v1', 'acknowledged', "
            "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
        )
        connection.execute(
            review_sql,
            {"id": "review-a1", "review_key": "generation-key", "binding_id": binding_id},
        )
        connection.execute(
            review_sql,
            {
                "id": "review-a2",
                "review_key": "generation-key",
                "binding_id": "review-generation-a2",
            },
        )
        with pytest.raises(IntegrityError):
            connection.execute(
                review_sql,
                {
                    "id": "review-a1-duplicate",
                    "review_key": "generation-key",
                    "binding_id": binding_id,
                },
            )
        connection.execute(
            review_sql,
            {"id": "legacy-key", "review_key": "generation-key", "binding_id": None},
        )
        with pytest.raises(IntegrityError):
            connection.execute(
                review_sql,
                {
                    "id": "legacy-key-duplicate",
                    "review_key": "generation-key",
                    "binding_id": None,
                },
            )


def test_stage_attempt_generation_indexes_allow_distinct_bindings_only(
    sqlite_engine: Engine,
) -> None:
    migration = _migration_module()
    with sqlite_engine.connect() as connection:
        _pre_upgrade_tables(connection)
        _seed_upgrade_fixture(connection)
        _run_migration(connection, migration, "upgrade")
        active_binding_id = _binding_id(connection)
        connection.execute(
            text(
                "INSERT INTO course_path_content_bindings "
                "(id, course_id, path_type, content_version_id, status, bound_at) "
                "VALUES ('same-version-stage-draft', 'current-course', 'course_current', "
                "'current-version', 'draft', CURRENT_TIMESTAMP)"
            )
        )
        attempt_sql = text(
            "INSERT INTO stage_attempts "
            "(id, session_id, user_id, course_id, content_version_id, "
            "course_path_binding_id, path_type, stage_source_id, attempt_number) VALUES "
            "(:id, 'final-session', 'qa-user', 'current-course', 'current-version', "
            ":binding_id, 'final_review', 'STG-generation', 1)"
        )
        connection.execute(
            attempt_sql,
            {"id": "a1-generation", "binding_id": active_binding_id},
        )
        connection.execute(
            attempt_sql,
            {"id": "a2-generation", "binding_id": "same-version-stage-draft"},
        )
        with pytest.raises(IntegrityError):
            connection.execute(
                attempt_sql,
                {"id": "a1-generation-duplicate", "binding_id": active_binding_id},
            )
        with pytest.raises(IntegrityError):
            connection.execute(
                text(
                    "INSERT INTO stage_attempts "
                    "(id, session_id, user_id, course_id, content_version_id, "
                    "path_type, stage_source_id, attempt_number) VALUES "
                    "('legacy-duplicate', 'conflicting-session', 'qa-user', "
                    "'current-course', 'current-version', 'final_review', "
                    "'STG-conflict', 1)"
                )
            )


def test_derived_state_backfill_requires_exact_attempt_scope(
    sqlite_engine: Engine,
) -> None:
    migration = _migration_module()
    with sqlite_engine.connect() as connection:
        _pre_upgrade_tables(connection)
        _seed_upgrade_fixture(connection)
        _run_migration(connection, migration, "upgrade")

        binding_id = _binding_id(connection)
        for table_name, exact_id, mismatched_ids, null_id in (
            (
                "mastery_states",
                "mastery-exact",
                ("mastery-mismatched", "mastery-session-mismatched"),
                "mastery-null",
            ),
            (
                "wrong_book_entries",
                "wrong-exact",
                ("wrong-mismatched", "wrong-session-mismatched"),
                None,
            ),
        ):
            assert connection.scalar(
                text(
                    f"SELECT course_path_binding_id FROM {table_name} "
                    "WHERE id = :id"
                ),
                {"id": exact_id},
            ) == binding_id
            for mismatched_id in mismatched_ids:
                assert connection.scalar(
                    text(
                        f"SELECT course_path_binding_id FROM {table_name} "
                        "WHERE id = :id"
                    ),
                    {"id": mismatched_id},
                ) is None
            if null_id is not None:
                assert connection.scalar(
                    text(
                        f"SELECT course_path_binding_id FROM {table_name} "
                        "WHERE id = :id"
                    ),
                    {"id": null_id},
                ) is None
        assert connection.scalar(
            text(
                "SELECT course_path_binding_id FROM review_schedules "
                "WHERE id = 'review-legacy'"
            )
        ) is None


@pytest.mark.parametrize(
    ("table_name", "identity_column", "identity_value"),
    [
        ("mastery_states", "knowledge_point_source_id", "KP-generation"),
        ("wrong_book_entries", "question_source_id", "Q-generation"),
        ("review_schedules", "knowledge_point_source_id", "KP-generation"),
    ],
)
def test_derived_state_generation_indexes_and_restrict_fk(
    sqlite_engine: Engine,
    table_name: str,
    identity_column: str,
    identity_value: str,
) -> None:
    migration = _migration_module()
    with sqlite_engine.connect() as connection:
        _pre_upgrade_tables(connection)
        _seed_upgrade_fixture(connection)
        _run_migration(connection, migration, "upgrade")
        active_binding_id = _binding_id(connection)
        draft_binding_id = f"{table_name}-draft-binding"
        connection.execute(
            text(
                "INSERT INTO course_path_content_bindings "
                "(id, course_id, path_type, content_version_id, status, bound_at) "
                "VALUES (:id, 'current-course', 'course_current', "
                "'current-version', 'draft', CURRENT_TIMESTAMP)"
            ),
            {"id": draft_binding_id},
        )
        attempt_columns = ", last_attempt_id" if table_name == "wrong_book_entries" else ""
        attempt_values = ", 'exact-question-attempt'" if attempt_columns else ""
        insert_sql = text(
            f"INSERT INTO {table_name} "
            f"(id, user_id, course_id, content_version_id, course_path_binding_id, "
            f"{identity_column}{attempt_columns}) VALUES "
            "(:id, 'qa-user', 'current-course', 'current-version', :binding_id, "
            f":identity_value{attempt_values})"
        )
        values = {"identity_value": identity_value}
        connection.execute(
            insert_sql,
            {**values, "id": "generation-a1", "binding_id": active_binding_id},
        )
        connection.execute(
            insert_sql,
            {**values, "id": "generation-a2", "binding_id": draft_binding_id},
        )
        with pytest.raises(IntegrityError):
            connection.execute(
                insert_sql,
                {**values, "id": "generation-a1-duplicate", "binding_id": active_binding_id},
            )
        legacy_columns = (
            "id, user_id, course_id, content_version_id, "
            f"{identity_column}{attempt_columns}"
        )
        legacy_values = (
            ":id, 'qa-user', 'current-course', 'current-version', "
            f":identity_value{attempt_values}"
        )
        legacy_sql = text(
            f"INSERT INTO {table_name} ({legacy_columns}) VALUES ({legacy_values})"
        )
        connection.execute(legacy_sql, {**values, "id": "legacy-generation"})
        with pytest.raises(IntegrityError):
            connection.execute(legacy_sql, {**values, "id": "legacy-duplicate"})
        with pytest.raises(IntegrityError):
            connection.execute(
                text(
                    "DELETE FROM course_path_content_bindings WHERE id = :binding_id"
                ),
                {"binding_id": draft_binding_id},
            )


def test_upgrade_creates_scoped_review_qa_authorizations(
    sqlite_engine: Engine,
) -> None:
    migration = _migration_module()
    with sqlite_engine.connect() as connection:
        _pre_upgrade_tables(connection)
        _seed_upgrade_fixture(connection)
        _run_migration(connection, migration, "upgrade")

        binding_id = _binding_id(connection)
        authorization_sql = text(
            "INSERT INTO content_review_qa_authorizations "
            "(id, user_id, course_id, course_path_binding_id, content_version_id, "
            "intended_delta_sha256, expires_at, status) VALUES "
            "(:id, :user_id, :course_id, :binding_id, :version_id, "
            ":delta, CURRENT_TIMESTAMP, :status)"
        )
        values = {
            "id": "qa-active",
            "user_id": "qa-user",
            "course_id": "current-course",
            "binding_id": binding_id,
            "version_id": "current-version",
            "delta": "a" * 64,
            "status": "active",
        }
        connection.execute(authorization_sql, values)
        with pytest.raises(IntegrityError):
            connection.execute(authorization_sql, {**values, "id": "qa-duplicate"})
        connection.execute(
            authorization_sql,
            {**values, "id": "qa-revoked", "status": "revoked"},
        )
        connection.execute(
            authorization_sql,
            {**values, "id": "qa-expired", "status": "expired"},
        )
        connection.execute(
            authorization_sql,
            {**values, "id": "qa-other-user", "user_id": "other-user"},
        )
        second_binding_id = _course_current_binding_id(
            connection,
            "second-current-course",
        )
        connection.execute(
            authorization_sql,
            {
                **values,
                "id": "qa-second-binding",
                "binding_id": second_binding_id,
                "course_id": "second-current-course",
                "version_id": "second-current-version",
            },
        )
        with pytest.raises(IntegrityError):
            connection.execute(
                authorization_sql,
                {**values, "id": "qa-invalid-status", "status": "pending"},
            )
        with pytest.raises(IntegrityError):
            connection.execute(
                authorization_sql,
                {
                    **values,
                    "id": "qa-wrong-user",
                    "user_id": "missing-user",
                    "status": "expired",
                },
            )
        with pytest.raises(IntegrityError):
            connection.execute(
                authorization_sql,
                {
                    **values,
                    "id": "qa-wrong-scope",
                    "course_id": "no-pointer-course",
                    "status": "expired",
                },
            )
        columns = {
            item["name"]: item
            for item in inspect(connection).get_columns(
                "content_review_qa_authorizations"
            )
        }
        assert set(columns) == {
            "id",
            "user_id",
            "course_id",
            "course_path_binding_id",
            "content_version_id",
            "intended_delta_sha256",
            "expires_at",
            "status",
        }
        assert columns["expires_at"]["nullable"] is False
        assert {
            (tuple(item["constrained_columns"]), item["referred_table"],
             tuple(item["referred_columns"]), item["options"].get("ondelete"))
            for item in inspect(connection).get_foreign_keys(
                "content_review_qa_authorizations"
            )
        } == {
            (("user_id",), "users", ("id",), "RESTRICT"),
            (("course_id",), "courses", ("id",), "RESTRICT"),
            (("course_path_binding_id",), "course_path_content_bindings", ("id",), "RESTRICT"),
            (("content_version_id",), "content_versions", ("id",), "RESTRICT"),
            (
                ("course_path_binding_id", "course_id", "content_version_id"),
                "course_path_content_bindings",
                ("id", "course_id", "content_version_id"),
                "RESTRICT",
            ),
        }
        assert {
            item["sqltext"]
            for item in inspect(connection).get_check_constraints(
                "content_review_qa_authorizations"
            )
        } == {"status IN ('active', 'revoked', 'expired')"}


def test_downgrade_tolerates_missing_future_prepared_tables(
    sqlite_engine: Engine,
) -> None:
    migration = _migration_module()
    with sqlite_engine.connect() as connection:
        _pre_upgrade_tables(connection)
        _seed_upgrade_fixture(connection)
        _run_migration(connection, migration, "upgrade")

        connection.execute(text("CREATE TABLE release_consumptions (id TEXT PRIMARY KEY)"))
        assert migration._has_transition_consumption(connection) is False


def test_safe_downgrade_removes_only_course_current_schema_and_bindings(
    sqlite_engine: Engine,
) -> None:
    migration = _migration_module()
    with sqlite_engine.connect() as connection:
        _pre_upgrade_tables(connection)
        _seed_upgrade_fixture(connection)
        _run_migration(connection, migration, "upgrade")
        _clear_task_one_binding_references(connection)

        _run_migration(connection, migration, "downgrade")

        schema = inspect(connection)
        assert connection.scalar(text("PRAGMA foreign_keys")) == 1
        assert any(
            row[2] == "course_path_content_bindings"
            and row[3] == "course_path_binding_id"
            and row[6] == "RESTRICT"
            for row in connection.execute(
                text("PRAGMA foreign_key_list(learning_sessions)")
            )
        )
        assert "content_review_qa_authorizations" not in schema.get_table_names()
        for table_name in (
            "mastery_inheritance_reviews",
            "mastery_inheritance_review_dispositions",
        ):
            assert "course_path_binding_id" not in {
                column["name"] for column in schema.get_columns(table_name)
            }
            assert not any(
                "course_path_binding_id" in foreign_key["constrained_columns"]
                for foreign_key in schema.get_foreign_keys(table_name)
            )
        assert {
            constraint["name"]: tuple(constraint["column_names"])
            for constraint in schema.get_unique_constraints("mastery_inheritance_reviews")
        } == {"uq_mastery_inheritance_reviews_key": ("review_key",)}
        assert {
            constraint["name"]: tuple(constraint["column_names"])
            for constraint in schema.get_unique_constraints("learning_paths")
        } == {
            "uq_learning_paths_user_course_version_path": (
                "user_id",
                "course_id",
                "content_version_id",
                "path_type",
            )
        }
        assert {
            constraint["name"]: tuple(constraint["column_names"])
            for constraint in schema.get_unique_constraints("stage_attempts")
        } == {
            "uq_stage_attempts_path_budget": (
                "user_id",
                "course_id",
                "content_version_id",
                "path_type",
                "stage_source_id",
                "attempt_number",
            )
        }
        assert {
            table_name: {
                constraint["name"]: tuple(constraint["column_names"])
                for constraint in schema.get_unique_constraints(table_name)
            }
            for table_name in ("mastery_states", "wrong_book_entries", "review_schedules")
        } == {
            "mastery_states": {
                "uq_mastery_states_user_id": (
                    "user_id",
                    "course_id",
                    "content_version_id",
                    "knowledge_point_source_id",
                )
            },
            "wrong_book_entries": {
                "uq_wrong_book_entries_user_course_content_question": (
                    "user_id",
                    "course_id",
                    "content_version_id",
                    "question_source_id",
                )
            },
            "review_schedules": {
                "uq_review_schedules_course_point": (
                    "user_id",
                    "course_id",
                    "content_version_id",
                    "knowledge_point_source_id",
                )
            },
        }
        assert {
            table_name: {
                item["name"]
                for item in schema.get_columns(table_name)
            }
            for table_name in (
                "learning_paths",
                "stage_attempts",
                "ai_interactions",
                "mastery_states",
                "wrong_book_entries",
                "review_schedules",
                "mastery_inheritance_recheck_assignment_runs",
                "mastery_inheritance_recheck_assignments",
            )
        } == {
            "learning_paths": {
                "id",
                "user_id",
                "course_id",
                "content_version_id",
                "path_type",
                "status",
            },
            "stage_attempts": {
                "id",
                "session_id",
                "user_id",
                "course_id",
                "content_version_id",
                "path_type",
                "stage_source_id",
                "attempt_number",
            },
            "ai_interactions": {
                "id",
                "user_id",
                "content_version_id",
                "course_id",
                "purpose",
            },
            "mastery_states": {
                "id",
                "user_id",
                "course_id",
                "content_version_id",
                "knowledge_point_source_id",
                "last_attempt_id",
            },
            "wrong_book_entries": {
                "id",
                "user_id",
                "course_id",
                "content_version_id",
                "question_source_id",
                "last_attempt_id",
            },
            "review_schedules": {
                "id",
                "user_id",
                "course_id",
                "content_version_id",
                "knowledge_point_source_id",
            },
            "mastery_inheritance_recheck_assignment_runs": {
                "id",
                "review_disposition_id",
                "course_id",
                "target_content_version_id",
                "target_knowledge_point_source_id",
                "stage_source_id",
                "client_event_id",
                "due_at",
                "status",
                "eligible_learner_count",
                "assigned_learner_count",
                "assigned_by_user_id",
                "created_at",
            },
            "mastery_inheritance_recheck_assignments": {
                "id",
                "assignment_run_id",
                "user_id",
                "course_id",
                "target_content_version_id",
                "target_knowledge_point_source_id",
                "stage_source_id",
                "status",
                "assigned_at",
                "completed_at",
                "completion_attempt_id",
                "cancelled_at",
                "cancellation_reason_code",
            },
        }
        assert all(
            not any(
                item["constrained_columns"] == ["course_path_binding_id"]
                for item in schema.get_foreign_keys(table_name)
            )
            for table_name in (
                "learning_paths",
                "stage_attempts",
                "ai_interactions",
                "mastery_states",
                "wrong_book_entries",
                "review_schedules",
                "mastery_inheritance_recheck_assignment_runs",
                "mastery_inheritance_recheck_assignments",
            )
        )
        assert all(
            not any(
                item["name"]
                in {
                    "uq_learning_paths_bound_generation",
                    "uq_learning_paths_unbound_legacy",
                    "uq_stage_attempts_bound_generation_budget",
                    "uq_stage_attempts_unbound_legacy_budget",
                    "ix_learning_paths_course_path_binding_id",
                    "ix_stage_attempts_course_path_binding_id",
                    "ix_ai_interactions_course_path_binding_id",
                    "uq_mastery_states_bound_generation",
                    "uq_mastery_states_unbound_legacy",
                    "ix_mastery_states_course_path_binding_id",
                    "uq_wrong_book_entries_bound_generation",
                    "uq_wrong_book_entries_unbound_legacy",
                    "ix_wrong_book_entries_course_path_binding_id",
                    "uq_review_schedules_bound_generation",
                    "uq_review_schedules_unbound_legacy",
                    "ix_review_schedules_course_path_binding_id",
                    "ix_mira_runs_course_path_binding_id",
                    "ix_mira_assignments_course_path_binding_id",
                }
                for item in schema.get_indexes(table_name)
            )
            for table_name in (
                "learning_paths",
                "stage_attempts",
                "ai_interactions",
                "mastery_states",
                "wrong_book_entries",
                "review_schedules",
                "mastery_inheritance_recheck_assignment_runs",
                "mastery_inheritance_recheck_assignments",
            )
        )
        assert connection.execute(
            text(
                "SELECT id, last_attempt_id FROM mastery_states "
                "ORDER BY id"
            )
        ).all() == [
            ("mastery-exact", "exact-question-attempt"),
            ("mastery-mismatched", "mismatched-question-attempt"),
            ("mastery-null", None),
            ("mastery-session-mismatched", "session-mismatched-question-attempt"),
        ]
        assert connection.execute(
            text(
                "SELECT id, last_attempt_id FROM wrong_book_entries "
                "ORDER BY id"
            )
        ).all() == [
            ("wrong-exact", "exact-question-attempt"),
            ("wrong-mismatched", "mismatched-question-attempt"),
            ("wrong-session-mismatched", "session-mismatched-question-attempt"),
        ]
        assert connection.execute(
            text(
                "SELECT id, knowledge_point_source_id FROM review_schedules"
            )
        ).one() == ("review-legacy", "KP-review")
        assert connection.execute(
            text(
                "SELECT id, review_disposition_id, course_id, target_content_version_id "
                "FROM mastery_inheritance_recheck_assignment_runs"
            )
        ).one() == (
            "legacy-run",
            "legacy-disposition",
            "current-course",
            "current-version",
        )
        assert connection.execute(
            text(
                "SELECT id, assignment_run_id, user_id, course_id, target_content_version_id "
                "FROM mastery_inheritance_recheck_assignments"
            )
        ).one() == (
            "legacy-assignment",
            "legacy-run",
            "qa-user",
            "current-course",
            "current-version",
        )
        assert "uq_course_path_content_bindings_scope" not in {
            constraint["name"]
            for constraint in schema.get_unique_constraints(
                "course_path_content_bindings"
            )
        }
        assert connection.scalar(
            text(
                "SELECT COUNT(*) FROM course_path_content_bindings "
                "WHERE path_type = 'course_current'"
            )
        ) == 0
        assert connection.scalar(
            text(
                "SELECT COUNT(*) FROM course_path_content_bindings "
                "WHERE id = 'exam-binding' AND path_type = 'exam_408'"
            )
        ) == 1
        assert connection.execute(
            text(
                "SELECT id, user_id, content_version_id, course_id, purpose "
                "FROM ai_interactions"
            )
        ).one() == (
            "legacy-interaction",
            "qa-user",
            "current-version",
            "current-course",
            "legacy-qa",
        )
        assert connection.execute(
            text("SELECT id, interaction_id, evidence_id FROM ai_citations")
        ).one() == ("legacy-citation", "legacy-interaction", "evidence-1")
        assert connection.scalar(text("SELECT COUNT(*) FROM stage_attempts")) == 9
        with pytest.raises(IntegrityError):
            connection.execute(
                text(
                    "INSERT INTO course_path_content_bindings "
                    "(id, course_id, path_type, content_version_id, status, bound_at) "
                    "VALUES ('unsupported-after-downgrade', 'current-course', "
                    "'course_current', 'current-version', 'active', CURRENT_TIMESTAMP)"
                )
            )


def test_downgrade_refuses_bound_course_current_session(
    sqlite_engine: Engine,
) -> None:
    migration = _migration_module()
    with sqlite_engine.connect() as connection:
        _pre_upgrade_tables(connection)
        _seed_upgrade_fixture(connection)
        _run_migration(connection, migration, "upgrade")
        _clear_task_one_binding_references(
            connection,
            except_session_id="beginner-session",
        )
        assert connection.execute(
            text(
                "SELECT id, course_path_binding_id FROM learning_sessions "
                "WHERE course_path_binding_id IS NOT NULL"
            )
        ).one() == ("beginner-session", _binding_id(connection))

        with pytest.raises(RuntimeError, match="course_current_generation_downgrade_unsafe"):
            _run_migration(connection, migration, "downgrade")


@pytest.mark.parametrize(
    ("table_name", "row_id"),
    [
        ("mastery_inheritance_reviews", "legacy-review"),
        ("mastery_inheritance_review_dispositions", "legacy-disposition"),
    ],
)
def test_downgrade_refuses_review_binding_before_schema_drop(
    sqlite_engine: Engine,
    table_name: str,
    row_id: str,
) -> None:
    migration = _migration_module()
    with sqlite_engine.connect() as connection:
        _pre_upgrade_tables(connection)
        _seed_upgrade_fixture(connection)
        _run_migration(connection, migration, "upgrade")
        _clear_task_one_binding_references(connection)
        binding_id = _binding_id(connection)
        if table_name in {
            "mastery_inheritance_reviews",
            "mastery_inheritance_review_dispositions",
        }:
            connection.commit()
            connection.execute(text("PRAGMA foreign_keys=OFF"))
        connection.execute(
            text(
                f"UPDATE {table_name} SET course_path_binding_id = :binding_id "
                "WHERE id = :row_id"
            ),
            {"binding_id": binding_id, "row_id": row_id},
        )
        if table_name in {
            "mastery_inheritance_reviews",
            "mastery_inheritance_review_dispositions",
        }:
            connection.commit()
            connection.execute(text("PRAGMA foreign_keys=ON"))

        with pytest.raises(RuntimeError, match="course_current_generation_downgrade_unsafe"):
            _run_migration(connection, migration, "downgrade")

        assert "course_path_binding_id" in {
            column["name"] for column in inspect(connection).get_columns(table_name)
        }
        assert connection.scalar(
            text(
                f"SELECT course_path_binding_id FROM {table_name} "
                "WHERE id = :row_id"
            ),
            {"row_id": row_id},
        ) == binding_id


@pytest.mark.parametrize(
    ("table_name", "row_id"),
    [
        ("learning_paths", "exam-path"),
        ("stage_attempts", "exam-attempt"),
        ("ai_interactions", "legacy-interaction"),
        ("mastery_states", "mastery-exact"),
        ("wrong_book_entries", "wrong-exact"),
        ("review_schedules", "review-legacy"),
        ("mastery_inheritance_recheck_assignment_runs", "legacy-run"),
        ("mastery_inheritance_recheck_assignments", "legacy-assignment"),
    ],
)
def test_downgrade_refuses_any_bound_task_one_identity_before_schema_drop(
    sqlite_engine: Engine,
    table_name: str,
    row_id: str,
) -> None:
    migration = _migration_module()
    with sqlite_engine.connect() as connection:
        _pre_upgrade_tables(connection)
        _seed_upgrade_fixture(connection)
        _run_migration(connection, migration, "upgrade")
        connection.execute(
            text(
                "UPDATE learning_sessions SET course_path_binding_id = NULL "
                "WHERE course_path_binding_id != 'exam-binding'"
            )
        )
        connection.execute(text("UPDATE learning_paths SET course_path_binding_id = NULL"))
        connection.execute(text("UPDATE stage_attempts SET course_path_binding_id = NULL"))
        _clear_derived_state_bindings(connection)
        chain_tables = {
            "mastery_inheritance_recheck_assignment_runs",
            "mastery_inheritance_recheck_assignments",
        }
        if table_name in chain_tables:
            connection.commit()
            connection.execute(text("PRAGMA foreign_keys=OFF"))
        connection.execute(
            text(
                f"UPDATE {table_name} SET course_path_binding_id = 'exam-binding' "
                "WHERE id = :row_id"
            ),
            {"row_id": row_id},
        )
        if table_name in chain_tables:
            connection.commit()
            connection.execute(text("PRAGMA foreign_keys=ON"))

        with pytest.raises(RuntimeError, match="course_current_generation_downgrade_unsafe"):
            _run_migration(connection, migration, "downgrade")

        assert "course_path_binding_id" in {
            column["name"] for column in inspect(connection).get_columns(table_name)
        }
        assert connection.scalar(
            text(
                f"SELECT course_path_binding_id FROM {table_name} WHERE id = :row_id"
            ),
            {"row_id": row_id},
        ) == "exam-binding"


@pytest.mark.parametrize(
    "reference_table",
    ["learning_paths", "ai_interactions", "stage_attempts"],
)
def test_downgrade_refuses_other_course_current_references(
    sqlite_engine: Engine,
    reference_table: str,
) -> None:
    migration = _migration_module()
    with sqlite_engine.connect() as connection:
        _pre_upgrade_tables(connection)
        _seed_upgrade_fixture(connection)
        _run_migration(connection, migration, "upgrade")
        connection.execute(
            text(
                "UPDATE learning_sessions SET course_path_binding_id = NULL "
                "WHERE course_path_binding_id != 'exam-binding'"
            )
        )
        connection.execute(text("UPDATE learning_paths SET course_path_binding_id = NULL"))
        connection.execute(text("UPDATE stage_attempts SET course_path_binding_id = NULL"))
        _clear_derived_state_bindings(connection)
        binding_id = _binding_id(connection)
        if reference_table == "learning_paths":
            connection.execute(
                text(
                    "UPDATE learning_paths SET course_path_binding_id = :binding_id "
                    "WHERE id = 'beginner-path'"
                ),
                {"binding_id": binding_id},
            )
        elif reference_table == "ai_interactions":
            connection.execute(
                text(
                    "UPDATE ai_interactions SET course_path_binding_id = :binding_id "
                    "WHERE id = 'legacy-interaction'"
                ),
                {"binding_id": binding_id},
            )
        else:
            connection.execute(
                text(
                    "UPDATE stage_attempts SET course_path_binding_id = :binding_id "
                    "WHERE id = 'final-attempt'"
                ),
                {"binding_id": binding_id},
            )
        with pytest.raises(RuntimeError, match="course_current_generation_downgrade_unsafe"):
            _run_migration(connection, migration, "downgrade")


@pytest.mark.parametrize(
    ("table_name", "row_id"),
    [
        ("mastery_states", "mastery-exact"),
        ("wrong_book_entries", "wrong-exact"),
        ("review_schedules", "review-legacy"),
    ],
)
def test_downgrade_refuses_course_current_derived_state(
    sqlite_engine: Engine,
    table_name: str,
    row_id: str,
) -> None:
    migration = _migration_module()
    with sqlite_engine.connect() as connection:
        _pre_upgrade_tables(connection)
        _seed_upgrade_fixture(connection)
        _run_migration(connection, migration, "upgrade")
        connection.execute(
            text(
                "UPDATE learning_sessions SET course_path_binding_id = NULL "
                "WHERE course_path_binding_id != 'exam-binding'"
            )
        )
        connection.execute(text("UPDATE learning_paths SET course_path_binding_id = NULL"))
        connection.execute(text("UPDATE stage_attempts SET course_path_binding_id = NULL"))
        _clear_derived_state_bindings(connection)
        connection.execute(
            text(
                f"UPDATE {table_name} SET course_path_binding_id = :binding_id "
                "WHERE id = :row_id"
            ),
            {"binding_id": _binding_id(connection), "row_id": row_id},
        )

        with pytest.raises(RuntimeError, match="course_current_generation_downgrade_unsafe"):
            _run_migration(connection, migration, "downgrade")


@pytest.mark.parametrize(
    "binding_column",
    [
        "expected_active_binding_id",
        "expected_draft_binding_id",
    ],
)
def test_downgrade_refuses_task_five_transition_consumption(
    sqlite_engine: Engine,
    binding_column: str,
) -> None:
    migration = _migration_module()
    with sqlite_engine.connect() as connection:
        _pre_upgrade_tables(connection)
        _seed_upgrade_fixture(connection)
        _run_migration(connection, migration, "upgrade")
        connection.execute(
            text(
                "UPDATE learning_sessions SET course_path_binding_id = NULL "
                "WHERE course_path_binding_id != 'exam-binding'"
            )
        )
        connection.execute(text("UPDATE learning_paths SET course_path_binding_id = NULL"))
        connection.execute(text("UPDATE stage_attempts SET course_path_binding_id = NULL"))
        _clear_derived_state_bindings(connection)
        binding_id = _binding_id(connection)
        connection.execute(
            text(
                "CREATE TABLE release_prepared_authorizations ("
                "id TEXT PRIMARY KEY, expected_active_binding_id TEXT, "
                "expected_draft_binding_id TEXT)"
            )
        )
        connection.execute(
            text(
                "CREATE TABLE release_consumptions ("
                "id TEXT PRIMARY KEY, prepared_authorization_id TEXT NOT NULL)"
            )
        )
        connection.execute(
            text(
                "INSERT INTO release_prepared_authorizations "
                "(id, expected_active_binding_id, expected_draft_binding_id) "
                "VALUES ('prepared', :active_binding_id, :draft_binding_id)"
            ),
            {
                "active_binding_id": (
                    binding_id if binding_column == "expected_active_binding_id" else None
                ),
                "draft_binding_id": (
                    binding_id if binding_column == "expected_draft_binding_id" else None
                ),
            },
        )
        connection.execute(
            text(
                "INSERT INTO release_consumptions (id, prepared_authorization_id) "
                "VALUES ('consumption', 'prepared')"
            )
        )
        with pytest.raises(RuntimeError, match="course_current_generation_downgrade_unsafe"):
            _run_migration(connection, migration, "downgrade")
