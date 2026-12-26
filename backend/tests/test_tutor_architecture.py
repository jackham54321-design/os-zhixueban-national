"""Versioned evidence, policy and independent checks against source semantics."""

# ruff: noqa: RUF001
from collections import Counter
from functools import lru_cache
from itertools import product
from types import SimpleNamespace

import pytest
from sqlalchemy import select
from test_course_agent_graph_integration import graph_agent as graph_agent
from test_learning_record_api import _seed_stage_attempts
from test_study_tools_api import record_counts
from test_study_tools_api import setup_agent as setup_agent

from os_agent_system.modules.learning.models import QuestionAttempt, StageAttempt, WrongBookEntry
from os_agent_system.modules.qa.course_agent_retrieval import (
    PreparedSelection,
    RetrievalDocument,
    scope_fingerprint,
    text_sha256,
)
from os_agent_system.modules.qa.study_tools import ReplacementProblem, solve_study_problem
from os_agent_system.modules.qa.tutor_evidence import QuestionCoverage, cover, subquestions
from os_agent_system.modules.qa.tutor_policy import decide


def test_approved_predecessor_requires_matching_evidence(graph_agent, database, seeded_ids):
    _seed_stage_attempts(database, seeded_ids, (False,))
    service, actor, page, gateway = graph_agent
    binding = service.policy(actor, page)["binding_id"]
    assert service.policy(actor, page)["tutoring"] is None

    def wrong(question, point, **updates):
        with database.session_factory.begin() as session:
            stage = session.scalar(
                select(StageAttempt).where(StageAttempt.user_id == actor.user_id)
            )
            attempt = QuestionAttempt(
                session_id=stage.session_id,
                stage_attempt_id=stage.id,
                user_id=actor.user_id,
                course_id=page.course_id,
                content_version_id=page.content_version_id,
                stage_source_id=stage.stage_source_id,
                question_source_id=question,
                knowledge_point_source_ids=[point],
                response="B",
                correct=False,
                score=0,
                scoring_method="fixture",
                scoring_version="fixture",
                result_snapshot={},
                client_event_id=question,
            )
            session.add(attempt)
            session.flush()
            row = WrongBookEntry(
                user_id=actor.user_id,
                course_id=page.course_id,
                last_attempt_id=attempt.id,
                content_version_id=page.content_version_id,
                course_path_binding_id=binding,
                question_source_id=question,
                knowledge_point_source_ids=[point],
                status="open",
                error_count=12,
            )
            for field, value in updates.items():
                setattr(row, field, value)
            session.add(row)

    wrong("test-a", "KP-01-001")
    wrong("test-b", "KP-99-001")
    wrong("test-c", "KP-01-002", status="resolved")
    wrong("test-d", "KP-01-002", course_path_binding_id=None)
    step = service.policy(actor, page)["tutoring"]
    assert step["mode"] == "contrast" and "1 道" in step["reason"]
    wrong("test-e", "KP-01-002")
    before = record_counts(database)
    step = service.policy(actor, page)["tutoring"]
    assert step["mode"] == "prerequisite"
    assert step["url"].startswith("/learn/points/KP-01-002?")
    assert "courseId=" + page.course_id in step["url"]
    service.settings.global_qa_graph_enabled = False
    assert service.policy(actor, page)["tutoring"]["mode"] == "contrast"
    assert (
        service.policy(actor, page.model_copy(update={"stage_source_id": "other"}))["tutoring"]
        is None
    )
    assert (
        service.policy(actor, page.model_copy(update={"formal_assessment": True}))["tutoring"]
        is None
    )
    assert record_counts(database) == before and gateway.requests == []
    with database.session_factory.begin() as session:
        session.scalar(
            select(StageAttempt).where(StageAttempt.user_id == actor.user_id)
        ).completed_at = None
    assert service.policy(actor, page)["tutoring"] is None


