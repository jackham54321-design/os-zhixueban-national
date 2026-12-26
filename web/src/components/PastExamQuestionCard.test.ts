import { flushPromises, mount } from "@vue/test-utils";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { PastExamQuestion } from "../api";
import PastExamQuestionCard from "./PastExamQuestionCard.vue";

const question: PastExamQuestion = {
  source_id: "OS408-PT-Q-TRUE-2024-28",
  year: 2024,
  exam_question_number: 28,
  prompt: "若同一进程创建两个线程，它们可以共享的是（ ）。",
  options: {
    A: "进程地址空间",
    B: "各自的栈指针",
    C: "各自的程序计数器",
    D: "各自的寄存器现场"
  },
  standard_answer: "A",
  capability_tags: ["线程资源共享"],
  question_sha256: "a".repeat(64),
  verification_sources: [
    {
      publisher: "公开试卷站甲",
      url: "https://exam-a.example/2024/28",
      accessed_at: "2026-08-29",
      content_sha256: "a".repeat(64)
    },
    {
      publisher: "公开试卷站乙",
      url: "https://exam-b.example/2024/28",
      accessed_at: "2026-08-29",
      content_sha256: "a".repeat(64)
    }
  ],
  original_explanation: {
    answer_logic: "线程共用进程的地址空间，各自保管执行现场。",
    decision_rule: "进程级资源共享，线程现场私有。",
    option_analysis: {
      A: "正确。地址空间属于进程。",
      B: "错误。栈指针属于线程。",
      C: "错误。程序计数器属于线程。",
      D: "错误。寄存器现场属于线程。"
    }
  },
  original_transfer_question: {
    prompt: "同一进程的线程通常共享什么？",
    options: {
      A: "全局变量",
      B: "各自的程序计数器",
      C: "各自的栈指针",
      D: "各自的寄存器现场"
    },
    standard_answer: "A",
    explanation: "全局变量位于共享地址空间。"
  }
};

