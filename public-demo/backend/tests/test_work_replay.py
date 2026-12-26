"""Only compare alternative policies consistent with every observed count to the fault."""

from itertools import product

from os_agent_system.modules.qa.worksheet import Worksheet, diagnose


def check(algorithm: str, refs: str, work: str) -> dict:
    return diagnose(
        Worksheet(
            kind="replacement",
            fields={"algorithm": algorithm, "frames": "3", "refs": refs, "work": work},
        )
    )


def test_distinguish_choice_from_first_visible_fault() -> None:
    refs = "1 2 3 1 4 2 5 1"
    report = check("LRU", refs, "1 2 3 3 4 4 5 6")
    assert report["mismatch"]["step"] == 6
    alt = report["comparison"]
    assert (alt["start"], alt["algorithm"], alt["prefix_only"]) == (5, "FIFO", False)
    assert report["trace"]["steps"][4]["values"]["evicted"] == 2
    assert alt["rows"][4]["evicted"] == 1
    assert check("LRU", refs, "1 2 3 3 4 4 5 5")["comparison"]["prefix_only"]
    assert "comparison" not in check("LRU", refs, "1 2 3 4 4 4 5 6")
    assert "comparison" not in check("OPT", refs, "1 2 3 3 4 4 5 6")
    assert "comparison" not in check("LRU", refs, "1 2 3 3 4 5 6 7")


def test_replay_agrees_with_independent_queue_and_recency() -> None:
    def counts(pages: tuple[int, ...], lru: bool) -> list[int]:
        queue: list[int] = []
        tally = []
        misses = 0
        for n in pages:
            if n not in queue:
                misses += 1
                if len(queue) == 3:
                    queue.pop(0)
                queue.append(n)
            elif lru:
                queue.remove(n)
                queue.append(n)
            tally.append(misses)
        return tally

    for tail in product(range(4), repeat=4):
        refs = (0, 1, 2, *tail)
        for actual, other in (("FIFO", "LRU"), ("LRU", "FIFO")):
            a, b = counts(refs, actual == "LRU"), counts(refs, other == "LRU")
            report = check(actual, " ".join(map(str, refs)), " ".join(map(str, b)))
            if a == b:
                assert report["mismatch"] is None and "comparison" not in report
                continue
            first = next(i for i in range(len(a)) if a[i] != b[i])
            assert report["mismatch"]["step"] == first + 1
            replay = report["comparison"]
            assert replay["algorithm"] == other and replay["start"] <= first
            assert [r["faults"] for r in replay["rows"]] == b
            assert [s["values"]["faults"] for s in report["trace"]["steps"]] == a


def test_use_students_own_feasible_prefix_not_solver_order() -> None:
    def banker(work: str) -> dict:
        return diagnose(
            Worksheet(
                kind="banker",
                fields={
                    "available": "1 2",
                    "matrix": "P0:2 0/3 1; P1:1 1/4 2; P2:0 1/1 2",
                    "work": work,
                },
            )
        )

    assert banker("P2 P1 P0")["blocked"] == {
        "prefix": ["P2"],
        "available": [1, 3],
        "need": [3, 1],
        "eligible": ["P0"],
    }
    assert "blocked" not in banker("P2 P0 P1")
