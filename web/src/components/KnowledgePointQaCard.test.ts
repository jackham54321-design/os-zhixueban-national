import { flushPromises, mount, type VueWrapper } from "@vue/test-utils";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { nextTick } from "vue";
import { createMemoryHistory } from "vue-router";

import {
  ApiError,
  askKnowledgePointQuestion,
  forgetKnowledgePointQaMemory,
  listKnowledgePointQaMemory,
  type KnowledgePointQaResponse
} from "../api";
import { createAppRouter } from "../router";
import KnowledgePointQaCard from "./KnowledgePointQaCard.vue";

vi.mock("../api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../api")>();
  return {
    ...actual,
    askKnowledgePointQuestion: vi.fn(),
    listKnowledgePointQaMemory: vi.fn().mockResolvedValue({
      content_version_id: "content-version-1",
      items: []
    }),
    forgetKnowledgePointQaMemory: vi.fn().mockResolvedValue(undefined)
  };
});

const props = {
  accessToken: "student-token",
  courseId: "course-1",
  contentVersionId: "content-version-1",
  stageSourceId: "STG-01-1",
  pointSourceId: "KP-01-001",
  pointName: "进程的定义"
};

const citation = {
  evidence_id: "E01",
  label: "进程的定义",
  source_reference: "OS2 第二章第 60—79 行",
  content_version_label: "v1.9"
};

function qaResponse(
  result: KnowledgePointQaResponse["result"],
  overrides: Partial<KnowledgePointQaResponse> = {}
): KnowledgePointQaResponse {
  return {
    request_id: "interaction-1",
    result,
    answer: result === "answered" ? "进程是程序的一次执行过程。" : null,
    boundary_message: null,
    clarification_prompt: null,
    redirect_target: null,
    citations: result === "answered" ? [citation] : [],
    content_version_id: props.contentVersionId,
    ...overrides
  };
}

async function mountCard(): Promise<VueWrapper> {
  const router = createAppRouter(createMemoryHistory());
  await router.push(
    "/learn/points/KP-01-001?courseId=course-1&stageId=STG-01-1"
  );
  await router.isReady();
  return mount(KnowledgePointQaCard, {
    props,
    attachTo: document.body,
    global: { plugins: [router] }
  });
}

async function submitQuestion(
  wrapper: VueWrapper,
  question = "进程是什么？"
): Promise<void> {
  await wrapper.get("textarea[name='knowledge-point-question']").setValue(
    question
  );
  await wrapper.get("form").trigger("submit");
  await flushPromises();
}

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((resolvePromise, rejectPromise) => {
    resolve = resolvePromise;
    reject = rejectPromise;
  });
  return { promise, resolve, reject };
}