describe("PastExamQuestionCard", () => {
  beforeEach(() => sessionStorage.clear());
  afterEach(() => vi.unstubAllGlobals());
  it("shows the verified real question before hiding its answer", () => {
    const wrapper = mount(PastExamQuestionCard, { props: { question } });

    expect(wrapper.text()).toContain("2024 年 · 第 28 题");
    expect(wrapper.text()).toContain("若同一进程创建两个线程");
    expect(wrapper.text()).toContain("A. 进程地址空间");
    expect(wrapper.text()).toContain("双源核验");
    expect(wrapper.text()).toContain("原创解析");
    expect(wrapper.text()).not.toContain("标准答案：A");
    expect(wrapper.text()).not.toContain("线程共用进程的地址空间");
    expect(wrapper.get("[data-action='reveal-past-exam-answer']").attributes("disabled")).toBeDefined();
  });

  it("accepts a choice before the explanation and separately grades the transfer question", async () => {
    const wrapper = mount(PastExamQuestionCard, { props: { question } });
    const reveal = wrapper.get("[data-action='reveal-past-exam-answer']");

    expect(reveal.attributes("aria-expanded")).toBe("false");
    await wrapper.get('input[value="A"]').setValue();
    await reveal.trigger("click");

    expect(reveal.attributes("aria-expanded")).toBe("true");
    expect(wrapper.text()).toContain("标准答案：A");
    expect(wrapper.text()).toContain("线程共用进程的地址空间");
    expect(wrapper.text()).toContain("A · 正确。地址空间属于进程。");
    expect(wrapper.text()).toContain("D · 错误。寄存器现场属于线程。");
    expect(wrapper.text()).toContain("迁移练习");
    expect(wrapper.text()).toContain("同一进程的线程通常共享什么");
    expect(wrapper.text()).not.toContain("迁移题答案");
    expect(wrapper.text()).not.toContain("全局变量位于共享地址空间");

    await wrapper.get('input[name$="-transfer"][value="B"]').setValue();
    expect(wrapper.get("[data-action='submit-transfer-answer']").attributes("disabled")).toBeUndefined();
    await wrapper.get("[data-action='submit-transfer-answer']").trigger("click");
    expect(wrapper.text()).toContain("你的选择：B");
    expect(wrapper.text()).toContain("全局变量位于共享地址空间");
  });

  it("requires every comprehensive subanswer before revealing references and restores the draft", async () => {
    const comprehensive: PastExamQuestion = {
      ...question, source_id: "OS408-FS-Q-TRUE-2026-46", exam_question_number: 46,
      question_type: "comprehensive", options: {}, standard_answer: "two references",
      provenance_kind: "supplied_documents", original_transfer_question: null,
      prompt_blocks: [
        { kind: "paragraph", text: "inode表从100号盘块开始。" },
        { kind: "table", headers: ["块大小", "inode大小"], rows: [["4096B", "128B"]] },
        { kind: "code", text: "dir → dir1 → file" }
      ],
      subquestions: [
        { number: 1, prompt: "1000号inode在哪个块？", reference_answer: "131号盘块。", checkpoints: ["每块32个inode"] },
        { number: 2, prompt: "删除文件应回收哪些空间？", reference_answer: "回收数据及间接索引块。", checkpoints: ["不释放整个inode表块"] }
      ],
      material_sources: [{ title: "所供试题", role: "question", document_sha256: "c".repeat(64), document_page_count: 10, pages: [9] }]
    };
    const wrapper = mount(PastExamQuestionCard, { props: { question: comprehensive } });
    expect(wrapper.findAll('input[type="radio"]')).toHaveLength(0);
    expect(wrapper.find("table").text()).toContain("128B");
    expect(wrapper.text()).not.toContain("131号盘块。");
    await wrapper.findAll("textarea")[0].setValue("100+floor(1000/32)");
    expect(wrapper.get("[data-action='reveal-past-exam-answer']").attributes("disabled")).toBeDefined();
    wrapper.unmount();
    const resumed = mount(PastExamQuestionCard, { props: { question: comprehensive } });
    expect((resumed.findAll("textarea")[0].element as HTMLTextAreaElement).value).toBe("100+floor(1000/32)");
    await resumed.findAll("textarea")[1].setValue("包括索引块");
    await resumed.get("[data-action='reveal-past-exam-answer']").trigger("click");
    expect(resumed.text()).toContain("131号盘块。");
    expect(resumed.text()).toContain("不释放整个inode表块");
    expect(resumed.text()).not.toContain("答对了");
    await resumed.setProps({ question: { ...comprehensive, question_sha256: "d".repeat(64) } });
    expect((resumed.findAll("textarea")[0].element as HTMLTextAreaElement).value).toBe("");
    expect(resumed.text()).not.toContain("131号盘块。");
  });

  it("labels disputed references without awarding correctness", async () => {
    const wrapper = mount(PastExamQuestionCard, { props: { question: {
      ...question, standard_answer: "", answer_verification_status: "disputed",
      answer_candidates: ["A", "D"], version_note: "参考资料存在分歧，答案未决。"
    } } });
    await wrapper.get('input[value="A"]').setValue();
    await wrapper.get("[data-action='reveal-past-exam-answer']").trigger("click");
    expect(wrapper.text()).toContain("A／D");
    expect(wrapper.text()).toContain("暂不判对错");
    expect(wrapper.text()).not.toContain("答对了");
    expect(wrapper.text()).not.toContain("标准答案：");
  });

  it("loads protected figures with the existing authenticated asset reader, never a credential attribute", async () => {
    const calls: RequestInit[] = [];
    vi.stubGlobal("fetch", vi.fn<typeof fetch>().mockImplementation((_input, init) => {
      calls.push(init ?? {});
      return Promise.resolve(new Response(new Blob(["synthetic-image"], { type: "image/png" }), {
        headers: { "Content-Type": "image/png" }
      }));
    }));
    const createObjectURL = vi.fn(() => "blob:synthetic-figure");
    const revokeObjectURL = vi.fn();
    vi.stubGlobal("URL", class extends URL {
      static createObjectURL = createObjectURL;
      static revokeObjectURL = revokeObjectURL;
    });
    const wrapper = mount(PastExamQuestionCard, { props: {
      question: { ...question, prompt_blocks: [{
        kind: "image", text: "合成测试图",
        asset_url: "/api/v1/learning/knowledge-points/OS408-MM-KP-03/assets/OS408-MM-ASSET-EXAM-2018-45?course_id=synthetic&stage_source_id=synthetic&path_type=exam_408"
      }] },
      accessToken: "synthetic-test-token"
    } });
    await flushPromises();
    expect(calls).toHaveLength(1);
    expect(calls[0].headers).toMatchObject({ Authorization: "Bearer synthetic-test-token" });
    expect(wrapper.get("img").attributes("src")).toBe("blob:synthetic-figure");
    expect(wrapper.html()).not.toContain("synthetic-test-token");
    wrapper.unmount();
    expect(revokeObjectURL).toHaveBeenCalledWith("blob:synthetic-figure");
  });
});
