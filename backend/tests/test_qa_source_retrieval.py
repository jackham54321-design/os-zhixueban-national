from __future__ import annotations

from os_agent_system.modules.qa.source_retrieval import (
    SourceMaterial,
    build_source_excerpts,
    complete_approved_source_excerpt,
    retrieve_source_excerpts,
    source_excerpts_from_payload,
    source_material_to_payload,
)


def test_source_excerpt_chunking_is_stable_and_keeps_source_traceability() -> None:
    source_text = (
        "进程控制块用于描述进程。"
        "系统利用进程控制块控制和管理进程。"
        "程序段、数据段和进程控制块共同构成进程实体。"
    )

    first = build_source_excerpts(
        source_text,
        source_reference="OS2第二章 · 全文关键词定位，第65行",
        max_chars=32,
    )
    repeated = build_source_excerpts(
        source_text,
        source_reference="OS2第二章 · 全文关键词定位，第65行",
        max_chars=32,
    )

    assert first == repeated
    assert [excerpt.chunk_index for excerpt in first] == [1, 2, 3]
    assert [excerpt.text for excerpt in first] == [
        "进程控制块用于描述进程。",
        "系统利用进程控制块控制和管理进程。",
        "程序段、数据段和进程控制块共同构成进程实体。",
    ]
    assert {
        excerpt.source_reference for excerpt in first
    } == {"OS2第二章 · 全文关键词定位，第65行"}
    assert all(len(excerpt.content_sha256) == 64 for excerpt in first)


def test_retrieval_selects_only_question_relevant_current_point_excerpts() -> None:
    excerpts = build_source_excerpts(
        (
            "进程控制块用于描述进程。"
            "系统利用进程控制块控制和管理进程。"
            "程序段、数据段和进程控制块共同构成进程实体。"
        ),
        source_reference="OS2第二章 · 全文关键词定位，第65行",
        max_chars=32,
    )

    selected = retrieve_source_excerpts(
        "操作系统怎样利用进程控制块管理进程?",
        excerpts,
        limit=2,
    )

    assert [excerpt.chunk_index for excerpt in selected] == [2, 1]
    assert all(excerpt in excerpts for excerpt in selected)


def test_retrieval_returns_no_excerpt_when_question_has_no_lexical_hit() -> None:
    excerpts = build_source_excerpts(
        "进程控制块用于描述进程。系统据此控制和管理进程。",
        source_reference="OS2第二章 · 全文关键词定位，第65行",
        max_chars=32,
    )

    assert retrieve_source_excerpts("磁盘寻道算法如何计算?", excerpts) == ()


def test_retrieval_keeps_the_preceding_cause_for_a_matching_conclusion() -> None:
    excerpts = build_source_excerpts(
        (
            "存储器需要速度快。"
            "存储器还需要容量大。"
            "存储器价格还应便宜。"
            "这三个条件目前无法同时满足。"
            "于是现代计算机采用多层结构的存储器系统。"
        ),
        source_reference="OS4第四章 · 4.1，文本第4行",
        max_chars=32,
    )

    selected = retrieve_source_excerpts(
        "为什么现代计算机采用多层结构的存储器系统?",
        excerpts,
        limit=2,
    )

    assert [excerpt.chunk_index for excerpt in selected] == [5, 4]


def test_truncated_approved_excerpt_is_completed_only_to_its_source_line_end() -> None:
    source_text = (
        "章节标题\n"
        "前一段。\n"
        "内存保护要求每道程序只在自己的空间运行，并且不能访问操作系统的数据，也不能越界读写。\n"
        "下一段属于另一个知识点。\n"
    )

    material = complete_approved_source_excerpt(
        approved_excerpt="内存保护要求每道程序只在自己的空间运行，并且不能…",
        source_text=source_text,
        source_position="文本第3行",
        source_reference="OS1第一章 · 第3行",
        source_file_sha256="c" * 64,
        max_chars=32,
    )

    assert material is not None
    assert material.source_file_sha256 == "c" * 64
    assert (material.start_line, material.end_line) == (3, 3)
    rendered = " ".join(excerpt.text for excerpt in material.excerpts)
    assert "不能访问操作系统的数据" in rendered
    assert "不能越界读写" in rendered
    assert "下一段属于另一个知识点" not in rendered
    assert all(
        excerpt.source_reference == "OS1第一章 · 第3行"
        for excerpt in material.excerpts
    )


def test_source_completion_skips_untruncated_or_mismatched_material() -> None:
    assert (
        complete_approved_source_excerpt(
            approved_excerpt="这段已经完整。",
            source_text="这段已经完整。\n下一段。",
            source_position="文本第1行",
            source_reference="OS1第一章 · 第1行",
            source_file_sha256="d" * 64,
        )
        is None
    )


def test_source_completion_keeps_a_short_suffix_that_finishes_the_sentence() -> None:
    material = complete_approved_source_excerpt(
        approved_excerpt="在多道程序环境中，进程可以理解为程序的一次…",
        source_text="在多道程序环境中，进程可以理解为程序的一次执行。\n下一段。",
        source_position="文本第1行",
        source_reference="OS2第二章 · 第1行",
        source_file_sha256="e" * 64,
    )

    assert material is not None
    assert "执行。" in "".join(item.text for item in material.excerpts)


def test_material_payload_rejects_a_changed_fragment_or_absolute_path() -> None:
    excerpts = build_source_excerpts(
        "系统利用进程控制块控制和管理进程。",
        source_reference="OS2第二章 · 第65行",
    )
    payload = source_material_to_payload(
        SourceMaterial(
            source_file_sha256="f" * 64,
            start_line=65,
            end_line=65,
            excerpts=excerpts,
        )
    )

    assert source_excerpts_from_payload(payload) == excerpts
    changed_hash = {
        **payload,
        "excerpts": [{**payload["excerpts"][0], "content_sha256": "0" * 64}],
    }
    assert source_excerpts_from_payload(changed_hash) == ()
    absolute_path = {
        **payload,
        "excerpts": [
            {
                **payload["excerpts"][0],
                "source_reference": "/Users/example/private.txt",
            }
        ],
    }
    assert source_excerpts_from_payload(absolute_path) == ()
    assert (
        complete_approved_source_excerpt(
            approved_excerpt="目标片段还没有结束…",
            source_text="完全不同的资料。",
            source_position="文本第1行",
            source_reference="OS1第一章 · 第1行",
            source_file_sha256="d" * 64,
        )
        is None
    )