describe("KnowledgePointQaCard", () => {
  beforeEach(() => {
    vi.mocked(askKnowledgePointQuestion).mockReset();
    vi.mocked(listKnowledgePointQaMemory).mockReset();
    vi.mocked(listKnowledgePointQaMemory).mockResolvedValue({
      content_version_id: props.contentVersionId,
      items: []
    });
    vi.mocked(forgetKnowledgePointQaMemory).mockReset();
    vi.mocked(forgetKnowledgePointQaMemory).mockResolvedValue(undefined);
  });

  afterEach(() => {
    vi.useRealTimers();
    document.body.innerHTML = "";
  });

  it("moves from idle to loading, keeps the question, and cancels only page waiting", async () => {
    const pending = deferred<KnowledgePointQaResponse>();
    vi.mocked(askKnowledgePointQuestion).mockReturnValue(pending.promise);
    const wrapper = await mountCard();

    expect(wrapper.attributes("data-state")).toBe("idle");
    expect(wrapper.text()).toContain("依据当前课程资料回答");
    expect(wrapper.text()).toContain("其他知识点记忆可按需展开");

    const question = "为什么进程不是程序本身？";
    await wrapper.get("textarea").setValue(question);
    await wrapper.get("form").trigger("submit");
    await nextTick();

    expect(wrapper.attributes("data-state")).toBe("loading");
    expect(wrapper.get("textarea").element).toHaveProperty("value", question);
    expect(
      wrapper.get("[data-action='submit-qa']").attributes("disabled")
    ).toBeDefined();
    expect(wrapper.get(".qa-loading").attributes("aria-live")).toBe("polite");
    const call = vi.mocked(askKnowledgePointQuestion).mock.calls[0];
    expect(call?.[0]).toBe(props.accessToken);
    expect(call?.[1]).toBe(props.pointSourceId);
    expect(call?.[2]).toMatch(/^qa:/);
    expect(call?.[3]).toEqual({
      course_id: props.courseId,
      content_version_id: props.contentVersionId,
      stage_source_id: props.stageSourceId,
      path_type: "beginner",
      question,
      previous_turns: []
    });
    expect(call?.[4]).toBeInstanceOf(AbortSignal);

    await wrapper.get("[data-action='cancel-qa']").trigger("click");

    expect((call?.[4] as AbortSignal).aborted).toBe(true);
    expect(wrapper.attributes("data-state")).toBe("idle");
    expect(wrapper.text()).toContain("已停止页面等待");
    expect(wrapper.text()).toContain("后台可能仍在处理");
    expect(wrapper.get("textarea").element).toHaveProperty("value", question);
    wrapper.unmount();
  });

  it("shows an answered result, real citations, and escapes model HTML", async () => {
    vi.mocked(askKnowledgePointQuestion).mockResolvedValue(
      qaResponse("answered", {
        answer: "<img src=x onerror=alert(1)>进程是动态执行。"
      })
    );
    const wrapper = await mountCard();

    await submitQuestion(wrapper);

    expect(wrapper.attributes("data-state")).toBe("answered");
    expect(wrapper.get(".qa-answer").text()).toContain("进程是动态执行");
    expect(wrapper.find(".qa-answer img").exists()).toBe(false);
    expect(wrapper.get(".qa-citations").text()).toContain("进程的定义");
    expect(wrapper.get(".qa-citations").text()).toContain(
      "OS2 第二章第 60—79 行"
    );
    expect(wrapper.get(".qa-citations").text()).toContain("v1.9");
    expect(
      wrapper.get(".qa-answer").element.compareDocumentPosition(
        wrapper.get(".qa-citations").element
      ) & Node.DOCUMENT_POSITION_FOLLOWING
    ).toBeTruthy();
    expect(wrapper.find("[v-html]").exists()).toBe(false);
    wrapper.unmount();
  });

  it("separates the supported answer from the unsupported boundary", async () => {
    vi.mocked(askKnowledgePointQuestion).mockResolvedValue(
      qaResponse("partial", {
        answer: "进程控制块保存进程管理信息。",
        boundary_message: "当前资料不能确认特定系统的实现细节。",
        citations: [citation]
      })
    );
    const wrapper = await mountCard();

    await submitQuestion(wrapper);

    expect(wrapper.attributes("data-state")).toBe("partial");
    expect(wrapper.get(".qa-answer").text()).toContain("进程控制块");
    expect(wrapper.get(".qa-boundary").text()).toContain(
      "当前资料不能确认特定系统的实现细节"
    );
    expect(wrapper.find(".qa-citations").exists()).toBe(true);
    wrapper.unmount();
  });

  it("asks for clarification while preserving and focusing the original question", async () => {
    vi.mocked(askKnowledgePointQuestion).mockResolvedValue(
      qaResponse("needs_clarification", {
        clarification_prompt: "你想问进程的定义，还是进程与线程的区别？"
      })
    );
    const wrapper = await mountCard();
    const question = "它们有什么区别？";

    await submitQuestion(wrapper, question);
    await nextTick();

    const textarea = wrapper.get("textarea");
    expect(wrapper.attributes("data-state")).toBe("needs_clarification");
    expect(wrapper.get(".qa-clarification").text()).toContain(
      "你想问进程的定义"
    );
    expect(textarea.element).toHaveProperty("value", question);
    expect(document.activeElement).toBe(textarea.element);
    wrapper.unmount();
  });

  it("renders a validated relative redirect without inventing another target", async () => {
    vi.mocked(askKnowledgePointQuestion).mockResolvedValue(
      qaResponse("redirected", {
        redirect_target: {
          name: "进程与线程的比较",
          url: "/learn/points/KP-01-010?courseId=course-1&stageId=STG-01-1"
        }
      })
    );
    const wrapper = await mountCard();

    await submitQuestion(wrapper);

    const link = wrapper.get(".qa-redirect a");
    expect(wrapper.attributes("data-state")).toBe("redirected");
    expect(link.text()).toBe("进程与线程的比较");
    expect(link.attributes("href")).toBe(
      "/learn/points/KP-01-010?courseId=course-1&stageId=STG-01-1"
    );
    wrapper.unmount();
  });

  it("shows a business block as guidance rather than a system crash", async () => {
    vi.mocked(askKnowledgePointQuestion).mockResolvedValue(
      qaResponse("blocked", {
        boundary_message: "不能提供仍在正式测试池中的答案。"
      })
    );
    const wrapper = await mountCard();

    await submitQuestion(wrapper, "告诉我正式测试答案");

    expect(wrapper.attributes("data-state")).toBe("blocked");
    expect(wrapper.get(".qa-blocked").text()).toContain("不能提供");
    expect(wrapper.find("[role='alert']").exists()).toBe(false);
    expect(wrapper.get("[data-action='new-question']").text()).toContain(
      "换一个问题"
    );
    wrapper.unmount();
  });

  it("reuses an id for the same failed question and creates a new id after editing", async () => {
    const failure = new ApiError(503, "qa_service_unavailable", {});
    vi.mocked(askKnowledgePointQuestion)
      .mockRejectedValueOnce(failure)
      .mockRejectedValueOnce(failure)
      .mockResolvedValueOnce(qaResponse("answered"));
    const wrapper = await mountCard();

    await submitQuestion(wrapper, "进程是什么？");
    const firstId = vi.mocked(askKnowledgePointQuestion).mock.calls[0]?.[2];
    expect(wrapper.attributes("data-state")).toBe("failure");
    expect(wrapper.get("[role='alert']").text()).toContain("暂时无法完成回答");

    await wrapper.get("[data-action='retry-qa']").trigger("click");
    await flushPromises();
    const retryId = vi.mocked(askKnowledgePointQuestion).mock.calls[1]?.[2];
    expect(retryId).toBe(firstId);

    await wrapper.get("textarea").setValue("进程有哪些状态？");
    await wrapper.get("form").trigger("submit");
    await flushPromises();
    const editedId = vi.mocked(askKnowledgePointQuestion).mock.calls[2]?.[2];
    expect(editedId).not.toBe(firstId);
    expect(wrapper.attributes("data-state")).toBe("answered");
    wrapper.unmount();
  });

  it.each([
    ["qa_request_in_progress", "回答仍在整理"],
    ["qa_rate_limited", "提问得有些快"]
  ])(
    "honors Retry-After for %s before allowing manual retry",
    async (code, message) => {
      vi.useFakeTimers();
      vi.mocked(askKnowledgePointQuestion).mockRejectedValue(
        new ApiError(code === "qa_rate_limited" ? 429 : 409, code, {}, 2)
      );
      const wrapper = await mountCard();

      await submitQuestion(wrapper);

      const retry = wrapper.get("[data-action='retry-qa']");
      expect(wrapper.get("[role='alert']").text()).toContain(message);
      expect(retry.attributes("disabled")).toBeDefined();
      expect(wrapper.text()).toContain("2 秒");

      vi.advanceTimersByTime(2000);
      await nextTick();

      expect(wrapper.get("[data-action='retry-qa']").attributes("disabled"))
        .toBeUndefined();
      wrapper.unmount();
    }
  );

  it("refreshes a changed course version and waits for student confirmation with a new id", async () => {
    vi.mocked(askKnowledgePointQuestion)
      .mockResolvedValueOnce(qaResponse("answered"))
      .mockRejectedValueOnce(
        new ApiError(409, "content_version_changed", {})
      )
      .mockResolvedValueOnce(
        qaResponse("answered", { content_version_id: "content-version-2" })
    );
    const wrapper = await mountCard();

    await submitQuestion(wrapper, "进程是什么？");
    await wrapper.get("[data-action='continue-conversation']").trigger("click");
    await submitQuestion(wrapper, "为什么说它是动态的？");
    const oldId = vi.mocked(askKnowledgePointQuestion).mock.calls[1]?.[2];

    expect(wrapper.emitted("refresh-point")).toHaveLength(1);
    expect(wrapper.get("textarea").element).toHaveProperty(
      "value",
      "为什么说它是动态的？"
    );
    expect(wrapper.find("[data-action='retry-qa']").exists()).toBe(false);

    await wrapper.setProps({ contentVersionId: "content-version-2" });
    await nextTick();

    expect(wrapper.text()).toContain("课程内容已经更新");
    expect(wrapper.find(".qa-conversation-history").exists()).toBe(false);
    await wrapper.get("[data-action='confirm-version-retry']").trigger("click");
    await flushPromises();

    const newCall = vi.mocked(askKnowledgePointQuestion).mock.calls[2];
    expect(newCall?.[2]).not.toBe(oldId);
    expect(newCall?.[3].content_version_id).toBe("content-version-2");
    expect(newCall?.[3].previous_turns).toEqual([]);
    expect(wrapper.attributes("data-state")).toBe("answered");
    wrapper.unmount();
  });

  it("refreshes a same-version replacement and resubmits only with its new binding", async () => {
    vi.mocked(askKnowledgePointQuestion)
      .mockRejectedValueOnce(new ApiError(409, "content_generation_changed", {}))
      .mockResolvedValueOnce(qaResponse("answered"));
    const wrapper = await mountCard();
    await wrapper.setProps({ pathType: "exam_408", coursePathBindingId: "a1" });
    await submitQuestion(wrapper);
    const oldCall = vi.mocked(askKnowledgePointQuestion).mock.calls[0];
    expect(oldCall?.[3].course_path_binding_id).toBe("a1");
    expect(wrapper.emitted("refresh-point")).toHaveLength(1);
    expect(wrapper.find("[data-action='retry-qa']").exists()).toBe(false);
    await wrapper.setProps({ coursePathBindingId: "a2" });
    await nextTick();
    await wrapper.get("[data-action='confirm-version-retry']").trigger("click");
    await flushPromises();
    const newCall = vi.mocked(askKnowledgePointQuestion).mock.calls[1];
    expect(newCall?.[3].course_path_binding_id).toBe("a2");
    expect(newCall?.[2]).not.toBe(oldCall?.[2]);
    expect(newCall?.[3].previous_turns).toEqual([]);
    expect(wrapper.attributes("data-state")).toBe("answered");
    wrapper.unmount();
  });

  it("continues with a verified prior turn and keeps it visible on this page", async () => {
    vi.mocked(askKnowledgePointQuestion)
      .mockResolvedValueOnce(qaResponse("answered"))
      .mockResolvedValueOnce(
        qaResponse("answered", {
          answer: "动态表示进程会经历创建、运行和结束。"
        })
      );
    const wrapper = await mountCard();

    const firstQuestion = "进程是什么？";
    await submitQuestion(wrapper, firstQuestion);
    expect(wrapper.text()).toContain("进程是程序的一次执行过程");
    const firstId = vi.mocked(askKnowledgePointQuestion).mock.calls[0]?.[2];

    await wrapper.get("[data-action='continue-conversation']").trigger("click");
    await nextTick();

    expect(wrapper.attributes("data-state")).toBe("idle");
    expect(wrapper.get("textarea").element).toHaveProperty("value", "");
    expect(wrapper.get(".qa-conversation-history").text()).toContain(
      "进程是程序的一次执行过程"
    );
    expect(document.activeElement).toBe(wrapper.get("textarea").element);

    await submitQuestion(wrapper, "为什么说它是动态的？");

    expect(vi.mocked(askKnowledgePointQuestion).mock.calls[1]?.[3]).toEqual({
      course_id: props.courseId,
      content_version_id: props.contentVersionId,
      stage_source_id: props.stageSourceId,
      path_type: "beginner",
      question: "为什么说它是动态的？",
      previous_turns: [
        {
          client_request_id: firstId,
          question: firstQuestion
        }
      ]
    });
    expect(wrapper.text()).toContain("动态表示进程会经历创建");
    wrapper.unmount();
  });

  it("clears local turns when the page moves to another knowledge point", async () => {
    vi.mocked(askKnowledgePointQuestion).mockResolvedValue(
      qaResponse("answered")
    );
    const wrapper = await mountCard();

    await submitQuestion(wrapper);
    await wrapper.get("[data-action='continue-conversation']").trigger("click");
    expect(wrapper.text()).toContain("进程是程序的一次执行过程");

    await wrapper.setProps({
      pointSourceId: "KP-01-002",
      pointName: "进程的特征"
    });
    await nextTick();

    expect(wrapper.attributes("data-state")).toBe("idle");
    expect(wrapper.get("textarea").element).toHaveProperty("value", "");
    expect(wrapper.text()).not.toContain("进程是程序的一次执行过程");
    expect(wrapper.text()).toContain("进程的特征");
    expect(document.activeElement).not.toBe(wrapper.get("textarea").element);
    wrapper.unmount();
  });

  it("clears local turns when the learning path changes", async () => {
    vi.mocked(askKnowledgePointQuestion)
      .mockResolvedValueOnce(qaResponse("answered"))
      .mockResolvedValueOnce(qaResponse("answered"));
    const wrapper = await mountCard();

    await submitQuestion(wrapper, "进程是什么？");
    await wrapper.get("[data-action='continue-conversation']").trigger("click");
    expect(wrapper.find(".qa-conversation-history").exists()).toBe(true);

    await wrapper.setProps({ pathType: "final_review" });
    await nextTick();

    expect(wrapper.find(".qa-conversation-history").exists()).toBe(false);
    await submitQuestion(wrapper, "期末复习时该怎么理解？");
    expect(vi.mocked(askKnowledgePointQuestion).mock.calls[1]?.[3]).toMatchObject({
      path_type: "final_review",
      previous_turns: []
    });
    wrapper.unmount();
  });

  it("keeps only the latest three turns and drops oldest questions over the text budget", async () => {
    vi.mocked(askKnowledgePointQuestion).mockResolvedValue(
      qaResponse("answered")
    );
    const wrapper = await mountCard();
    const questions = [
      `甲${"一".repeat(699)}`,
      `乙${"二".repeat(699)}`,
      `丙${"三".repeat(699)}`,
      "丁：最后一问"
    ];

    for (const currentQuestion of questions) {
      await submitQuestion(wrapper, currentQuestion);
      await wrapper
        .get("[data-action='continue-conversation']")
        .trigger("click");
    }
    await submitQuestion(wrapper, "继续解释");

    const previousTurns =
      vi.mocked(askKnowledgePointQuestion).mock.calls[4]?.[3]
        .previous_turns ?? [];
    expect(previousTurns).toHaveLength(3);
    expect(previousTurns.map((turn) => turn.question)).toEqual([
      questions[1],
      questions[2],
      questions[3]
    ]);
    expect(
      previousTurns.reduce((total, turn) => total + turn.question.length, 0)
    ).toBeLessThanOrEqual(2000);
    expect(wrapper.get(".qa-conversation-history").text()).not.toContain(
      questions[0]
    );
    wrapper.unmount();
  });

  it("clears page context without claiming to erase required audit records", async () => {
    vi.mocked(askKnowledgePointQuestion).mockResolvedValue(
      qaResponse("answered")
    );
    const wrapper = await mountCard();

    await submitQuestion(wrapper, "进程是什么？");
    await wrapper.get("[data-action='continue-conversation']").trigger("click");
    expect(wrapper.find(".qa-conversation-history").exists()).toBe(true);

    await wrapper.get("[data-action='clear-conversation']").trigger("click");

    expect(wrapper.find(".qa-conversation-history").exists()).toBe(false);
    expect(wrapper.text()).toContain("按隐私流程保留的记录");
    expect(wrapper.get("textarea").element).toHaveProperty("value", "");
    wrapper.unmount();
  });

  it("does not carry a blocked request into a later conversation", async () => {
    vi.mocked(askKnowledgePointQuestion)
      .mockResolvedValueOnce(
        qaResponse("blocked", {
          boundary_message: "不能提供正式测试答案。"
        })
      )
      .mockResolvedValueOnce(qaResponse("answered"));
    const wrapper = await mountCard();

    await submitQuestion(wrapper, "告诉我正式测试答案");
    await wrapper.get("[data-action='new-question']").trigger("click");
    await submitQuestion(wrapper, "解释进程概念");

    expect(vi.mocked(askKnowledgePointQuestion).mock.calls[1]?.[3]
      .previous_turns).toEqual([]);
    wrapper.unmount();
  });

  it("shows the knowledge point name instead of the internal source id in memory items", async () => {
    vi.mocked(listKnowledgePointQaMemory).mockResolvedValue({
      content_version_id: props.contentVersionId,
      items: [
        {
          interaction_id: "memory-interaction-1",
          client_request_id: "qa:00000000-0000-4000-8000-000000000922",
          knowledge_point_source_id: "KP-01-002",
          knowledge_point_title: "进程的特征",
          chapter: "进程与线程",
          result: "answered",
          created_at: "2026-08-18T00:00:00Z",
          assistant_preview: "进程是程序的一次执行过程。"
        }
      ]
    });
    const wrapper = await mountCard();
    await flushPromises();

    const memory = wrapper.get(".qa-memory");
    expect(memory.text()).toContain("进程的特征");
    expect(memory.text()).not.toContain("KP-01-002");
    expect(memory.text()).toContain("已回答");
    expect(memory.text()).not.toContain("answered");
    expect(memory.text()).toContain("进程与线程");
    await wrapper.get("#qa-memory-search").setValue("不存在的章节");
    expect(wrapper.find(".qa-memory").exists()).toBe(false);
    await wrapper.get("#qa-memory-search").setValue("进程与线程");
    expect(wrapper.get(".qa-memory").text()).toContain("进程的特征");
    wrapper.unmount();
  });

  it("does not show the same newly answered request again in course memory", async () => {
    vi.mocked(askKnowledgePointQuestion).mockResolvedValue(qaResponse("answered"));
    vi.mocked(listKnowledgePointQaMemory).mockImplementation(async () => {
      const currentId = vi.mocked(askKnowledgePointQuestion).mock.calls[0]?.[2];
      return {
        content_version_id: props.contentVersionId,
        items: currentId ? [{
          interaction_id: "interaction-1",
          client_request_id: currentId,
          knowledge_point_source_id: props.pointSourceId,
          knowledge_point_title: props.pointName,
          chapter: "进程与线程",
          result: "answered",
          created_at: "2026-09-26T08:00:00Z",
          assistant_preview: "进程是程序的一次执行过程。"
        }] : []
      };
    });
    const wrapper = await mountCard();
    await submitQuestion(wrapper, "进程是什么？");
    expect(wrapper.get(".qa-result").text()).toContain("进程是程序的一次执行过程");
    expect(wrapper.find("[data-memory-scope='current-point']").exists()).toBe(false);
    await wrapper.get("[data-action='continue-conversation']").trigger("click");
    expect(wrapper.get(".qa-conversation-history").text()).toContain("进程是什么");
    expect(wrapper.find("[data-memory-scope='current-point']").exists()).toBe(false);
    wrapper.unmount();
  });

  it("searches beyond the first memory page and loads more without invoking the model", async () => {
    const item = {
      interaction_id: "memory-page-1",
      client_request_id: "qa:memory-page-1",
      knowledge_point_source_id: props.pointSourceId,
      knowledge_point_title: props.pointName,
      chapter: "进程与线程",
      result: "answered",
      created_at: "2026-09-26T08:00:00Z",
      assistant_preview: "进程的相关回答"
    };
    vi.mocked(listKnowledgePointQaMemory)
      .mockResolvedValueOnce({ content_version_id: props.contentVersionId, items: [item], next_offset: 50 })
      .mockResolvedValueOnce({ content_version_id: props.contentVersionId, items: [{
        ...item,
        interaction_id: "memory-page-2",
        client_request_id: "qa:memory-page-2"
      }], next_offset: null })
      .mockResolvedValueOnce({ content_version_id: props.contentVersionId, items: [{
        ...item,
        interaction_id: "memory-search",
        client_request_id: "qa:memory-search",
        assistant_preview: "PCB 对应的历史回答"
      }], next_offset: null });
    const wrapper = await mountCard();
    await flushPromises();
    await wrapper.get("[data-action='load-more-memory']").trigger("click");
    await flushPromises();
    expect(wrapper.findAll("[data-memory-scope='current-point'] li")).toHaveLength(2);
    expect(vi.mocked(listKnowledgePointQaMemory).mock.calls[1]?.[4]).toEqual({
      keyword: "", offset: 50, limit: 50
    });
    await wrapper.get("#qa-memory-search").setValue("PCB");
    await wrapper.get("[data-action='search-all-memory']").trigger("click");
    await flushPromises();
    expect(vi.mocked(listKnowledgePointQaMemory).mock.calls[2]?.[4]).toEqual({
      keyword: "PCB", offset: 0, limit: 50
    });
    expect(wrapper.get("[data-memory-scope='current-point']").text()).toContain("PCB 对应的历史回答");
    expect(askKnowledgePointQuestion).not.toHaveBeenCalled();
    wrapper.unmount();
  });

  it("shows current-point memory first and keeps other course memory collapsed", async () => {
    vi.mocked(listKnowledgePointQaMemory).mockResolvedValue({
      content_version_id: props.contentVersionId,
      items: [
        {
          interaction_id: "memory-current",
          client_request_id: "qa:00000000-0000-4000-8000-000000000930",
          knowledge_point_source_id: props.pointSourceId,
          knowledge_point_title: "进程的定义",
          result: "answered",
          created_at: "2026-08-18T00:00:00Z",
          assistant_preview: "当前知识点记忆"
        },
        {
          interaction_id: "memory-other",
          client_request_id: "qa:00000000-0000-4000-8000-000000000931",
          knowledge_point_source_id: "KP-01-002",
          knowledge_point_title: "进程的特征",
          result: "answered",
          created_at: "2026-08-18T00:01:00Z",
          assistant_preview: "其他知识点记忆"
        }
      ]
    });
    const wrapper = await mountCard();
    await flushPromises();

    const current = wrapper.get("[data-memory-scope='current-point']");
    expect(current.text()).toContain("当前知识点记忆");
    expect(current.text()).not.toContain("其他知识点记忆");

    const other = wrapper.get("details[data-memory-scope='other-points']");
    expect(other.attributes("open")).toBeUndefined();
    expect(other.text()).toContain("其他知识点记忆");
    expect(other.text()).not.toContain("当前知识点记忆");
    wrapper.unmount();
  });

  it("renders human labels for every known memory result code and falls back safely", async () => {
    vi.mocked(listKnowledgePointQaMemory).mockResolvedValue({
      content_version_id: props.contentVersionId,
      items: [
        {
          interaction_id: "memory-answered",
          client_request_id: "qa:00000000-0000-4000-8000-000000000923",
          knowledge_point_source_id: "KP-01-001",
          knowledge_point_title: "进程的定义",
          result: "answered",
          created_at: "2026-08-18T00:00:00Z",
          assistant_preview: null
        },
        {
          interaction_id: "memory-partial",
          client_request_id: "qa:00000000-0000-4000-8000-000000000924",
          knowledge_point_source_id: "KP-01-001",
          knowledge_point_title: "进程的状态",
          result: "partial",
          created_at: "2026-08-18T00:00:00Z",
          assistant_preview: null
        },
        {
          interaction_id: "memory-clarification",
          client_request_id: "qa:00000000-0000-4000-8000-000000000925",
          knowledge_point_source_id: "KP-01-001",
          knowledge_point_title: "进程的创建",
          result: "needs_clarification",
          created_at: "2026-08-18T00:00:00Z",
          assistant_preview: null
        },
        {
          interaction_id: "memory-redirected",
          client_request_id: "qa:00000000-0000-4000-8000-000000000926",
          knowledge_point_source_id: "KP-01-001",
          knowledge_point_title: "进程的终止",
          result: "redirected",
          created_at: "2026-08-18T00:00:00Z",
          assistant_preview: null
        },
        {
          interaction_id: "memory-blocked",
          client_request_id: "qa:00000000-0000-4000-8000-000000000927",
          knowledge_point_source_id: "KP-01-001",
          knowledge_point_title: "考试边界",
          result: "blocked",
          created_at: "2026-08-18T00:00:00Z",
          assistant_preview: null
        },
        {
          interaction_id: "memory-unknown",
          client_request_id: "qa:00000000-0000-4000-8000-000000000928",
          knowledge_point_source_id: "KP-01-001",
          knowledge_point_title: "未来码",
          result: "some_future_code",
          created_at: "2026-08-18T00:00:00Z",
          assistant_preview: null
        },
        {
          interaction_id: "memory-null",
          client_request_id: "qa:00000000-0000-4000-8000-000000000929",
          knowledge_point_source_id: "KP-01-001",
          knowledge_point_title: "空结果",
          result: null,
          created_at: "2026-08-18T00:00:00Z",
          assistant_preview: null
        }
      ]
    });
    const wrapper = await mountCard();
    await flushPromises();

    const memory = wrapper.get(".qa-memory");
    expect(memory.text()).toContain("已回答");
    expect(memory.text()).toContain("已部分回答");
    expect(memory.text()).toContain("需补充澄清");
    expect(memory.text()).toContain("已引导至相关资料");
    expect(memory.text()).toContain("已拦截并说明边界");
    expect(memory.text()).toContain("已完成");
    expect(memory.text()).not.toContain("answered");
    expect(memory.text()).not.toContain("partial");
    expect(memory.text()).not.toContain("needs_clarification");
    expect(memory.text()).not.toContain("redirected");
    expect(memory.text()).not.toContain("blocked");
    expect(memory.text()).not.toContain("some_future_code");
    wrapper.unmount();
  });

  it("binds 408 questions and memory requests to the active path", async () => {
    vi.mocked(askKnowledgePointQuestion).mockResolvedValue(
      qaResponse("answered")
    );
    const router = createAppRouter(createMemoryHistory());
    await router.push(
      "/learn/points/KP-01-001?courseId=course-1&stageId=WD408-STG-01-01&pathType=exam_408"
    );
    await router.isReady();
    const wrapper = mount(KnowledgePointQaCard, {
      props: {
        ...props,
        stageSourceId: "WD408-STG-01-01",
        pathType: "exam_408"
      },
      attachTo: document.body,
      global: { plugins: [router] }
    });
    await flushPromises();

    await submitQuestion(wrapper);

    expect(vi.mocked(askKnowledgePointQuestion).mock.calls[0]?.[3]).toMatchObject({
      path_type: "exam_408",
      stage_source_id: "WD408-STG-01-01"
    });
    expect(vi.mocked(listKnowledgePointQaMemory).mock.calls.at(-1)).toEqual([
      props.accessToken,
      props.courseId,
      props.contentVersionId,
      "exam_408",
      { keyword: "", offset: 0, limit: 50 }
    ]);
    wrapper.unmount();
  });

  it("ignores a stale memory response after course and version change", async () => {
    const stale = deferred<Awaited<ReturnType<typeof listKnowledgePointQaMemory>>>();
    const current = deferred<Awaited<ReturnType<typeof listKnowledgePointQaMemory>>>();
    vi.mocked(listKnowledgePointQaMemory)
      .mockReturnValueOnce(stale.promise)
      .mockReturnValueOnce(current.promise);
    const wrapper = await mountCard();

    await wrapper.setProps({
      courseId: "course-2",
      contentVersionId: "content-version-2",
      pointSourceId: "KP-02-001",
      pointName: "线程的定义"
    });
    current.resolve({
      content_version_id: "content-version-2",
      items: [
        {
          interaction_id: "memory-current-course",
          client_request_id: "qa:00000000-0000-4000-8000-000000000941",
          knowledge_point_source_id: "KP-02-001",
          knowledge_point_title: "线程的定义",
          result: "answered",
          created_at: "2026-08-29T00:00:00Z",
          assistant_preview: "当前课程记忆"
        }
      ]
    });
    await flushPromises();
    stale.resolve({
      content_version_id: props.contentVersionId,
      items: [
        {
          interaction_id: "memory-stale-course",
          client_request_id: "qa:00000000-0000-4000-8000-000000000942",
          knowledge_point_source_id: props.pointSourceId,
          knowledge_point_title: props.pointName,
          result: "answered",
          created_at: "2026-08-28T00:00:00Z",
          assistant_preview: "旧课程记忆"
        }
      ]
    });
    await flushPromises();

    expect(wrapper.text()).toContain("当前课程记忆");
    expect(wrapper.text()).not.toContain("旧课程记忆");
    wrapper.unmount();
  });

  it("keeps a memory item visible and reports when forgetting fails", async () => {
    vi.mocked(listKnowledgePointQaMemory).mockResolvedValue({
      content_version_id: props.contentVersionId,
      items: [
        {
          interaction_id: "memory-forget-failure",
          client_request_id: "qa:00000000-0000-4000-8000-000000000943",
          knowledge_point_source_id: props.pointSourceId,
          knowledge_point_title: props.pointName,
          result: "answered",
          created_at: "2026-08-29T00:00:00Z",
          assistant_preview: "仍应保留的记忆"
        }
      ]
    });
    vi.mocked(forgetKnowledgePointQaMemory).mockRejectedValue(
      new ApiError(503, "qa_service_unavailable", {})
    );
    const wrapper = await mountCard();
    await flushPromises();

    await wrapper
      .get("[data-action='forget-memory-memory-forget-failure']")
      .trigger("click");
    await flushPromises();

    expect(wrapper.get("[role='alert']").text()).toContain("删除这条记忆失败");
    expect(wrapper.text()).toContain("仍应保留的记忆");
    wrapper.unmount();
  });

  it("ignores a stale forget failure after course and version change", async () => {
    const pendingForget = deferred<void>();
    vi.mocked(listKnowledgePointQaMemory).mockResolvedValue({
      content_version_id: props.contentVersionId,
      items: [
        {
          interaction_id: "memory-stale-forget",
          client_request_id: "qa:00000000-0000-4000-8000-000000000944",
          knowledge_point_source_id: props.pointSourceId,
          knowledge_point_title: props.pointName,
          result: "answered",
          created_at: "2026-08-29T00:00:00Z",
          assistant_preview: "旧课程记忆"
        }
      ]
    });
    vi.mocked(forgetKnowledgePointQaMemory).mockReturnValue(
      pendingForget.promise
    );
    const wrapper = await mountCard();
    await flushPromises();

    await wrapper
      .get("[data-action='forget-memory-memory-stale-forget']")
      .trigger("click");
    await wrapper.setProps({
      courseId: "course-2",
      contentVersionId: "content-version-2",
      pointSourceId: "KP-02-001",
      pointName: "线程的定义"
    });
    await flushPromises();
    pendingForget.reject(new Error("old forget failed"));
    await flushPromises();

    expect(wrapper.find("[role='alert']").exists()).toBe(false);
    expect(wrapper.text()).not.toContain("删除这条记忆失败");
    wrapper.unmount();
  });
});
