import { flushPromises } from "@vue/test-utils";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { LearningRecord as LearningRecordResponse, LearningReviewScheduleList } from "../api";
import { okJson } from "../test/fixtures";
import { mountWithRouter } from "../test/mountWithRouter";
import LearningRecord from "./LearningRecord.vue";
import { studioEnabled } from "../motionStudio";

const recordFixture: LearningRecordResponse = {
  course_id: "course-1",
  course_title: "操作系统",
  content_version_id: "content-version-1",
  content_version_label: "v1.9",
  summary: {
    stage_count: 5,
    passed_stage_count: 1,
    attempt_count: 7,
    final_diagnosis_attempt_count: 1,
    chapter_practice_attempt_count: 2,
    evidenced_knowledge_point_count: 18,
    open_wrong_question_count: 3
  },
  chapters: [
    {
      chapter_order: 1,
      chapter: "进程管理",
      knowledge_point_count: 10,
      evidenced_knowledge_point_count: 6,
      average_mastery: 0.72,
      attempt_count: 4,
      latest_score: 0.8,
      weak_point_count: 1
    },
    {
      chapter_order: 2,
      chapter: "内存管理",
      knowledge_point_count: 8,
      evidenced_knowledge_point_count: 5,
      average_mastery: 0.58,
      attempt_count: 3,
      latest_score: 0.55,
      weak_point_count: 0
    }
  ],
  stages: [
    {
      source_id: "STG-01-1",
      stage_order: 1,
      chapter: "进程管理",
      objective: "认识进程与程序",
      attempts_used: 0,
      latest_score: null,
      latest_passed: null,
      status: "not_started",
      completed_at: null
    },
    {
      source_id: "STG-01-2",
      stage_order: 2,
      chapter: "进程管理",
      objective: "理解进程同步",
      attempts_used: 1,
      latest_score: null,
      latest_passed: null,
      status: "in_progress",
      completed_at: null
    },
    {
      source_id: "STG-02-1",
      stage_order: 3,
      chapter: "内存管理",
      objective: "理解连续内存分配",
      attempts_used: 1,
      latest_score: 0.55,
      latest_passed: false,
      status: "needs_remediation",
      completed_at: "2026-08-07T08:00:00Z"
    },
    {
      source_id: "STG-02-2",
      stage_order: 4,
      chapter: "内存管理",
      objective: "理解分页",
      attempts_used: 3,
      latest_score: 0.58,
      latest_passed: false,
      status: "exhausted",
      completed_at: "2026-08-07T09:00:00Z"
    },
    {
      source_id: "STG-02-3",
      stage_order: 5,
      chapter: "内存管理",
      objective: "理解虚拟内存",
      attempts_used: 2,
      latest_score: 0.9,
      latest_passed: true,
      status: "passed",
      completed_at: "2026-08-07T10:00:00Z"
    }
  ],
  weak_points: [
    {
      knowledge_point_source_id: "KP-01-002",
      knowledge_point_name: "上下文切换",
      chapter: "进程管理",
      difficulty: "核心",
      open_wrong_question_count: 2,
      total_error_count: 4,
      mastery: 0.35,
      target_url:
        "/learn/points/KP-01-002?courseId=course-1&stageId=STG-01-1",
      recommendation: "先复习“上下文切换”讲解，再回到期末按章刷题验证。"
    }
  ],
  next_tasks: [
    {
      kind: "resume_stage",
      title: "继续第 2 阶段 - 进程管理",
      reason: "这个阶段已有未完成的正式测试，先从这里接着做。",
      target_url: "/learn/stages/STG-01-2?courseId=course-1"
    },
    {
      kind: "review_weak_point",
      title: "复习上下文切换",
      reason: "现有正式作答证据显示，这个知识点最需要先补强。",
      target_url:
        "/learn/points/KP-01-002?courseId=course-1&stageId=STG-01-1"
    },
    {
      kind: "review_weak_point",
      title: "复习分页地址转换",
      reason: "现有正式作答证据显示，这个知识点最需要先补强。",
      target_url:
        "/learn/points/KP-02-010?courseId=course-1&stageId=STG-02-2"
    }
  ],
  algorithm_version: "learning-record-v3"
};

