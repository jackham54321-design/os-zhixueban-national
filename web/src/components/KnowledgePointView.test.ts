import { flushPromises, mount } from "@vue/test-utils";
import { afterEach, describe, expect, it, vi } from "vitest";
import { createMemoryHistory, createRouter, type RouteLocationNormalized } from "vue-router";

import type { KnowledgePointNavigation, TeachingContentBlock } from "../api";
import {
  knowledgePointFixture,
  okJson,
  positionFixture
} from "../test/fixtures";
import { mountWithRouter } from "../test/mountWithRouter";
import { createAppRouter } from "../router";
import KnowledgePointView from "./KnowledgePointView.vue";

function errorJson(status: number, code: string): Response {
  return new Response(JSON.stringify({ detail: { code } }), {
    status,
    headers: { "Content-Type": "application/json" }
  });
}

function requestMethod(init?: RequestInit): string {
  return init?.method ?? "GET";
}

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((resolvePromise) => {
    resolve = resolvePromise;
  });
  return { promise, resolve };
}

describe("KnowledgePointView", () => {
  it("explains isolated legacy questions without displaying old teaching content", async () => {
    vi.stubGlobal("fetch", vi.fn<typeof fetch>(async () => errorJson(409, "school_final_legacy_pool_isolated")));
    const wrapper = await mountWithRouter(KnowledgePointView,
      "/learn/points/KP-01-001?courseId=course-1&stageId=STG-01-1&pathType=final_review");
    await flushPromises();
    expect(wrapper.get("[role='alert']").text()).toContain("隔离");
    expect(wrapper.get("[role='alert']").text()).toContain("记录");
    expect(wrapper.find("[data-original-teaching-content]").exists()).toBe(false);
    wrapper.unmount();
  });
  it.each([
    ["final_review", "61aabc54-0a07-4b4f-9e5a-e040fb317958", true],
    ["beginner", "61aabc54-0a07-4b4f-9e5a-e040fb317958", false],
    ["exam_408", "61aabc54-0a07-4b4f-9e5a-e040fb317958", false],
    ["final_review", "another-content-version", false]
  ] as const)("limits local source metadata to the audited final version: %s %s", async (pathType, version, visible) => {
    const body = "保留既有讲解、例题和交互逻辑";
    vi.stubGlobal("fetch", vi.fn<typeof fetch>().mockImplementation((_input, init) => Promise.resolve(okJson(
      requestMethod(init) === "PUT" ? positionFixture : { ...knowledgePointFixture,
        source_id: "KP-02-023", content_version_id: version,
        teaching_blocks: [{ source_id: "source-scope-check", block_order: 1, block_type: "paragraph",
          text: body, title: null, payload: { reading_layer: "brief" }, asset_source_id: null,
          asset_url: null, source_reference: "原有来源标识" }]
      }
    ))));
    const wrapper = await mountWithRouter(KnowledgePointView,
      `/learn/points/KP-02-023?courseId=course-1&stageId=STG-02-2&pathType=${pathType}`);
    await flushPromises();
    expect(wrapper.get(".teaching-prose").text()).toBe(body);
    expect(wrapper.get(".teaching-source-index").text().includes("L3-Proc-IPC_1.pptx")).toBe(visible);
    expect(wrapper.get(".teaching-source-index").text().includes("原有来源标识")).toBe(!visible);
    wrapper.unmount();
  });
  it("restores a shared reading fragment when content appears after the route wait expired", async () => {
    vi.useFakeTimers();
    vi.stubGlobal("fetch", vi.fn<typeof fetch>().mockImplementation((_input, init) => Promise.resolve(okJson(
      requestMethod(init) === "PUT" ? positionFixture : { ...knowledgePointFixture, teaching_blocks: [{
        source_id: "late-lesson", block_order: 1, block_type: "paragraph", title: null, text: "延迟出现的正文",
        payload: null, asset_source_id: null, asset_url: null, source_reference: "local-test"
      }] }
    ))));
    const router = createAppRouter(createMemoryHistory());
    await router.push("/learn/points/KP-01-001?courseId=course-1&stageId=STG-01-1#exam408-content-title");
    await router.isReady();
    await vi.advanceTimersByTimeAsync(5100);
    const wrapper = mount(KnowledgePointView, { attachTo: document.body, props: { accessToken: "token", refreshKey: 0 }, global: { plugins: [router] } });
    try {
      await flushPromises(); await vi.advanceTimersByTimeAsync(100);
      expect(document.activeElement?.id).toBe("fusion-lesson-body");
    } finally { wrapper.unmount(); vi.useRealTimers(); }
  });

  it.each(["beginner", "final_review", "exam_408"])("links to the rendered lesson body for %s", async (pathType) => {
    vi.stubGlobal("fetch", vi.fn<typeof fetch>().mockImplementation((_input, init) =>
      Promise.resolve(okJson(requestMethod(init) === "PUT" ? positionFixture : {
        ...knowledgePointFixture,
        teaching_blocks: [{ source_id: "lesson-1", block_order: 1, block_type: "paragraph", text: "实际教学正文", title: null, payload: null, asset_source_id: null, asset_url: null, source_reference: "local-test" }]
      }))
    ));
    const wrapper = await mountWithRouter(KnowledgePointView,
      `/learn/points/KP-01-001?courseId=course-1&stageId=STG-01-1&pathType=${pathType}`);
    await flushPromises();
    const link = wrapper.get(".fusion-begin-reading");
    expect(link.attributes("href")).toBe("#fusion-lesson-body");
    const body = wrapper.get(link.attributes("href")!);
    expect(body.attributes("tabindex")).toBe("-1");
    expect(body.text()).toContain("实际教学正文");
    expect(wrapper.findAll("#fusion-lesson-body")).toHaveLength(1);
    document.body.append(wrapper.element);
    (body.element as HTMLElement).style.scrollMarginTop = "104px";
    const router = wrapper.vm.$router;
    const to = router.resolve(`/learn/points/KP-01-001?courseId=course-1&stageId=STG-01-1&pathType=${pathType}#exam408-content-title`) as RouteLocationNormalized;
    const scroll = Promise.resolve(router.options.scrollBehavior!(to, router.currentRoute.value, null));
    window.dispatchEvent(new CustomEvent("os-agent:knowledge-point-rendered", { detail: { fullPath: to.fullPath } }));
    expect(await scroll).toEqual({ el: body.element, top: 104 });
    expect(document.activeElement).toBe(body.element);
    wrapper.unmount();
  });

  it("adds A+C reading controls and an exact-version practice link only for 408", async () => {
    vi.stubGlobal("fetch", vi.fn<typeof fetch>().mockImplementation((_input, init) =>
      Promise.resolve(okJson(requestMethod(init) === "PUT" ? positionFixture : knowledgePointFixture))
    ));
    const wrapper = await mountWithRouter(KnowledgePointView,
      "/learn/points/KP-01-001?courseId=course-1&stageId=STG-01-1&pathType=exam_408");
    await flushPromises();
    expect(wrapper.classes()).toContain("exam408-reader");
    const practice = new URL(wrapper.get("[data-action='practice-this-408-lesson']").attributes("href")!, "http://localhost");
    expect(practice.pathname).toBe(`/learn/practice/${knowledgePointFixture.stage_source_id}`);
    expect(practice.searchParams.get("version")).toBe(knowledgePointFixture.content_version_id);
    expect(practice.searchParams.get("pathType")).toBe("exam_408");
    await wrapper.get("#exam408-font-size").setValue("20");
    expect(wrapper.attributes("style")).toContain("20px");
    await wrapper.get(".exam408-reading-settings button").trigger("click");
    expect(wrapper.classes()).toContain("exam408-focused");
    wrapper.unmount();
    const beginner = await mountWithRouter(KnowledgePointView,
      "/learn/points/KP-01-001?courseId=course-1&stageId=STG-01-1");
    await flushPromises();
    expect(beginner.find(".exam408-reading-tools").exists()).toBe(false);
    expect(beginner.find("[data-action='practice-this-408-lesson']").exists()).toBe(false);
    localStorage.removeItem("os408-reading-font");
  });
  it("refreshes stale position content instead of retrying the retired generation", async () => {
    let reads = 0;
    const writes: Record<string, unknown>[] = [];
    vi.stubGlobal("fetch", vi.fn<typeof fetch>().mockImplementation((input, init) => {
      if (requestMethod(init) === "PUT") {
        writes.push(JSON.parse(String(init?.body)));
        return Promise.resolve(writes.length === 1
          ? errorJson(409, "content_generation_changed") : okJson(positionFixture));
      }
      if (String(input).includes("/qa/memory")) return Promise.resolve(okJson({items: []}));
      reads += 1;
      return Promise.resolve(okJson({...knowledgePointFixture,
        course_path_binding_id: reads === 1 ? "a1" : "a2"}));
    }));
    const wrapper = await mountWithRouter(KnowledgePointView,
      "/learn/points/KP-01-001?courseId=course-1&stageId=STG-01-1&pathType=exam_408");
    await flushPromises();
    expect(wrapper.get("[data-action='retry-position']").text()).toBe("刷新课程内容");
    await wrapper.get("[data-action='retry-position']").trigger("click");
    await flushPromises();
    expect(writes.map(write => write.course_path_binding_id)).toEqual(["a1", "a2"]);
    expect(writes[1]?.client_event_id).not.toBe(writes[0]?.client_event_id);
    expect(wrapper.text()).toContain("学习位置已保存");
  });
  it("persists the exact 408 generation loaded with the point", async () => {
    const fetchMock = vi.fn<typeof fetch>().mockImplementation((_input, init) =>
      Promise.resolve(okJson(requestMethod(init) === "PUT" ? positionFixture : {
        ...knowledgePointFixture, course_path_binding_id: "exam-generation-a1"
      }))
    );
    vi.stubGlobal("fetch", fetchMock);
    await mountWithRouter(KnowledgePointView,
      "/learn/points/KP-01-001?courseId=course-1&stageId=STG-01-1&pathType=exam_408");
    await flushPromises();
    const put = fetchMock.mock.calls.find(([, init]) => requestMethod(init) === "PUT");
    expect(put).toBeDefined();
    expect(JSON.parse(String(put?.[1]?.body))).toMatchObject({
      path_type: "exam_408", course_path_binding_id: "exam-generation-a1"
    });
  });
  it("lets a read-only course reviewer expand formal exercise answers without writes", async () => {
    const fetchMock = vi.fn<typeof fetch>().mockImplementation(() => Promise.resolve(okJson({
      ...knowledgePointFixture,
      access_mode: "teacher_review_online",
      review_course_questions: [{
        source_id: "BEGIN-TEST-01", source_type: "原创初学者练习", question_type: "简答题",
        prompt: "为什么需要操作系统管理资源？", options: {},
        standard_answer: "协调多个程序使用有限资源。", explanation: "先说明资源有限，再说明统一协调的作用。"
      }]
    })));
    vi.stubGlobal("fetch", fetchMock);
    const wrapper = await mountWithRouter(KnowledgePointView, "/learn/points/KP-01-001?courseId=course-1&stageId=STG-01-1");
    await flushPromises();
    const section = wrapper.get("[data-course-question-review]");
    expect(section.text()).toContain("为什么需要操作系统管理资源");
    expect(section.get("details").attributes("open")).toBeUndefined();
    expect(section.text()).toContain("协调多个程序使用有限资源");
    expect(fetchMock.mock.calls.every(([, init]) => requestMethod(init) === "GET")).toBe(true);
  });

  it("keeps a pending knowledge point available without a review banner", async () => {
    const fetchMock = vi.fn<typeof fetch>().mockImplementation((_input, init) => {
      if (requestMethod(init) === "PUT") return Promise.resolve(okJson(positionFixture));
      return Promise.resolve(okJson({
        ...knowledgePointFixture,
        teacher_review_status: "pending",
        beginner_explanation: "操作系统像宿管，帮大家分配有限的房间和电量。"
      }));
    });
    vi.stubGlobal("fetch", fetchMock);

    const wrapper = await mountWithRouter(
      KnowledgePointView,
      "/learn/points/KP-01-001?courseId=course-1&stageId=STG-01-1"
    );
    await flushPromises();

    expect(wrapper.text()).not.toContain("教师待审");
    expect(wrapper.find("[data-action='back-to-roadmap']").exists()).toBe(true);
    expect(wrapper.find("[data-review-mode='review_qa']").exists()).toBe(false);
  });

  it.each([
    { access_mode: "public" as const, teacher_review_status: "approved" as const },
    { access_mode: "public" as const },
    { access_mode: "review_qa" as const, teacher_review_status: "pending" as const },
    { access_mode: "teacher_review_online" as const, teacher_review_status: "pending" as const }
  ])("does not duplicate a review notice for %o", async (statusFields) => {
    const fetchMock = vi.fn<typeof fetch>().mockImplementation(() =>
      Promise.resolve(okJson({ ...knowledgePointFixture, ...statusFields }))
    );
    vi.stubGlobal("fetch", fetchMock);

    const wrapper = await mountWithRouter(
      KnowledgePointView,
      "/learn/points/KP-01-001?courseId=course-1&stageId=STG-01-1&pathType=exam_408"
    );
    await flushPromises();

    expect(wrapper.find("[data-teacher-review-status]").exists()).toBe(false);
  });

  it("keeps a pending 408 knowledge point available without a review banner", async () => {
    const fetchMock = vi.fn<typeof fetch>().mockImplementation(() =>
      Promise.resolve(okJson({
        ...knowledgePointFixture,
        teacher_review_status: "pending",
        access_mode: "public"
      }))
    );
    vi.stubGlobal("fetch", fetchMock);

    const wrapper = await mountWithRouter(
      KnowledgePointView,
      "/learn/points/KP-01-001?courseId=course-1&stageId=STG-01-1&pathType=exam_408"
    );
    await flushPromises();

    expect(wrapper.text()).not.toContain("教师待审");
    expect(wrapper.find("[data-action='back-to-roadmap']").exists()).toBe(true);
  });
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("keeps final-review position and navigation separate from beginner", async () => {
    const finalPosition = {
      ...positionFixture,
      path_type: "final_review",
      target_url:
        "/learn/points/KP-01-001?courseId=course-1&stageId=STG-01-1&pathType=final_review"
    };
    const fetchMock = vi.fn<typeof fetch>((_input, init) => {
      if (requestMethod(init) === "PUT") {
        return Promise.resolve(okJson(finalPosition));
      }
      return Promise.resolve(okJson(knowledgePointFixture));
    });
    vi.stubGlobal("fetch", fetchMock);

    const wrapper = await mountWithRouter(
      KnowledgePointView,
      "/learn/points/KP-01-001?courseId=course-1&stageId=STG-01-1&pathType=final_review"
    );
    await flushPromises();

    const putCall = fetchMock.mock.calls.find(
      ([, init]) => requestMethod(init) === "PUT"
    );
    expect(JSON.parse(String(putCall?.[1]?.body))).toMatchObject({
      path_type: "final_review",
      stage_source_id: "STG-01-1",
      knowledge_point_source_id: "KP-01-001"
    });
    expect(wrapper.get("[data-action='back-to-path']").attributes("href"))
      .toBe("/learn/final?courseId=course-1");
    expect(wrapper.get("[data-action='back-to-path']").text()).toContain(
      "期末复习"
    );
    expect(wrapper.get("[data-action='next-point']").attributes("href"))
      .toContain("pathType=final_review");
  });

  it("renders only original teaching blocks on the 408 path", async () => {
    const examPoint = {
      ...knowledgePointFixture,
      beginner_explanation: "不应出现的旧基础解释",
      reinforcement_explanation: "不应出现的旧巩固解释",
      exam_extension: "不应出现的旧考研拓展",
      teaching_blocks: [
        {
          source_id: "OS408-PT-BLK-01-001",
          block_order: 1,
          block_type: "paragraph" as const,
          title: null,
          text: "进程像一家营业中的小店：招牌是程序，真正忙活的是进程。",
          payload: null,
          asset_source_id: null,
          asset_url: null,
          source_reference: "OS408-PT-L01"
        }
      ],
      past_exam_questions: [
        {
          source_id: "OS408-PT-Q-TRUE-2024-28",
          year: 2024,
          exam_question_number: 28,
          prompt: "同一进程中的两个线程可以共享的是（ ）。",
          options: {
            A: "地址空间",
            B: "各自的栈指针",
            C: "各自的程序计数器",
            D: "各自的寄存器现场"
          },
          standard_answer: "A" as const,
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
            answer_logic: "地址空间属于进程。",
            decision_rule: "进程级资源共享，线程现场私有。",
            option_analysis: {
              A: "正确。",
              B: "错误。",
              C: "错误。",
              D: "错误。"
            }
          },
          original_transfer_question: {
            prompt: "线程通常共享什么？",
            options: {
              A: "全局变量",
              B: "栈指针",
              C: "程序计数器",
              D: "寄存器现场"
            },
            standard_answer: "A" as const,
            explanation: "全局变量属于进程地址空间。"
          }
        }
      ]
    };
    const fetchMock = vi.fn<typeof fetch>((_input, init) => {
      if (requestMethod(init) === "PUT") {
        return Promise.resolve(okJson({
          ...positionFixture,
          path_type: "exam_408",
          target_url:
            "/learn/points/KP-01-001?courseId=course-1&stageId=STG-01-1&pathType=exam_408"
        }));
      }
      return Promise.resolve(okJson(examPoint));
    });
    vi.stubGlobal("fetch", fetchMock);

    const wrapper = await mountWithRouter(
      KnowledgePointView,
      "/learn/points/KP-01-001?courseId=course-1&stageId=STG-01-1&pathType=exam_408"
    );
    await flushPromises();

    expect(wrapper.get("[data-original-teaching-content]").text()).toContain(
      "招牌是程序"
    );
    expect(wrapper.text()).not.toContain("旧基础解释");
    expect(wrapper.text()).not.toContain("旧巩固解释");
    expect(wrapper.text()).not.toContain("旧考研拓展");
    expect(wrapper.text()).not.toContain("先用大白话理解");
    expect(wrapper.text()).not.toContain("再用课程语言巩固");
    expect(wrapper.text()).not.toContain("408 进阶提示");
    expect(wrapper.get(".past-exam-section").text()).toContain(
      "题设据标注资料整理，解析为本站原创"
    );
    expect(wrapper.get(".past-exam-card").text()).toContain(
      "同一进程中的两个线程"
    );
    expect(wrapper.get("[data-action='reveal-past-exam-answer']").text())
      .toContain("查看答案与原创解析");
    expect((wrapper.get(".past-exam-section").element as HTMLDetailsElement).open).toBe(false);
    const questionAnchor = wrapper.get(".past-exam-card").attributes("id");
    await wrapper.vm.$router.push(`${wrapper.vm.$route.fullPath}#${questionAnchor}`);
    await flushPromises();
    expect((wrapper.get(".past-exam-section").element as HTMLDetailsElement).open).toBe(true);
    const getUrl = String(
      fetchMock.mock.calls.find(([, init]) => requestMethod(init) !== "PUT")?.[0]
    );
    expect(getUrl).toContain("path_type=exam_408");
  });

  it("prefers structured beginner teaching over legacy explanation cards", async () => {
    const beginnerPoint: KnowledgePointNavigation = {
      ...knowledgePointFixture,
      beginner_explanation: "不应重复出现的旧通俗讲解",
      reinforcement_explanation: "不应重复出现的旧课程巩固讲解",
      teaching_blocks: [
        {
          source_id: "BEGIN-PT-BLK-L01-001",
          block_order: 1,
          block_type: "paragraph",
          title: null,
          text: "程序像菜谱，进程则是厨房真正开火做菜。",
          payload: null,
          asset_source_id: null,
          asset_url: null,
          source_reference: "原创初学者试点 · 第1课"
        }
      ]
    };
    const fetchMock = vi.fn<typeof fetch>((input, init) => {
      if (requestMethod(init) === "PUT") {
        return Promise.resolve(okJson(positionFixture));
      }
      if (String(input).includes("/qa/memory")) {
        return Promise.resolve(
          okJson({ content_version_id: beginnerPoint.content_version_id, items: [] })
        );
      }
      return Promise.resolve(okJson(beginnerPoint));
    });
    vi.stubGlobal("fetch", fetchMock);

    const wrapper = await mountWithRouter(
      KnowledgePointView,
      "/learn/points/KP-01-001?courseId=course-1&stageId=STG-01-1"
    );
    await flushPromises();

    expect(
      wrapper.get("[data-original-teaching-content]").attributes("aria-label")
    ).toBe("初学者教学内容");
    expect(wrapper.text()).toContain("厨房真正开火做菜");
    expect(wrapper.find(".beginner-explanation-card").exists()).toBe(false);
    expect(wrapper.find(".reinforcement-explanation-card").exists()).toBe(false);
    expect(wrapper.text()).not.toContain("不应重复出现的旧通俗讲解");
    expect(wrapper.text()).not.toContain("不应重复出现的旧课程巩固讲解");
  });

  it("renders the largest valid beginner lesson without legacy fallback", async () => {
    const lessonBlock = (
      order: number,
      blockType: TeachingContentBlock["block_type"],
      overrides: Partial<TeachingContentBlock> = {}
    ): TeachingContentBlock => ({
      source_id: `BEGIN-FULL-MAX-${String(order).padStart(2, "0")}`,
      block_order: order,
      block_type: blockType,
      title: null,
      text: null,
      payload: null,
      asset_source_id: null,
      asset_url: null,
      source_reference: "原创初学者全路径 · 最大合法课",
      ...overrides
    });
    const blocks: TeachingContentBlock[] = [
      lessonBlock(1, "paragraph", { text: "先把新概念请进生活场景。" }),
      lessonBlock(2, "definition", {
        title: "一句话定义",
        text: "定义必须准确，也得让第一次见它的人读懂。"
      }),
      lessonBlock(3, "bullet_list", {
        payload: { items: ["先认对象", "再看状态", "最后做判断"] }
      }),
      lessonBlock(4, "formula", { text: "周转时间 = 完成时间 - 到达时间" }),
      lessonBlock(5, "table", {
        title: "五列对照表",
        payload: {
          headers: ["对象", "输入", "状态", "输出", "题眼"],
          rows: [["作业", "到达", "等待", "完成", "周转时间"]]
        }
      }),
      lessonBlock(6, "image", {
        payload: {
          alt_text: "从输入到输出的纵向流程图",
          caption: "纵向流程适合窄屏阅读"
        },
        asset_source_id: "BEGIN-FULL-ASSET-MAX",
        asset_url:
          "/api/v1/learning/knowledge-points/KP-08-020/assets/" +
          "BEGIN-FULL-ASSET-MAX?course_id=course-1&" +
          "stage_source_id=STG-08-3&path_type=beginner"
      }),
      lessonBlock(7, "example", {
        title: "算一遍就不虚",
        text: "到达时刻 2，完成时刻 9，所以周转时间为 7。",
        payload: {
          kind: "worked_example",
          clue: "先找两个时刻",
          steps: ["写公式", "代数值"],
          conclusion: "答案是 7"
        }
      }),
      lessonBlock(8, "warning", { text: "别把完成时刻直接当周转时间。" }),
      lessonBlock(9, "exam_tip", { text: "题干给时刻，就先画时间线。" }),
      lessonBlock(10, "example", {
        title: "随手检查一",
        payload: {
          kind: "checkpoint",
          prompt: "完成时刻 8、到达时刻 3，周转时间是多少？",
          answer: "5",
          explanation: "8 - 3 = 5。"
        }
      }),
      lessonBlock(11, "example", {
        title: "随手检查二",
        payload: {
          kind: "checkpoint",
          prompt: "等待越久，周转时间通常会怎样？",
          answer: "变长",
          explanation: "完成被推迟，周转时间通常随之变长。"
        }
      }),
      lessonBlock(12, "summary", {
        text: "认准到达与完成两个时刻。",
        payload: { items: ["写公式", "看单位", "验结果"] }
      }),
      lessonBlock(13, "paragraph", { text: "下一课继续，不把术语堆成墙。" })
    ];
    const beginnerPoint: KnowledgePointNavigation = {
      ...knowledgePointFixture,
      source_id: "KP-08-020",
      name: "事务、日志、随影与文件系统一致性",
      stage_source_id: "STG-08-3",
      beginner_explanation: "不应出现的旧通俗卡片",
      reinforcement_explanation: "不应出现的旧巩固卡片",
      teaching_blocks: blocks,
      next_point: null,
      next_lesson: {
        stage_source_id: "STG-08-4",
        point_source_id: "KP-08-021",
        name: "下一课"
      }
    };
    const fetchMock = vi.fn<typeof fetch>((input, init) => {
      const url = String(input);
      if (requestMethod(init) === "PUT") {
        return Promise.resolve(okJson(positionFixture));
      }
      if (url.includes("/assets/")) {
        return Promise.resolve(
          new Response(new Blob(["png"], { type: "image/png" }), {
            status: 200,
            headers: { "Content-Type": "image/png" }
          })
        );
      }
      if (url.includes("/qa/memory")) {
        return Promise.resolve(
          okJson({ content_version_id: beginnerPoint.content_version_id, items: [] })
        );
      }
      return Promise.resolve(okJson(beginnerPoint));
    });
    vi.stubGlobal("fetch", fetchMock);

    const wrapper = await mountWithRouter(
      KnowledgePointView,
      "/learn/points/KP-08-020?courseId=course-1&stageId=STG-08-3&" +
        "pathType=beginner"
    );
    await flushPromises();

    expect(wrapper.findAll("[data-teaching-block]")).toHaveLength(13);
    expect(wrapper.get(".fusion-hero-object").text()).toContain("例题推演");
    expect(wrapper.get("[data-block-type='example']").text()).toContain("到达时刻 2");
    expect(wrapper.get(".fusion-explore-link").attributes("href"))
      .toBe(`#teaching-block-${blocks[6]!.source_id}`);
    expect(wrapper.get("[data-block-type='formula']").text()).toContain("周转时间");
    expect(wrapper.get("[data-block-type='table']").findAll("th")).toHaveLength(5);
    expect(wrapper.get("[data-block-type='image'] img").attributes("alt"))
      .toBe("从输入到输出的纵向流程图");
    expect(wrapper.get("[data-block-type='example']").text()).toContain(
      "到达时刻 2"
    );
    expect(wrapper.get("[data-block-type='example']").text()).toContain(
      "先找两个时刻"
    );
    expect(wrapper.get("[data-block-type='example']").text()).not.toContain("写公式");
    await wrapper.get("[data-block-type='example'] .example-step-controls button:nth-child(2)").trigger("click");
    expect(wrapper.get("[data-block-type='example']").text()).toContain("写公式");
    expect(wrapper.get("[data-block-type='example']").text()).toContain(
      "答案是 7"
    );
    expect(wrapper.get("[data-block-type='warning']").text()).toContain(
      "完成时刻"
    );
    const checkpoints = wrapper.findAll(
      "details[data-testid='teaching-checkpoint']"
    );
    expect(checkpoints).toHaveLength(2);
    expect(
      checkpoints.every(
        (details) => !(details.element as HTMLDetailsElement).open
      )
    ).toBe(true);
    expect(wrapper.get("[data-block-type='summary']").text()).toContain("验结果");
    expect(wrapper.find(".beginner-explanation-card").exists()).toBe(false);
    expect(wrapper.find(".reinforcement-explanation-card").exists()).toBe(false);
    const next = wrapper.get("[data-action='next-lesson']").attributes("href");
    expect(next).toContain("/learn/points/KP-08-021");
    expect(next).toContain("stageId=STG-08-4");
    expect(next).not.toContain("pathType=exam_408");
    expect(next).not.toContain("pathType=final_review");
  });

  it("does not show old knowledge content when the original binding is unavailable", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn<typeof fetch>(async () =>
        errorJson(409, "exam_408_content_binding_unavailable")
      )
    );

    const wrapper = await mountWithRouter(
      KnowledgePointView,
      "/learn/points/WD408-KP-01-001?courseId=course-1&stageId=" +
        "WD408-STG-01-01&pathType=exam_408"
    );
    await flushPromises();

    expect(wrapper.get("[role='alert']").text()).toContain(
      "不会回退到旧版本"
    );
    expect(wrapper.find(".beginner-explanation-card").exists()).toBe(false);
    expect(wrapper.find("[data-original-teaching-content]").exists()).toBe(false);
  });

  it("keeps online teacher review read-only while preserving page navigation", async () => {
    const reviewPoint: KnowledgePointNavigation = {
      ...knowledgePointFixture,
      access_mode: "teacher_review_online",
      content_version_id: "original-process-thread-review",
      content_version_label: "原创进程与线程 · 老师审核稿",
      teaching_blocks: [
        {
          source_id: "OS408-PT-BLK-01-001",
          block_order: 1,
          block_type: "paragraph",
          title: null,
          text: "程序躺在磁盘里像菜谱，进程则是厨房真的开火做菜。",
          payload: null,
          asset_source_id: null,
          asset_url: null,
          source_reference: "OS408-PT-L01"
        }
      ],
      review_practice_questions: [
        {
          source_id: "OS408-PT-Q-ORIG-L01-01",
          difficulty: "基础",
          prompt: "下列对象中，最符合进程含义的是（ ）。",
          options: {
            A: "静态文件",
            B: "一次执行活动",
            C: "安装说明",
            D: "源代码压缩包"
          },
          standard_answer: "B",
          misconception_tags: ["程序进程混淆"],
          original_explanation: {
            answer_logic: "进程强调动态执行。",
            option_analysis: {
              A: "这是程序。",
              B: "正确。",
              C: "不是执行主体。",
              D: "仍是静态材料。"
            }
          }
        }
      ]
    };
    const fetchMock = vi.fn<typeof fetch>((_input, init) => {
      if (["PUT", "POST", "DELETE"].includes(requestMethod(init))) {
        return Promise.reject(new Error("review mode must not issue writes"));
      }
      return Promise.resolve(okJson(reviewPoint));
    });
    vi.stubGlobal("fetch", fetchMock);

    const wrapper = await mountWithRouter(
      KnowledgePointView,
      "/learn/points/KP-01-001?courseId=course-1&stageId=" +
        "STG-01-1&pathType=exam_408"
    );
    await flushPromises();

    expect(wrapper.get("[data-review-mode='teacher_review_online']").text())
      .toContain("线上审核版");
    expect(wrapper.text()).toContain("不记录进度");
    expect(wrapper.find("[data-action='submit-qa']").exists()).toBe(false);
    expect(wrapper.find("[data-action='retry-position']").exists()).toBe(false);
    expect(wrapper.get(".practice-review-section").text()).toContain(
      "本课 1 道原创题"
    );
    expect(wrapper.get(".practice-review-card").text()).toContain(
      "最符合进程含义"
    );
    expect(wrapper.text()).not.toContain("标准答案：B");
    expect(wrapper.get("[data-action='next-point']").attributes("href"))
      .toContain("pathType=exam_408");
    expect(
      fetchMock.mock.calls.some(([, init]) =>
        ["PUT", "POST", "DELETE"].includes(requestMethod(init))
      )
    ).toBe(false);
  });

  it("links one-point lessons across stage boundaries", async () => {
    const finalPoint: KnowledgePointNavigation = {
      ...knowledgePointFixture,
      previous_point: null,
      next_point: null,
      previous_lesson: {
        stage_source_id: "OS408-PT-STG-02",
        point_source_id: "OS408-PT-KP-02",
        name: "PCB与进程组织"
      },
      next_lesson: {
        stage_source_id: "OS408-PT-STG-04",
        point_source_id: "OS408-PT-KP-04",
        name: "进程控制原语"
      }
    };
    const fetchMock = vi.fn<typeof fetch>((_input, init) => {
      if (requestMethod(init) === "PUT") {
        return Promise.resolve(okJson(positionFixture));
      }
      return Promise.resolve(okJson(finalPoint));
    });
    vi.stubGlobal("fetch", fetchMock);

    const wrapper = await mountWithRouter(
      KnowledgePointView,
      "/learn/points/OS408-PT-KP-03?courseId=course-1&stageId=" +
        "OS408-PT-STG-03&pathType=exam_408"
    );
    await flushPromises();

    expect(wrapper.get("[data-action='previous-lesson']").attributes("href"))
      .toContain("stageId=OS408-PT-STG-02");
    expect(wrapper.get("[data-action='previous-lesson']").attributes("href"))
      .toContain("/learn/points/OS408-PT-KP-02");
    expect(wrapper.get("[data-action='next-lesson']").attributes("href"))
      .toContain("stageId=OS408-PT-STG-04");
    expect(wrapper.get("[data-action='next-lesson']").attributes("href"))
      .toContain("/learn/points/OS408-PT-KP-04");
  });

  it("clears a previously loaded point when the next route fails", async () => {
    const fetchMock = vi.fn<typeof fetch>((input, init) => {
      if (requestMethod(init) === "PUT") {
        return Promise.resolve(okJson(positionFixture));
      }
      if (String(input).includes("path_type=exam_408")) {
        return Promise.resolve(
          errorJson(409, "exam_408_content_binding_unavailable")
        );
      }
      return Promise.resolve(okJson(knowledgePointFixture));
    });
    vi.stubGlobal("fetch", fetchMock);
    const wrapper = await mountWithRouter(
      KnowledgePointView,
      "/learn/points/KP-01-001?courseId=course-1&stageId=STG-01-1"
    );
    await flushPromises();
    expect(wrapper.get("#knowledge-point-title").text()).toContain("进程的定义");

    await wrapper.vm.$router.push(
      "/learn/points/WD408-KP-01-001?courseId=course-1&stageId=" +
        "WD408-STG-01-01&pathType=exam_408"
    );
    await flushPromises();

    expect(wrapper.find("#knowledge-point-title").exists()).toBe(false);
    expect(wrapper.get("[role='alert']").text()).toContain("不会回退到旧版本");
  });

  it("preserves a QA question across a same-point version refresh", async () => {
    let pointLoads = 0;
    const refreshedPoint = {
      ...knowledgePointFixture,
      content_version_id: "content-version-2",
      content_version_label: "v2"
    };
    const fetchMock = vi.fn<typeof fetch>((input, init) => {
      const url = String(input);
      if (requestMethod(init) === "PUT") {
        return Promise.resolve(okJson(positionFixture));
      }
      if (url.includes("/qa/memory")) {
        return Promise.resolve(
          okJson({ content_version_id: "content-version-2", items: [] })
        );
      }
      if (requestMethod(init) === "POST" && url.endsWith("/qa")) {
        return Promise.resolve(errorJson(409, "content_version_changed"));
      }
      if (url.includes("/learning/knowledge-points/")) {
        pointLoads += 1;
        return Promise.resolve(
          okJson(pointLoads === 1 ? knowledgePointFixture : refreshedPoint)
        );
      }
      return Promise.reject(new Error(`unexpected request: ${url}`));
    });
    vi.stubGlobal("fetch", fetchMock);
    const wrapper = await mountWithRouter(
      KnowledgePointView,
      "/learn/points/KP-01-001?courseId=course-1&stageId=STG-01-1"
    );
    await flushPromises();
    await wrapper.get("#knowledge-point-question").setValue("为什么要有进程？");
    await wrapper.get("[data-action='submit-qa']").trigger("submit");
    await flushPromises();

    expect(pointLoads).toBe(2);
    expect(
      (wrapper.get("#knowledge-point-question").element as HTMLTextAreaElement)
        .value
    ).toBe("为什么要有进程？");
    expect(wrapper.text()).toContain("请确认后使用新版本重新提交保留的问题");
    expect(wrapper.find("[data-action='confirm-version-retry']").exists()).toBe(true);
  });

  it("loads one point, saves its position, and navigates to the next point", async () => {
    const beginnerPoint = {
      ...knowledgePointFixture,
      learning_objective:
        "能解释进程的核心含义，并判断一个典型场景。",
      mastery_requirement: "掌握",
      teaching_scope: "本校课程核心",
      beginner_explanation: "进程可以先理解为正在运行中的程序。",
      reinforcement_explanation:
        "课程中还要比较顺序执行与并发执行的差异。",
      confusable_points: [
        {
          name: "程序",
          core_difference:
            "程序是静态的指令集合；进程是程序的一次动态执行。",
          current_point_explanation:
            "进程有运行状态、生命周期和用于管理它的 PCB。",
          counterpart_explanation:
            "程序存放在介质上，本身没有运行状态和生命周期。",
          judgment_tip:
            "看到创建、调度、阻塞或 PCB 时判断为进程；看到静态指令集合时判断为程序。",
          source_reference: "课程资料：OS2 第二章第 60—79 行",
          comparison_version: "2026-08-03-confusable-v1"
        }
      ],
      content_version_label: "v1.9",
      source_reference: "OS2第二章 进程的描述与控制 · 2.1，文本第4行"
    };
    const nextPoint: KnowledgePointNavigation = {
      ...knowledgePointFixture,
      source_id: "KP-01-002",
      name: "进程的特征",
      position: 2,
      previous_point: {
        source_id: "KP-01-001",
        name: "进程的定义"
      },
      next_point: null
    };
    const fetchMock = vi.fn<typeof fetch>((input, init) => {
      const url = String(input);
      if (requestMethod(init) === "PUT") {
        return Promise.resolve(okJson(positionFixture));
      }
      if (url.includes("KP-01-002")) {
        return Promise.resolve(okJson(nextPoint));
      }
      return Promise.resolve(okJson(beginnerPoint));
    });
    vi.stubGlobal("fetch", fetchMock);

    const wrapper = await mountWithRouter(
      KnowledgePointView,
      "/learn/points/KP-01-001?courseId=course-1&stageId=STG-01-1"
    );
    await flushPromises();

    expect(fetchMock.mock.calls.slice(0, 2).map(([, init]) => requestMethod(init)))
      .toEqual(["GET", "PUT"]);
    expect(wrapper.text()).toContain("进程的定义");
    expect(wrapper.text()).toContain("本课目标");
    expect(wrapper.text()).toContain("能解释进程的核心含义");
    expect(wrapper.text()).toContain("掌握要求");
    expect(wrapper.text()).toContain("掌握");
    expect(wrapper.text()).toContain("课程范围");
    expect(wrapper.text()).toContain("本校课程核心");
    expect(
      wrapper.get(".learning-objective-card").element.compareDocumentPosition(
        wrapper.get(".beginner-explanation-card").element
      ) & Node.DOCUMENT_POSITION_FOLLOWING
    ).toBeTruthy();
    expect(wrapper.get("#beginner-explanation-title").text()).toContain("是什么？");
    expect(wrapper.text()).toContain("进程可以先理解为正在运行中的程序");
    expect(wrapper.get("#reinforcement-explanation-title").text()).toBe("课程讲解");
    expect(wrapper.text()).toContain("课程中还要比较顺序执行与并发执行的差异");
    expect(wrapper.text()).toContain("易混概念");
    expect(wrapper.text()).toContain("程序");
    expect(wrapper.text()).toContain("核心区别");
    expect(wrapper.text()).toContain("程序是静态的指令集合");
    expect(wrapper.text()).toContain("当前概念 · 进程的定义");
    expect(wrapper.text()).toContain("进程有运行状态、生命周期");
    expect(wrapper.text()).toContain("对照概念 · 程序");
    expect(wrapper.text()).toContain("程序存放在介质上");
    expect(wrapper.text()).toContain("做题时这样判断");
    expect(wrapper.text()).toContain("创建、调度、阻塞或 PCB");
    expect(wrapper.text()).toContain("OS2 第二章第 60—79 行");
    expect(wrapper.text()).toContain("提醒比较，不代表学习先后");
    expect(wrapper.text()).toContain("内容版本 v1.9");
    expect(wrapper.text()).toContain("OS2第二章 进程的描述与控制");
    const qaCard = wrapper.get(".knowledge-point-qa-card");
    expect(
      wrapper.get(".confusable-points-card").element.compareDocumentPosition(
        qaCard.element
      ) & Node.DOCUMENT_POSITION_FOLLOWING
    ).toBeTruthy();
    expect(
      qaCard.element.compareDocumentPosition(
        wrapper.get(".point-neighbors").element
      ) & Node.DOCUMENT_POSITION_FOLLOWING
    ).toBeTruthy();
    expect(wrapper.text()).not.toContain("详细讲解将在下一开发单元接入");
    expect(wrapper.text()).not.toContain("KP-01-001");
    expect(wrapper.get(".learning-breadcrumb").text()).toContain("进程的定义");
    expect(wrapper.get("[data-action='next-point']").attributes("href"))
      .toContain("/learn/points/KP-01-002");
    expect(
      fetchMock.mock.calls.every(([input]) => {
        const url = String(input);
        return !url.includes("/learning/sessions") && !url.includes("/stages/assemble");
      })
    ).toBe(true);

    await wrapper.get("[data-action='next-point']").trigger("click");
    await flushPromises();

    expect(wrapper.text()).toContain("进程的特征");
  });

  it("explains the recommended predecessor without showing its internal id", async () => {
    const pointWithLearningOrder = {
      ...knowledgePointFixture,
      source_id: "KP-01-002",
      name: "进程的特征",
      position: 2,
      learning_order: {
        required_predecessors: [],
        recommended_predecessor: {
          source_id: "KP-01-001",
          name: "进程的定义"
        }
      },
      previous_point: {
        source_id: "KP-01-001",
        name: "进程的定义"
      },
      next_point: null
    };
    const fetchMock = vi.fn<typeof fetch>((_input, init) => {
      if (requestMethod(init) === "PUT") {
        return Promise.resolve(okJson(positionFixture));
      }
      return Promise.resolve(okJson(pointWithLearningOrder));
    });
    vi.stubGlobal("fetch", fetchMock);

    const wrapper = await mountWithRouter(
      KnowledgePointView,
      "/learn/points/KP-01-002?courseId=course-1&stageId=STG-01-1"
    );
    await flushPromises();

    const card = wrapper.get(".learning-order-card");
    expect(card.text()).toContain("前置知识");
    expect(card.text()).toContain("建议从这里接着学");
    expect(card.text()).toContain("进程的定义");
    expect(card.text()).not.toContain("不代表已经掌握");
    expect(card.text()).not.toContain("KP-01-001");
    expect(card.get("a").attributes("href")).toContain(
      "/learn/points/KP-01-001"
    );
  });

  it("shows normative aliases beside the title only when they exist", async () => {
    const pointWithAliases = {
      ...knowledgePointFixture,
      name: "进程控制块",
      aliases: ["PCB", "Process Control Block"]
    };
    const pointWithoutAliases = {
      ...knowledgePointFixture,
      source_id: "KP-01-002",
      name: "进程的特征",
      position: 2,
      aliases: [],
      previous_point: {
        source_id: "KP-01-001",
        name: "进程控制块"
      },
      next_point: null
    };
    const fetchMock = vi.fn<typeof fetch>((input, init) => {
      if (requestMethod(init) === "PUT") {
        return Promise.resolve(okJson(positionFixture));
      }
      if (String(input).includes("KP-01-002")) {
        return Promise.resolve(okJson(pointWithoutAliases));
      }
      return Promise.resolve(okJson(pointWithAliases));
    });
    vi.stubGlobal("fetch", fetchMock);

    const wrapper = await mountWithRouter(
      KnowledgePointView,
      "/learn/points/KP-01-001?courseId=course-1&stageId=STG-01-1"
    );
    await flushPromises();

    const aliases = wrapper.get(".knowledge-point-aliases");
    expect(aliases.text()).toContain("完整名称与别名");
    expect(aliases.text()).toContain("PCB");
    expect(aliases.text()).toContain("Process Control Block");
    expect(aliases.text()).not.toContain("KP-01-001");

    await wrapper.get("[data-action='next-point']").trigger("click");
    await flushPromises();

    expect(wrapper.find(".knowledge-point-aliases").exists()).toBe(false);
  });

  it("distinguishes required predecessors from route recommendations", async () => {
    const pointWithRequiredPredecessor = {
      ...knowledgePointFixture,
      source_id: "KP-01-002",
      name: "进程的特征",
      position: 2,
      learning_order: {
        required_predecessors: [
          {
            source_id: "KP-01-001",
            name: "进程的定义"
          }
        ],
        recommended_predecessor: null
      },
      previous_point: {
        source_id: "KP-01-001",
        name: "进程的定义"
      },
      next_point: null
    };
    const fetchMock = vi.fn<typeof fetch>((_input, init) => {
      if (requestMethod(init) === "PUT") {
        return Promise.resolve(okJson(positionFixture));
      }
      return Promise.resolve(okJson(pointWithRequiredPredecessor));
    });
    vi.stubGlobal("fetch", fetchMock);

    const wrapper = await mountWithRouter(
      KnowledgePointView,
      "/learn/points/KP-01-002?courseId=course-1&stageId=STG-01-1"
    );
    await flushPromises();

    const card = wrapper.get(".learning-order-card");
    expect(card.text()).toContain("需要先掌握");
    expect(card.text()).toContain("进程的定义");
    expect(card.text()).not.toContain("建议从这里接着学");
  });

  it("keeps the point visible and retries position with the same event id", async () => {
    const fetchMock = vi.fn<typeof fetch>((input, init) => {
      if (requestMethod(init) === "PUT") {
        const putCount = fetchMock.mock.calls.filter(
          ([, callInit]) => requestMethod(callInit) === "PUT"
        ).length;
        if (putCount === 1) {
          return Promise.resolve(errorJson(503, "service_unavailable"));
        }
        return Promise.resolve(okJson(positionFixture));
      }
      const url = String(input);
      if (url.includes("/qa/memory")) {
        return Promise.resolve(
          okJson({ content_version_id: "content-version-1", items: [] })
        );
      }
      return Promise.resolve(okJson(knowledgePointFixture));
    });
    vi.stubGlobal("fetch", fetchMock);

    const wrapper = await mountWithRouter(
      KnowledgePointView,
      "/learn/points/KP-01-001?courseId=course-1&stageId=STG-01-1"
    );
    await flushPromises();

    expect(wrapper.text()).toContain("进程的定义");
    expect(wrapper.text()).toContain("最近位置暂未保存");
    await wrapper.get("[data-action='retry-position']").trigger("click");
    await flushPromises();

    const putBodies = fetchMock.mock.calls
      .filter(([, init]) => requestMethod(init) === "PUT")
      .map(([, init]) => JSON.parse(String(init?.body)) as { client_event_id: string });
    expect(putBodies).toHaveLength(2);
    expect(putBodies[1]?.client_event_id).toBe(putBodies[0]?.client_event_id);
    expect(wrapper.text()).toContain("学习位置已保存");
  });

  it("explains when course reinforcement is not available", async () => {
    const fetchMock = vi.fn<typeof fetch>((_input, init) => {
      if (requestMethod(init) === "PUT") {
        return Promise.resolve(okJson(positionFixture));
      }
      return Promise.resolve(okJson(knowledgePointFixture));
    });
    vi.stubGlobal("fetch", fetchMock);

    const wrapper = await mountWithRouter(
      KnowledgePointView,
      "/learn/points/KP-01-001?courseId=course-1&stageId=STG-01-1"
    );
    await flushPromises();

    expect(wrapper.text()).toContain("课程巩固内容暂未开放");
    expect(wrapper.text()).not.toContain("再用课程语言巩固");
    expect(wrapper.text()).not.toContain("容易混淆");
  });

  it.each(["beginner", "final_review", "exam_408"])("returns to the correct %s stage only when entered from remediation", async (pathType) => {
    const fetchMock = vi.fn<typeof fetch>((_input, init) => {
      if (requestMethod(init) === "PUT") {
        return Promise.resolve(okJson(positionFixture));
      }
      return Promise.resolve(okJson(knowledgePointFixture));
    });
    vi.stubGlobal("fetch", fetchMock);

    const ordinaryWrapper = await mountWithRouter(
      KnowledgePointView,
      "/learn/points/KP-01-001?courseId=course-1&stageId=STG-01-1"
    );
    await flushPromises();
    expect(
      ordinaryWrapper.find("[data-action='back-to-remediation']").exists()
    ).toBe(false);

    const remediationWrapper = await mountWithRouter(
      KnowledgePointView,
      `/learn/points/KP-01-001?courseId=course-1&stageId=STG-01-1&from=remediation&pathType=${pathType}`
    );
    await flushPromises();

    expect(remediationWrapper.text()).toContain("返回阶段继续补弱");
    expect(
      remediationWrapper
        .get("[data-action='back-to-remediation']")
        .attributes("href")
    ).toBe(`/learn/stages/STG-01-1?courseId=course-1${pathType === "beginner" ? "" : `&pathType=${pathType}`}`);
    expect(
      remediationWrapper.get("[data-action='next-point']").attributes("href")
    ).toContain("from=remediation");
  });

  it("does not request data when course or stage context is missing", async () => {
    const fetchMock = vi.fn<typeof fetch>();
    vi.stubGlobal("fetch", fetchMock);

    const wrapper = await mountWithRouter(
      KnowledgePointView,
      "/learn/points/KP-01-001"
    );
    await flushPromises();

    expect(fetchMock).not.toHaveBeenCalled();
    expect(wrapper.text()).toContain("这个知识点地址缺少课程或阶段信息");
    expect(wrapper.get("[data-action='back-to-roadmap']").attributes("href"))
      .toBe("/learn/beginner");
  });

  it("abandons a stale response that resolves after a newer navigation", async () => {
    const stalePoint: KnowledgePointNavigation = {
      ...knowledgePointFixture,
      source_id: "KP-01-001",
      name: "进程的定义"
    };
    const newerPoint: KnowledgePointNavigation = {
      ...knowledgePointFixture,
      source_id: "KP-01-002",
      name: "进程的特征",
      position: 2,
      previous_point: { source_id: "KP-01-001", name: "进程的定义" },
      next_point: null
    };
    let resolveStale: ((r: Response) => void) | undefined;
    const staleResponse = new Promise<Response>((resolve) => {
      resolveStale = resolve;
    });
    const fetchMock = vi.fn<typeof fetch>((input, init) => {
      const url = String(input);
      if (requestMethod(init) === "PUT") {
        return Promise.resolve(okJson(positionFixture));
      }
      if (url.includes("KP-01-002")) {
        return Promise.resolve(okJson(newerPoint));
      }
      if (url.includes("KP-01-001")) {
        return staleResponse;
      }
      return Promise.resolve(okJson(knowledgePointFixture));
    });
    vi.stubGlobal("fetch", fetchMock);

    const wrapper = await mountWithRouter(
      KnowledgePointView,
      "/learn/points/KP-01-001?courseId=course-1&stageId=STG-01-1"
    );
    await flushPromises();

    await wrapper.vm.$router.push(
      "/learn/points/KP-01-002?courseId=course-1&stageId=STG-01-1"
    );
    await flushPromises();
    expect(wrapper.get("#knowledge-point-title").text()).toBe("进程的特征");

    resolveStale?.(okJson(stalePoint));
    await flushPromises();

    // 旧响应晚到，页面必须仍显示第二次加载的知识点，而不是被覆盖
    expect(wrapper.get("#knowledge-point-title").text()).toBe("进程的特征");

    // 位置保存只对第二次加载的知识点落账一次，旧知识点不得再落账
    const putBodies = fetchMock.mock.calls
      .filter(([, init]) => requestMethod(init) === "PUT")
      .map(([, init]) =>
        JSON.parse(String(init?.body)) as { knowledge_point_source_id: string }
      );
    expect(putBodies).toHaveLength(1);
    expect(putBodies[0]?.knowledge_point_source_id).toBe("KP-01-002");
  });

  it("invalidates a pending load when navigation loses required context", async () => {
    const pending = deferred<Response>();
    const fetchMock = vi.fn<typeof fetch>((_input, init) =>
      requestMethod(init) === "PUT"
        ? Promise.resolve(okJson(positionFixture))
        : pending.promise
    );
    vi.stubGlobal("fetch", fetchMock);
    const wrapper = await mountWithRouter(
      KnowledgePointView,
      "/learn/points/KP-01-001?courseId=course-1&stageId=STG-01-1"
    );
    await flushPromises();

    await wrapper.vm.$router.push("/learn/points/KP-01-001");
    await flushPromises();
    pending.resolve(okJson(knowledgePointFixture));
    await flushPromises();

    expect(wrapper.find("#knowledge-point-title").exists()).toBe(false);
    expect(wrapper.text()).toContain("地址缺少课程或阶段信息");
    expect(
      fetchMock.mock.calls.filter(([, init]) => requestMethod(init) === "PUT")
    ).toHaveLength(0);
  });

  it("keeps one ordered position event stream across component remounts", async () => {
    const fetchMock = vi.fn<typeof fetch>((_input, init) =>
      requestMethod(init) === "PUT"
        ? Promise.resolve(okJson(positionFixture))
        : Promise.resolve(okJson(knowledgePointFixture))
    );
    vi.stubGlobal("fetch", fetchMock);

    const first = await mountWithRouter(
      KnowledgePointView,
      "/learn/points/KP-01-001?courseId=course-1&stageId=STG-01-1"
    );
    await flushPromises();
    first.unmount();
    const second = await mountWithRouter(
      KnowledgePointView,
      "/learn/points/KP-01-001?courseId=course-1&stageId=STG-01-1"
    );
    await flushPromises();
    second.unmount();

    const eventIds = fetchMock.mock.calls
      .filter(([, init]) => requestMethod(init) === "PUT")
      .map(([, init]) =>
        (JSON.parse(String(init?.body)) as { client_event_id: string })
          .client_event_id.split(":")
      );
    expect(eventIds).toHaveLength(2);
    expect(eventIds[0]?.[1]).toBe(eventIds[1]?.[1]);
    expect(Number(eventIds[0]?.[2])).toBeLessThan(Number(eventIds[1]?.[2]));
  });

  it("orders overlapping position writes so an older navigation cannot win", async () => {
    const firstPoint: KnowledgePointNavigation = {
      ...knowledgePointFixture,
      source_id: "KP-01-001",
      name: "进程的定义"
    };
    const secondPoint: KnowledgePointNavigation = {
      ...knowledgePointFixture,
      source_id: "KP-01-002",
      name: "进程的特征",
      position: 2
    };
    const firstPut = deferred<Response>();
    const fetchMock = vi.fn<typeof fetch>((input, init) => {
      const url = String(input);
      if (requestMethod(init) === "PUT") {
        const body = JSON.parse(String(init?.body)) as {
          knowledge_point_source_id: string;
        };
        return body.knowledge_point_source_id === "KP-01-001"
          ? firstPut.promise
          : Promise.resolve(okJson({
              ...positionFixture,
              knowledge_point_source_id: "KP-01-002"
            }));
      }
      return Promise.resolve(
        okJson(url.includes("KP-01-002") ? secondPoint : firstPoint)
      );
    });
    vi.stubGlobal("fetch", fetchMock);

    const wrapper = await mountWithRouter(
      KnowledgePointView,
      "/learn/points/KP-01-001?courseId=course-1&stageId=STG-01-1"
    );
    await flushPromises();
    await wrapper.vm.$router.push(
      "/learn/points/KP-01-002?courseId=course-1&stageId=STG-01-1"
    );
    await flushPromises();

    const eventIds = fetchMock.mock.calls
      .filter(([, init]) => requestMethod(init) === "PUT")
      .map(([, init]) =>
        (JSON.parse(String(init?.body)) as { client_event_id: string })
          .client_event_id.split(":")
      );
    expect(eventIds).toHaveLength(2);
    expect(eventIds[0]?.[1]).toBe(eventIds[1]?.[1]);
    expect(Number(eventIds[0]?.[2])).toBeLessThan(Number(eventIds[1]?.[2]));

    firstPut.resolve(okJson(positionFixture));
    await flushPromises();
    expect(wrapper.get("#knowledge-point-title").text()).toBe("进程的特征");
  });

  it("resets a same-component adjacent knowledge-point navigation from the page bottom", async () => {
    const firstPoint: KnowledgePointNavigation = {
      ...knowledgePointFixture,
      source_id: "KP-04-021",
      name: "目标知识点",
      position: 21
    };
    const previousPoint: KnowledgePointNavigation = {
      ...knowledgePointFixture,
      source_id: "KP-04-019",
      name: "上一项知识点",
      position: 19
    };
    const fetchMock = vi.fn<typeof fetch>((input, init) => {
      if (requestMethod(init) === "PUT") {
        return Promise.resolve(okJson(positionFixture));
      }
      return Promise.resolve(
        okJson(
          String(input).includes("KP-04-019") ? previousPoint : firstPoint
        )
      );
    });
    const scrollTo = vi.fn();
    const frames: FrameRequestCallback[] = [];
    const requestAnimationFrame = vi.fn((callback: FrameRequestCallback) => {
      frames.push(callback);
      return frames.length;
    });
    const drainFrames = (): void => {
      while (frames.length) frames.shift()?.(0);
    };
    vi.stubGlobal("fetch", fetchMock);
    vi.stubGlobal("scrollTo", scrollTo);
    vi.stubGlobal("requestAnimationFrame", requestAnimationFrame);

    const wrapper = await mountWithRouter(
      KnowledgePointView,
      "/learn/points/KP-04-021?courseId=course-1&stageId=STG-04-1"
    );
    await flushPromises();
    drainFrames();
    await flushPromises();
    scrollTo.mockClear();

    const navigation = wrapper.vm.$router.push(
      "/learn/points/KP-04-019?courseId=course-1&stageId=STG-04-1"
    );
    await flushPromises();
    drainFrames();
    await flushPromises();
    drainFrames();
    await navigation;
    await flushPromises();

    expect(wrapper.get("#knowledge-point-title").text()).toBe("上一项知识点");
    expect(scrollTo).toHaveBeenCalledWith({
      left: 0,
      top: 0,
      behavior: "auto"
    });
  });

});
