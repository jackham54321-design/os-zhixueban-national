"""Cross-layer regressions on synthetic accounts. No provider traffic."""

# ruff: noqa: RUF001
from datetime import timedelta

from test_study_tools_api import ROOT, record_counts, start_assessment
from test_study_tools_api import setup_agent as setup_agent

from os_agent_system.core.types import utc_now
from os_agent_system.modules.qa import course_agent_service as module
from os_agent_system.modules.qa import tutor_constraints as guard
from os_agent_system.modules.qa import tutor_practice as practice
from os_agent_system.modules.qa.course_agent_context import AgentContext
from os_agent_system.modules.qa.course_agent_graph import GraphEdge, GraphNode, KnowledgeGraph
from os_agent_system.modules.qa.lesson_checks import catalog
from os_agent_system.modules.qa.tutor_policy import prerequisite_path
from os_agent_system.modules.qa.tutor_tracking import Observation, estimate


def test_delayed_replanning_and_forgetting(setup_agent, client, database, monkeypatch):
    service, actor, page, gateway = setup_agent
    before = record_counts(database)
    mapping = {**catalog()["anchors"], page.point_source_id: "05-009"}
    monkeypatch.setitem(catalog(), "anchors", mapping)
    now = utc_now()
    monkeypatch.setattr(module, "utc_now", lambda: now)

    def submit(item, choice=None, remember=True):
        return client.post(
            ROOT + "/memories/practice",
            json={
                "page": page.model_dump(),
                "key": item["key"],
                "choice": choice,
                "remember": remember,
            },
        )

    start = service.policy(actor, page)["practice"]
    assert start["phase"] == "diagnose"
    assert submit(start, remember=False).status_code == 422
    assert submit(start, 2).status_code == 422
    assert not service.memories(actor, page)["items"]
    change = submit(start).json()["next"]
    assert submit(start).status_code == 409
    assert change["phase"] == "transfer" and "FIFO" in change["question"]
    res = submit(change, change["choices"].index("页 1")).json()
    assert res["matched"] and len(res["trace"]) == 5
    assert res["next"]["phase"] == "waiting" and "key" not in res["next"]
    home = page.model_copy(update={"point_source_id": None, "stage_source_id": None})
    now += timedelta(hours=23, minutes=59)
    assert not service.policy(actor, home)["practice"]
    now += timedelta(minutes=1)
    late = service.policy(actor, home)["practice"]
    assert late["phase"] == "recall" and "LRU" in late["question"]
    assert not service.policy(actor, page.model_copy(update={"formal_assessment": True}))[
        "practice"
    ]
    assert submit(late, late["choices"].index("页 2")).json()["next"]["phase"] == "waiting"
    now += timedelta(days=1)
    again = service.policy(actor, home)["practice"]
    assert again["phase"] == "retry"
    assert submit(again, again["choices"].index("页 1")).json()["next"]["phase"] == "done"
    assert not service.policy(actor, home)["practice"]
    row = service.memories(actor, page)["items"][0]
    service.change_memory(actor, page, row["id"], None)
    assert submit(start).status_code == 409
    assert not service.memories(actor, page)["items"]
    fresh = service.policy(actor, page)["practice"]
    assert record_counts(database)[:3] == before[:3]
    start_assessment(database, actor, page)
    during = record_counts(database)
    assert submit(fresh).status_code == 403
    assert record_counts(database) == during and not gateway.requests


def test_all_domains_have_conditional_chains():
    facts = [
        "用户态 调用库函数 请求内核服务",
        "进程阻塞 等待事件完成 已唤醒 未获得CPU",
        "银行家算法 没有安全序列 仅知道最大需求",
        "快表未命中 合法访问 页面未驻留 无空闲页框 允许置换",
        "FIFO 访问命中 命中页最早装入 下一步立即置换",
        "DMA CPU已初始化 设备就绪 总线已授权 块传输完成 启用完成中断",
        "两个硬链接 原链接数为2 删除其中一个名字",
        "SCAN 向大号移动 两侧都有请求 当前磁道没有请求 请求集固定",
    ]
    for case, rule in zip(facts, guard.RULES, strict=True):
        ctx = AgentContext()
        ctx.add("讲义", rule.allow, "讲义", "/learn/points/KP-" + rule.code, "v")
        check = guard.inspect("，".join(case.split()) + "。请分步解释。", ctx)
        assert len(check[0]["conditional_steps"]) >= 2
        stem = "，".join(case.split())
        assert guard.inspect(stem + "。为什么？请分别说明。", ctx) == check
        assert "conditional_steps" not in guard.inspect(stem + "？另一个问题呢？", ctx)[0]
        assert not guard.inspect(case, AgentContext())[0].get("conditional_steps")


