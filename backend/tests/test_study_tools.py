from __future__ import annotations

from functools import lru_cache
from itertools import permutations, product
from random import Random

import pytest
from pydantic import TypeAdapter, ValidationError

from os_agent_system.modules.qa.study_tools import StudyProblem, solve_study_problem

PROBLEM = TypeAdapter(StudyProblem)


def solve(data):
    problem = PROBLEM.validate_python(data)
    before = problem.model_dump()
    result = solve_study_problem(problem)
    assert problem.model_dump() == before
    return result


def test_paging_unit_conversion_boundaries_and_incomplete_table():
    base = {
        "kind": "paging",
        "page_size": 2,
        "page_unit": "KB",
        "page_table": [{"page": 3, "frame": 7}],
    }
    result = solve({**base, "address": 7169})
    assert result["facts"] == {
        "page_size_bytes": 2048,
        "page": 3,
        "offset": 1025,
        "frame": 7,
        "physical_address": 15361,
    }
    assert result["outcome"] == "translated"
    assert solve({**base, "address": 6144})["facts"]["offset"] == 0
    missing = solve({**base, "address": 8192})
    assert missing["status"] == "needs_input" and missing["outcome"] == "missing_page_entry"
    assert solve({**base, "address": 8192, "page_count": 4})["outcome"] == "address_out_of_range"
    absent = solve({**base, "address": 7169, "page_table": [{"page": 3, "present": False}]})
    assert absent["outcome"] == "page_fault" and "physical_address" not in absent["facts"]
    with pytest.raises(ValidationError, match="absent_page_cannot_have_a_frame"):
        solve({**base, "page_table": [{"page": 3, "present": False, "frame": 0}]})
    unknown = solve({**base, "address": 7169, "page_table": [{"page": 3}]})
    assert unknown["outcome"] == "missing_frame"


def test_paging_preserves_offset_for_unseen_sizes_and_addresses():
    for size, frame, offset in product((256, 512, 1024, 4096), (0, 3, 91), (0, 1, 255)):
        result = solve(
            {
                "kind": "paging",
                "page_size": size,
                "page_unit": "B",
                "address": 19 * size + offset,
                "page_table": [{"page": 19, "frame": frame}],
            }
        )
        assert result["facts"]["physical_address"] == frame * size + offset
        assert result["facts"]["offset"] == offset


def test_school_memory_conditions_are_computed_and_keep_logical_page_order():
    result = solve(
        {
            "kind": "paging",
            "address": 8401,
            "memory_size": 128,
            "memory_unit": "KB",
            "frame_count": 32,
            "page_count": 3,
            "page_table": [
                {"page": 2, "frame": 17},
                {"page": 0, "frame": 9},
                {"page": 1, "frame": 2},
            ],
        }
    )
    assert result["facts"]["page_size_bytes"] == 4096
    assert result["facts"]["logical_capacity_bytes"] == 12288
    assert "process_size_bytes" not in result["facts"]
    assert any("末页占满" in assumption for assumption in result["assumptions"])
    assert result["facts"]["physical_address"] == 69841
    assert result["facts"]["page_starts"] == [
        {"page": 0, "frame": 9, "address": 36864},
        {"page": 1, "frame": 2, "address": 8192},
        {"page": 2, "frame": 17, "address": 69632},
    ]
    assert result["input"]["page_size"] is None
    assert result["input"]["memory_size"] == 128
    assert (
        "page_starts"
        not in solve(
            {
                "kind": "paging",
                "address": 8401,
                "page_size": 4,
                "page_unit": "KB",
                "page_table": [{"page": 2, "frame": 17}],
            }
        )["facts"]
    )


@pytest.mark.parametrize(
    "changes",
    [
        {"frame_count": None},
        {"memory_unit": None},
        {"memory_size": 3, "frame_count": 7},
        {"memory_size": 1_000_000_000, "frame_count": 1},
        {"page_size": 2},
        {"page_table": [{"page": 0, "frame": 32}]},
    ],
)
def test_school_memory_contradictions_never_produce_an_address(changes):
    base = {
        "kind": "paging",
        "address": 0,
        "memory_size": 128,
        "memory_unit": "KB",
        "frame_count": 32,
        "page_table": [{"page": 0, "frame": 9}],
    }
    with pytest.raises(ValidationError):
        PROBLEM.validate_python({**base, **changes})


