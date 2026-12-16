"""Student-controlled, course-bound review appointments. No answer or grade storage."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlencode

from .lesson_checks import catalog

DAY = 86400
# A scheduled topic must have a currently visible teaching anchor on this path.
TOPICS = {
    "FIFO": ("05-009", "FIFO 页面置换"),
    "LRU": ("05-009", "LRU 页面置换"),
    "OPT": ("05-009", "OPT 页面置换"),
    "paging": ("04-021", "分页地址换算"),
    "banker": ("03-050", "银行家安全序列"),
    "SJF": ("03-007", "短作业优先"),
    "SRTF": ("03-007", "最短剩余时间"),
    "PV": ("02-019", "信号量与阻塞"),
    "SSTF": ("08-030", "最短寻道优先"),
    "LOOK": ("08-032", "LOOK 磁盘调度"),
}


def skills(allowed: dict[str, str]) -> list[str]:
    codes = {catalog()["anchors"].get(point) for point in allowed}
    return [skill for skill, (code, _) in TOPICS.items() if code in codes]


def advance(skill: str, previous: dict[str, Any], action: str, now: int) -> dict[str, Any]:
    """An explicit self-report changes spacing, never the student's mastery score."""
    due = previous.get("due")
    last = previous.get("last", 0)
    stage = previous.get("stage", 0)
    if action == "start" and not due:
        stage = 0
    elif action == "cancel" and due:
        stage = -1
    elif action in ("again", "pass") and due and now >= due:
        last = now
        stage = 0 if action == "again" else stage + 1
    else:
        raise ValueError("review_changed")
    days = (1, 3, 7)[stage] if 0 <= stage < 3 else 0
    label = f"{days} 天后换题" if days else "已取消" if stage < 0 else "本轮结束"
    return {
        "kind": "work_review",
        "manual": True,
        "source_turn_ids": [],
        "text": f"「{TOPICS[skill][1]}」作业复练 · {label}",
        "skill": skill,
        "stage": stage,
        "last": last,
        "due": now + days * DAY if days else None,
    }


def combine(
    agenda: dict[str, Any], rows: list[dict[str, Any]], course: str, path: str, now: int
) -> None:
    """Interleave chapters within a daily budget, preserving the existing due work."""
    if not rows:
        return
    finished = sum(
        bool(r["last"]) and (r["last"] + 28800) // DAY == (now + 28800) // DAY for r in rows
    )
    total = agenda.get("completed", 0) + finished
    tasks = agenda.get("tasks", [])
    due = [t for t in tasks if t["due"]]
    later = [t for t in tasks if not t["due"]]
    scheduled = [r["due"] for r in rows if r["due"] and r["due"] > now]
    if agenda.get("next_due"):
        scheduled.append(agenda["next_due"])
    pending = [r for r in rows if r["due"] and r["due"] <= now]
    chapters: set[str] = set()
    selected: list[dict[str, Any]] = []
    while pending and len(selected) < 3:
        item = min(
            pending, key=lambda r: (TOPICS[r["skill"]][0][:2] in chapters, r["due"], r["skill"])
        )
        pending.remove(item)
        skill = item["skill"]
        code, title = TOPICS[skill]
        chapters.add(code[:2])
        params = {"courseId": course, "pathType": path, "tutor": "work", "review": skill}
        selected.append(
            {
                "title": title,
                "due": True,
                "minutes": 3,
                "reason": "作业复练 · 合上提示独立做"
                if not item["stage"]
                else "间隔复练 · 换个条件",
                "url": "/learn?" + urlencode(params),
            }
        )
    if not (finished or selected or scheduled):
        return
    merged = []
    for i in range(max(len(selected), len(due))):
        merged.extend(due[i : i + 1] + selected[i : i + 1])
    agenda.update(
        completed=total,
        tasks=(merged + later)[: max(0, 3 - total)],
        next_due=min(scheduled, default=None),
    )