def test_distinct_moves_do_not_use_reflections_as_evidence():
    def move(correct, passed=False, independent=False, delayed=False):
        observation = SimpleNamespace(
            point_id="a",
            path_type="beginner",
            latest_correct=correct,
            transfer_passed=passed,
            independent_transfer=independent,
            delayed_passed=delayed,
        )
        return decide("a", "beginner", [observation], Counter(), None)

    assert move(None) is None
    assert move(False).mode == "contrast"
    assert move(True).mode == "transfer"
    assert move(True, True).mode == "independent"
    assert move(True, True, True).mode == "recall"
    assert move(True, delayed=True).mode == "quiet"


def test_bounded_partial_coverage_and_stale_scope():
    docs = [RetrievalDocument(k, k) for k in ("active", "KP-02-041", "KP-03-050", "extra")]
    queries = []

    class Engine:
        stale = False

        def prepare(self, query, documents, *, scope, current=None, limit=3):
            queries.append(query)
            keys = ("active", "KP-02-041", "extra") if current else ("KP-03-050",)
            digest = scope_fingerprint(documents, scope)
            return PreparedSelection(
                "different" if self.stale and not current else digest,
                text_sha256(query),
                keys[:limit],
            )

    engine = Engine()
    multi = QuestionCoverage(engine)

    def run(q, limit=3):
        queries.clear()
        return multi.prepare(q, docs, scope=("test",), current="active", limit=limit)

    q = "进程阻塞和就绪差在哪？银行家如何避免死锁？"
    assert run(q).keys == ("active", "KP-02-041", "KP-03-050")
    assert len(queries) == 2
    assert run(q + "请分两问用课内资料回答。").keys == ("active", "KP-02-041", "KP-03-050")
    assert len(queries) == 2
    assert len(subquestions(q + "请说明先后调度各自所需的资源")) == 3
    for short in (
        "银行家如何避免死锁？",
        "进程阻塞和就绪差在哪？被唤醒后会怎样？",
        "图中第一列？第二列？",
    ):
        assert run(short).keys == ("active", "KP-02-041", "extra")
        assert queries == [short]
    assert run(q, 2).keys == ("active", "KP-02-041") and queries == [q]
    assert subquestions("看这个条件？\n看另一个条件？") == ()
    engine.stale = True
    with pytest.raises(ValueError, match="scope_changed"):
        run(q)
    assert cover({"a": {1}, "b": {2}, "c": {1, 2}}, ["a", "b", "c"], None, 1) == ("c",)


def test_article_lru_and_all_short_traces():
    # Independent state-space recurrence: minimize total misses over all possible sacrifices.
    @lru_cache(None)
    def optimum(rest, state, capacity):
        if not rest:
            return 0
        page = rest[0]
        if page in state:
            return optimum(rest[1:], state, capacity)
        if len(state) < capacity:
            return 1 + optimum(rest[1:], state | {page}, capacity)
        return 1 + min(optimum(rest[1:], (state - {x}) | {page}, capacity) for x in state)

    for pages in product(range(3), repeat=5):
        for policy in ("FIFO", "LRU", "OPT"):
            problem = ReplacementProblem(
                kind="replacement", algorithm=policy, frame_count=2, references=list(pages)
            )
            trace = solve_study_problem(problem)
            if policy == "OPT":
                assert trace["facts"]["faults"] == optimum(pages, frozenset(), 2)
                continue
            loaded = {}
            faults = 0
            for i, (p, step) in enumerate(zip(pages, trace["steps"], strict=True)):
                hit = p in loaded
                if not hit:
                    faults += 1
                    if len(loaded) == 2:
                        del loaded[min(loaded, key=loaded.get)]
                if not hit or policy == "LRU":
                    loaded[p] = i
                assert step["values"]["faults"] == faults
                assert step["values"]["hit"] is hit
                assert set(step["values"]["frames"]) - {None} == set(loaded)
    article = ReplacementProblem(
        kind="replacement", algorithm="LRU", frame_count=3, references=[1, 2, 3, 1, 4, 2, 5, 1]
    )
    trace = solve_study_problem(article)
    assert [s["values"]["evicted"] for s in trace["steps"]] == [None] * 4 + [2, 3, 1, 4]
    assert trace["facts"]["faults"] == 7