def test_forecast_uses_only_in_scope_first_attempts(setup_agent, database):
    from test_course_agent_service import key

    from os_agent_system.modules.learning.models import LearningEvent
    from os_agent_system.modules.qa.course_agent_authority import require_agent_authority
    from os_agent_system.modules.qa.tutor_tracking import forecast

    service, actor, page, _ = setup_agent
    start = utc_now()
    with database.session_factory.begin() as db:
        auth = require_agent_authority(db, actor, service.settings, page)
        for i, (block, correct, hints, version) in enumerate(
            [
                ("1", False, 0, True),
                ("1", True, 0, True),
                ("2", True, 1, True),
                ("3", True, 0, False),
                ("4", True, 0, True),
            ]
        ):
            db.add(
                LearningEvent(
                    user_id=actor.user_id,
                    event_type="checkpoint_attempted",
                    client_event_id=key(),
                    occurred_at=start + timedelta(seconds=i),
                    payload={
                        "course_id": page.course_id,
                        "content_version_id": auth.version.id if version else "past",
                        "path_type": page.path_type,
                        "course_path_binding_id": auth.binding_id,
                        "block_source_id": block,
                        "knowledge_point_source_id": page.point_source_id,
                        "result": {
                            "correct": correct,
                            "hints_used": hints,
                            "explanation_viewed": False,
                            "independent": correct,
                            "practice_role": "concept",
                        },
                    },
                )
            )
        db.flush()
        prediction = forecast(
            db,
            actor.user_id,
            auth,
            page.path_type,
            page.point_source_id,
            {page.point_source_id: "stage"},
        )
        assert (prediction.n, prediction.hits, prediction.actionable) == (2, 1, False)
    assert "2 题" in service.policy(actor, page)["tutoring"]["evidence"]


def test_reformulate_then_require_real_anchor():
    from os_agent_system.modules.qa.course_agent_retrieval import (
        PreparedSelection,
        RetrievalDocument,
        scope_fingerprint,
        text_sha256,
    )
    from os_agent_system.modules.qa.tutor_evidence import QuestionCoverage

    sent = []

    class Engine:
        def prepare(self, query, documents, *, scope, current=None, limit=3):
            sent.append(query)
            ids = ("KP-03-050",) if query.startswith("银行家算法 ") else ("x", "y", "z")
            return PreparedSelection(scope_fingerprint(documents, scope), text_sha256(query), ids)

    docs = [RetrievalDocument(k, k) for k in ("x", "y", "z", "KP-03-050")]
    selection = QuestionCoverage(Engine()).prepare("没有安全序列是否一定死锁？", docs, scope=("s",))
    assert selection.keys[0] == "KP-03-050" and len(sent) == 2
    sent.clear()
    selection = QuestionCoverage(Engine()).prepare(
        "没有安全序列是否一定死锁？", docs[:-1], scope=("s",)
    )
    assert "KP-03-050" not in selection.keys and len(sent) == 1


def test_all_cases():
    assert set(catalog()["rules"]) == set(practice.cases()) == set(catalog()["anchors"].values())
    for point, code in catalog()["anchors"].items():
        poses = []
        state = {}
        for step in range(3):
            quiz, correct, _, trace = practice.challenge(code, step, "x")
            assert len(set(quiz["choices"])) == 2
            if step > 0:
                assert quiz["choices"][correct] == practice.cases()[code][step - 1][1]
                assert bool(trace) == (code in {"03-050", "04-021", "05-009"})
            poses.append(quiz["question"])
            state, reply = practice.advance(point, state, step * 86400, "x", correct)
            assert reply["matched"]
        assert state["phase"] == "done" and len(set(poses)) == 3


def test_proof_and_conflict():
    facts = {
        "快表未命中",
        "合法访问",
        "页面未驻留",
        "无空闲页框",
        "允许置换",
        "淘汰脏页",
        "采用写回",
    }
    assert len(guard.derive(facts)) == 4
    assert len(guard.derive(facts - {"合法访问"})) == 1
    assert "冲突" in guard.derive(facts | {"页面已驻留"})[0]
    for rule in guard.RULES:
        ctx = AgentContext()
        url = "/learn/points/KP-" + rule.code + "?courseId=course"
        q = rule.subjects[0]
        assert guard.inspect(q, ctx)[0]["status"] == "missing"
        ctx.add("课程", rule.allow + "。", "课件", url, "v")
        assert guard.inspect(q, ctx)[0]["status"] == "supported"
        ctx.add("课程", rule.deny + "。", "课件", url, "v")
        assert guard.inspect(q, ctx)[0]["status"] == "conflict"
        assert guard.contradicts(rule.deny + "。") and not guard.contradicts(rule.deny + "？")


def test_graph_stops_at_suggestion_and_cycle():
    graph = KnowledgeGraph(
        tuple(GraphNode(k, k) for k in "abcd"),
        tuple(
            GraphEdge(a + b, a, b, kind, "source")
            for a, b, kind in [
                ("a", "b", "prerequisite"),
                ("b", "c", "prerequisite"),
                ("c", "b", "prerequisite"),
                ("d", "a", "recommended_before"),
            ]
        ),
    )
    assert prerequisite_path(graph, "c", {"a", "d"}) == ["a", "b", "c"]
    assert not prerequisite_path(graph, "c", {"d"})


def test_prequential_gate():
    data = [
        Observation("X", "1", False, True),
        Observation("X", "1", True, False),
        Observation("X", "2", None, False),
    ]
    assert not estimate(data, "X").n
    rows = [Observation(key, str(i), key == "A", False) for i in range(20) for key in ("A", "B")]
    assert not estimate(rows[:12], "A").actionable
    strong = estimate(rows, "A")
    assert strong.validations == 34 and strong.actionable and strong.probability > 0.8
    assert estimate(rows, "B").probability < 0.2
    assert not estimate(
        [Observation("C", str(i), i % 2 == 0, False) for i in range(35)], "C"
    ).actionable