const emptyReviews: LearningReviewScheduleList = {
  items: [],
  algorithm_version: "review-ladder-v1"
};

function mockRecordAndReviews(
  record: LearningRecordResponse,
  reviews: LearningReviewScheduleList = emptyReviews
): ReturnType<typeof vi.fn<typeof fetch>> {
  return vi.fn<typeof fetch>().mockImplementation(async (input) => {
    const url = String(input);
    if (url.includes("/api/v1/learning/review-schedules")) {
      return okJson(reviews);
    }
    return okJson(record);
  });
}

function errorJson(status: number, code: string): Response {
  return new Response(JSON.stringify({ detail: { code } }), {
    status,
    headers: { "Content-Type": "application/json" }
  });
}

describe("LearningRecord", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("keeps both drafts through schedule and record outages, but clears the view on access denial",async()=>{
    let failed = "";
    let reads = 0;
    vi.stubGlobal("fetch",vi.fn(async (input) => {
      if (String(input).includes("review-schedules")) return failed === "schedule" ? errorJson(503,"busy") : okJson(emptyReviews);
      reads++;
      if (failed === "forbidden") return errorJson(403,"course_scope_forbidden");
      if (failed === "record") return errorJson(503,"busy");
      return okJson(recordFixture);
    }));
    const w = await mountWithRouter(LearningRecord,"/learn/record?courseId=course-1");
    await flushPromises();
    const first = w.get<HTMLTextAreaElement>("#learning-record-question");
    const second = w.get<HTMLTextAreaElement>("#learning-record-course-question");
    await first.setValue("学习问题"); await second.setValue("课程问题");
    failed="schedule"; await w.setProps({refreshKey:1}); await flushPromises();
    expect(w.get("[role=alert]").text()).toContain("复习计划");
    failed=""; await w.get("[role=alert] button").trigger("click"); await flushPromises();
    expect(reads).toBe(2);
    expect(w.find("[role=alert]").exists()).toBe(false);
    failed="record"; await w.setProps({refreshKey:2}); await flushPromises();
    expect(w.get("[role=alert]").text()).toContain("上次读取");
    expect(w.get<HTMLTextAreaElement>("#learning-record-question").element.value).toBe("学习问题");
    expect(w.get<HTMLTextAreaElement>("#learning-record-course-question").element.value).toBe("课程问题");
    failed="forbidden"; await w.setProps({refreshKey:3}); await flushPromises();
    expect(w.find("[data-record-qa]").exists()).toBe(false);
    expect(w.find("[data-summary-card]").exists()).toBe(false);
    w.unmount();
  });

  it("renders summary, backend-ordered tasks and five student stage states", async () => {
    vi.stubGlobal("fetch", mockRecordAndReviews(recordFixture));

    const wrapper = await mountWithRouter(
      LearningRecord,
      "/learn/record?courseId=course-1"
    );
    expect(wrapper.get(".record-history-link").attributes("href")).toBe("/learn/history?courseId=course-1");
    await flushPromises();

    expect(wrapper.find("[data-record-qa]").exists()).toBe(true);
    expect(wrapper.get("[data-record-qa]").text()).toContain("学习情况");
    expect(wrapper.get("[data-record-qa]").text()).not.toContain("操作系统知识");
    expect(wrapper.find("[data-record-course-qa]").exists()).toBe(true);
    expect(wrapper.get("[data-record-course-qa]").text()).toContain(
      "操作系统知识"
    );
    expect(wrapper.get(studioEnabled ? ".pulse" : "[data-summary-card]").text())
      .toContain(studioEnabled ? "已通过 1 / 5 个阶段" : "已通过 1 个");
    expect(wrapper.get("[data-summary-card]").text()).toContain("7 次正式尝试");
    expect(wrapper.get("[data-summary-card]").text()).toContain("18 个知识点有正式作答");
    expect(wrapper.get("details[data-ui-key='record-summary']").attributes("open")).toBeUndefined();
    expect(wrapper.get(studioEnabled ? ".retry-link" : "[data-summary-card]").text()).toContain(studioEnabled ? "3 道未解决的错题" : "3 道未解决错题");
    expect(wrapper.get("[data-summary-card]").text()).toContain("快速诊断 1 次");
    expect(wrapper.get("[data-summary-card]").text()).toContain("按章刷题 2 次");
    if (studioEnabled) {
      expect(wrapper.find("[data-chapter-records]").exists()).toBe(false);
      const bars = wrapper.findAll(".bars button");
      expect(bars).toHaveLength(2);
      expect(wrapper.get(".chapter-info").text()).toContain("平均掌握度 72%");
      await bars[1].trigger("click");
      const selected = wrapper.get(".chapter-info").text();
      expect(selected).toContain("平均掌握度 58%");
      expect(selected).toContain("正式作答 3 次");
      expect(selected).toContain("最近得分 55%");
      const draft = wrapper.get<HTMLTextAreaElement>("#learning-record-question");
      await draft.setValue("哪些章节要复习？");
      await wrapper.findAll(".question-scope button")[1].trigger("click");
      expect(wrapper.get("[data-record-qa]").isVisible()).toBe(false);
      expect(wrapper.get("[data-record-course-qa]").isVisible()).toBe(true);
      expect(wrapper.get<HTMLTextAreaElement>("#learning-record-course-question").element.value).toBe("");
      await wrapper.findAll(".question-scope button")[0].trigger("click");
      expect(draft.element.value).toBe("哪些章节要复习？");
    } else {
      expect(wrapper.findAll("[data-chapter-record]")).toHaveLength(2);
      expect(wrapper.get("[data-chapter-record]").text()).toContain("平均掌握度 72%");
    }
    expect(wrapper.findAll("[data-next-task]").map((node) => node.text())).toEqual([
      expect.stringContaining("继续第 2 阶段 - 进程管理"),
      expect.stringContaining("复习上下文切换"),
      expect.stringContaining("复习分页地址转换")
    ]);
    expect(
      wrapper
        .findAll("[data-next-task]")
        .map((node) => node.attributes("href"))
    ).toEqual(recordFixture.next_tasks.map((task) => task.target_url));
    expect(wrapper.findAll("[data-stage-status]").map((node) => node.text()))
      .toEqual([
        "未开始",
        "进行中",
        "需要补弱",
        "重测机会已用完",
        "已通过"
      ]);
    expect(wrapper.get("[data-weak-point]").text()).toContain("上下文切换");
    expect(wrapper.get("[data-weak-point]").text()).toContain("累计错误 4 次");
    expect(wrapper.get("[data-weak-point]").text()).toContain("掌握度 35%");
    expect(wrapper.get("[data-weak-point]").attributes("href")).toContain(
      "/learn/points/KP-01-002"
    );
    expect(wrapper.text()).not.toContain("STG-");
  });

  it("keeps a failure distinct from an empty record and offers a real retry", async () => {
    let attempts = 0;
    const fetchMock = vi.fn<typeof fetch>().mockImplementation(async (input) => {
      attempts += 1;
      if (attempts <= 2) {
        throw new Error("network_down");
      }
      const url = String(input);
      if (url.includes("/api/v1/learning/review-schedules")) {
        return okJson(emptyReviews);
      }
      return okJson(recordFixture);
    });
    vi.stubGlobal("fetch", fetchMock);

    const wrapper = await mountWithRouter(
      LearningRecord,
      "/learn/record?courseId=course-1"
    );
    await flushPromises();

    expect(wrapper.text()).toContain("暂时无法读取学习档案");
    expect(wrapper.text()).not.toContain("暂无记录");

    await wrapper.get("[data-action='retry-record']").trigger("click");
    await flushPromises();

    expect(fetchMock).toHaveBeenCalledTimes(4);
    expect(wrapper.text()).toContain("操作系统学习档案");
  });

  it("shows due reviews without mixing them into next-task order", async () => {
    vi.stubGlobal(
      "fetch",
      mockRecordAndReviews(recordFixture, {
        items: [
          {
            course_id: "course-1",
            course_title: "操作系统",
            content_version_label: "test-v1",
            content_version_is_current: true,
            knowledge_point_source_id: "KP-01-001",
            title: "复习进程状态",
            due_at: "2026-08-16T00:00:00Z",
            interval_days: 3,
            target_url: "/learn/points/KP-01-001?courseId=course-1&stageId=STG-01-1",
            unavailable_reason_code: null
          }
        ],
        algorithm_version: "review-ladder-v1"
      })
    );

    const wrapper = await mountWithRouter(
      LearningRecord,
      "/learn/record?courseId=course-1"
    );
    await flushPromises();

    expect(wrapper.get("[data-due-review]").text()).toContain("复习进程状态");
    expect(wrapper.get("[data-due-review]").text()).toContain("间隔 3 天");
    expect(wrapper.get("[data-due-review]").attributes("href")).toBe(
      "/learn/points/KP-01-001?courseId=course-1&stageId=STG-01-1"
    );
    expect(wrapper.findAll("[data-next-task]")).toHaveLength(3);
    expect(wrapper.text()).not.toContain("KP-");
  });

  it("shows stale due reviews without a current-version learning link", async () => {
    vi.stubGlobal(
      "fetch",
      mockRecordAndReviews(recordFixture, {
        items: [
          {
            course_id: "course-1",
            course_title: "操作系统",
            content_version_label: "test-v1",
            content_version_is_current: false,
            knowledge_point_source_id: "KP-01-001",
            title: "复习进程状态",
            due_at: "2026-08-16T00:00:00Z",
            interval_days: 3,
            target_url: null,
            unavailable_reason_code: "target_version_not_current"
          }
        ],
        algorithm_version: "review-ladder-v1"
      })
    );

    const wrapper = await mountWithRouter(
      LearningRecord,
      "/learn/record?courseId=course-1"
    );
    await flushPromises();

    expect(wrapper.get("[data-stale-due-review]").text()).toContain("复习进程状态");
    expect(wrapper.get("[data-stale-due-review]").text()).toContain("课程已更新");
    expect(wrapper.find("[data-due-review]").exists()).toBe(false);
    expect(wrapper.get("[data-stale-due-review]").element.tagName).toBe("ARTICLE");
  });

  it("shows a useful permission message instead of retrying as empty data", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn<typeof fetch>().mockImplementation(async () =>
        errorJson(403, "course_scope_forbidden")
      )
    );

    const wrapper = await mountWithRouter(
      LearningRecord,
      "/learn/record?courseId=course-1"
    );
    await flushPromises();

    expect(wrapper.text()).toContain("你暂时没有这门课程的学习档案访问权限");
    expect(wrapper.text()).not.toContain("暂无记录");
  });

  it("does not send a request when the course address is missing", async () => {
    const fetchMock = vi.fn<typeof fetch>();
    vi.stubGlobal("fetch", fetchMock);

    const wrapper = await mountWithRouter(LearningRecord, "/learn/record");
    await flushPromises();

    expect(wrapper.text()).toContain("缺少课程信息");
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("keeps the newer course record when an earlier course response resolves late", async () => {
    let resolveOldRecord!: (response: Response) => void;
    let resolveOldReviews!: (response: Response) => void;
    vi.stubGlobal("fetch", vi.fn<typeof fetch>((input) => {
      const url = String(input);
      const old = url.includes("course-old");
      const reviews = url.includes("review-schedules");
      if (old) {
        return new Promise<Response>((resolve) => {
          if (reviews) resolveOldReviews = resolve;
          else resolveOldRecord = resolve;
        });
      }
      return Promise.resolve(okJson(reviews ? emptyReviews : {
        ...recordFixture, course_title: "新课程"
      }));
    }));
    const wrapper = await mountWithRouter(LearningRecord, "/learn/record?courseId=course-old");
    await flushPromises();
    await wrapper.vm.$router.replace("/learn/record?courseId=course-new");
    await flushPromises();
    resolveOldRecord(okJson({ ...recordFixture, course_title: "旧课程" }));
    resolveOldReviews(okJson(emptyReviews));
    await flushPromises();

    expect(wrapper.text()).toContain("新课程学习档案");
    expect(wrapper.text()).not.toContain("旧课程学习档案");
  });
});