def test_banker_agrees_with_exhaustive_safe_order_search_and_conserves_resources():
    rng = Random(8741)
    for _ in range(100):
        available = [rng.randrange(3), rng.randrange(3)]
        rows = []
        for index in range(4):
            allocated = [rng.randrange(3), rng.randrange(3)]
            rows.append(
                {
                    "name": f"P{index}",
                    "allocation": allocated,
                    "maximum": [a + rng.randrange(4) for a in allocated],
                }
            )
        safe_orders = []
        for order in permutations(range(4)):
            work = available[:]
            for index in order:
                row = rows[index]
                if any(
                    m - a > w
                    for m, a, w in zip(row["maximum"], row["allocation"], work, strict=True)
                ):
                    break
                work = [w + a for w, a in zip(work, row["allocation"], strict=True)]
            else:
                safe_orders.append(tuple(rows[index]["name"] for index in order))
        result = solve({"kind": "banker", "available": available, "processes": rows})
        assert (result["outcome"] == "safe") == bool(safe_orders)
        if safe_orders:
            assert tuple(result["facts"]["sequence"]) in safe_orders
            assert result["facts"]["final_work"] == [
                available[j] + sum(row["allocation"][j] for row in rows) for j in range(2)
            ]


def test_banker_request_checks_need_available_then_safety_without_mutation():
    base = {
        "kind": "banker",
        "available": [1],
        "processes": [
            {"name": "P0", "allocation": [1], "maximum": [3]},
            {"name": "P1", "allocation": [1], "maximum": [2]},
        ],
    }
    assert solve(base)["outcome"] == "safe"
    assert (
        solve({**base, "request": {"process": "P0", "resources": [3]}})["outcome"]
        == "request_exceeds_need"
    )
    assert (
        solve({**base, "request": {"process": "P0", "resources": [2]}})["outcome"] == "request_wait"
    )
    unsafe = solve({**base, "request": {"process": "P0", "resources": [1]}})
    assert unsafe["outcome"] == "request_unsafe"
    assert unsafe["input"] == {**base, "request": {"process": "P0", "resources": [1]}}
    safe = solve({**base, "request": {"process": "P1", "resources": [1]}})
    assert safe["outcome"] == "request_safe"
    assert safe["facts"]["final_work"] == [3]


def test_fifo_hits_do_not_reorder_and_lru_hits_do():
    base = {"kind": "replacement", "frame_count": 3, "references": [1, 2, 3, 1, 4]}
    fifo = solve({**base, "algorithm": "FIFO"})
    lru = solve({**base, "algorithm": "LRU"})
    assert fifo["steps"][-1]["values"]["evicted"] == 1
    assert lru["steps"][-1]["values"]["evicted"] == 2
    assert fifo["facts"]["faults"] == lru["facts"]["faults"] == 4
    assert not fifo["steps"][0]["values"]["hit"]
    assert fifo["steps"][3]["values"]["hit"]


def test_opt_matches_independent_minimum_fault_dynamic_program():
    for sequence in product(range(3), repeat=6):

        @lru_cache(None)
        def minimum(index, loaded, sequence=sequence):
            if index == len(sequence):
                return 0
            page = sequence[index]
            if page in loaded:
                return minimum(index + 1, loaded)
            if len(loaded) < 2:
                return 1 + minimum(index + 1, tuple(sorted((*loaded, page))))
            return 1 + min(
                minimum(index + 1, tuple(sorted((set(loaded) - {old}) | {page}))) for old in loaded
            )

        result = solve(
            {
                "kind": "replacement",
                "algorithm": "OPT",
                "frame_count": 2,
                "references": list(sequence),
            }
        )
        assert result["facts"]["faults"] == minimum(0, ())


@pytest.mark.parametrize(
    "data",
    [
        {"kind": "paging", "page_size": 0, "address": 1, "page_table": [{"page": 0, "frame": 0}]},
        {
            "kind": "paging",
            "page_size": 1,
            "address": True,
            "page_table": [{"page": 0, "frame": 0}],
        },
        {"kind": "paging", "page_size": 1, "address": 1, "page_table": [{"page": 0}, {"page": 0}]},
        {
            "kind": "banker",
            "available": [1, 2],
            "processes": [{"name": "P0", "allocation": [1], "maximum": [2]}],
        },
        {
            "kind": "banker",
            "available": [1],
            "processes": [{"name": "P0", "allocation": [3], "maximum": [2]}],
        },
        {
            "kind": "replacement",
            "algorithm": "LRU",
            "frame_count": 2,
            "references": list(range(65)),
        },
        {
            "kind": "replacement",
            "algorithm": "FIFO",
            "frame_count": 2,
            "references": [1],
            "code": "arbitrary",
        },
    ],
)
def test_invalid_or_oversized_inputs_are_rejected(data):
    with pytest.raises(ValidationError):
        PROBLEM.validate_python(data)
