import { flushPromises } from "@vue/test-utils";
import { afterEach, describe, expect, it, vi } from "vitest";

import { courseFixture, okJson } from "../test/fixtures";
import { mountWithRouter } from "../test/mountWithRouter";
import LearningHistory from "./LearningHistory.vue";
import scope from "../data/finalReviewScope.json";

const historyFixture = {
  course_id: "course-1",
  course_title: "操作系统",
  current_content_version_id: "content-version-2",
  current_content_version_label: "v2.0",
  attempts: [
    {
      detail_url:
        "/learn/history/attempt?courseId=course-1&sessionId=session-current&attemptId=attempt-current",
      stage_source_id: "FINAL-REVIEW-CHAPTER-1",
      path_type: "final_review",
      chapter: "进程管理章节刷题",
      status: "completed",
      content_version_id: "content-version-2",
      content_version_label: "v2.0",
      content_version_is_current: true,
      attempt_number: 2,
      question_count: 20,
      score: 1,
      passed: true,
      weak_chapters: [],
      completed_at: "2026-08-17T09:00:00Z"
    },
    {
      detail_url:
        "/learn/history/attempt?courseId=course-1&sessionId=session-old&attemptId=attempt-old",
      stage_source_id: "STG-01-1",
      path_type: "final_review",
      chapter: "进程管理章节刷题",
      status: "completed",
      content_version_id: "content-version-1",
      content_version_label: "v1.9",
      content_version_is_current: false,
      attempt_number: 1,
      question_count: 24,
      score: 0.4,
      passed: false,
      weak_chapters: ["进程管理"],
      completed_at: "2026-08-16T09:00:00Z"
    }
  ],
  algorithm_version: "learning-history-v1" as const
};

describe("LearningHistory", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("links old beginner attempts to read-only replay without launching a new attempt", async () => {
    const attempts = ["进程的描述与控制", "存储器管理"].map((chapter, index) => ({
      ...historyFixture.attempts[1],
      detail_url: `/learn/history/attempt?courseId=course-1&sessionId=old-session-${index}&attemptId=old-attempt-${index}`,
      path_type: "beginner",
      chapter,
      status: "in_progress",
      completed_at: null,
      score: null,
      passed: null
    }));
    const fetchMock = vi.fn<typeof fetch>().mockImplementation((url) => Promise.resolve(
      okJson(url === "/api/v1/learning/overview" ? [courseFixture] : { ...historyFixture, attempts })
    ));
    vi.stubGlobal("fetch", fetchMock);

    const wrapper = await mountWithRouter(LearningHistory, "/learn/history?courseId=course-1");
    await flushPromises();

    const active = wrapper.get("[data-active-attempts]");
    expect(active.findAll('[data-action="view-history-attempt"]').map(link => link.attributes("href")))
      .toEqual(attempts.map(attempt => attempt.detail_url));
    expect(active.findAll("[data-history-attempt]").every(card => card.text().includes("仅支持只读回看，不能继续作答"))).toBe(true);
    expect(active.text()).not.toContain("请从对应学习路线继续本次作答");
    expect(active.find('[data-action="resume-history-attempt"]').exists()).toBe(false);
    await active.findAll('[data-action="view-history-attempt"]')[0].trigger("click");
    await vi.dynamicImportSettled();
    await flushPromises();
    expect(wrapper.vm.$router.currentRoute.value.fullPath).toBe(attempts[0].detail_url);
    expect(wrapper.emitted("startTest")).toBeUndefined();
    expect(fetchMock.mock.calls.every(([, init]) => !init?.method || init.method === "GET")).toBe(true);
    wrapper.unmount();
  });

  it("keeps old school-final records readable but removes the resume launch", async () => {
    const course={...courseFixture,course_id:scope.course_id,content_version_id:scope.content_version_id};
    const fixture={...historyFixture,course_id:scope.course_id,attempts:[{...historyFixture.attempts[0],status:'in_progress',completed_at:null,score:null,passed:null}]};
    vi.stubGlobal('fetch',vi.fn<typeof fetch>().mockImplementation(url=>Promise.resolve(okJson(url==='/api/v1/learning/overview'?[course]:fixture))));
    const wrapper=await mountWithRouter(LearningHistory,`/learn/history?courseId=${scope.course_id}`);
    await flushPromises();
    expect(wrapper.get('[data-active-attempts]').text()).toContain('进程管理章节刷题');
    expect(wrapper.find('[data-action="resume-history-attempt"]').exists()).toBe(false);
    expect(wrapper.find('[data-action="view-history-attempt"]').exists()).toBe(true);
    expect(wrapper.emitted('startTest')).toBeUndefined();
    wrapper.unmount();
  });

  it("resumes an in-progress 20-question chapter practice through the stage test", async () => {
    const fixture = {
      ...historyFixture,
      attempts: [
        {
          ...historyFixture.attempts[0],
          status: "in_progress" as const,
          completed_at: null,
          score: null,
          passed: null
        },
        historyFixture.attempts[1]
      ]
    };
    vi.stubGlobal("fetch", vi.fn<typeof fetch>().mockImplementation((url) =>
      Promise.resolve(
        okJson(
          url === "/api/v1/learning/overview" ? [courseFixture] : fixture
        )
      )
    ));

    const wrapper = await mountWithRouter(
      LearningHistory,
      "/learn/history?courseId=course-1"
    );
    await flushPromises();

    expect(wrapper.get("[data-history-current-version]").text()).toContain("v2.0");
    expect(wrapper.get("[data-active-attempts]").text()).toContain("进程管理章节刷题");
    expect(wrapper.get("[data-active-attempts]").text()).toContain("当前版本");
    expect(wrapper.get("[data-active-attempts]").text()).toContain("仍在进行中");
    expect(wrapper.get("[data-completed-attempts]").text()).toContain(
      "进程管理章节刷题"
    );
    expect(wrapper.get("[data-completed-attempts]").text()).toContain(
      "历史版本 v1.9"
    );
    expect(wrapper.text()).toContain("未通过");
    expect(wrapper.get("[data-completed-attempts]").text()).toContain("24 题");
    expect(wrapper.get("[data-completed-attempts]").text()).toContain("得分 40%");
    expect(wrapper.get("[data-completed-attempts]").text()).toContain("薄弱章节：进程管理");
    expect(wrapper.text()).not.toContain("session-old");
    expect(wrapper.text()).not.toContain("attempt-old");
    expect(wrapper.text()).not.toContain("STG-01-1");
    await wrapper.get("[data-action='resume-history-attempt']").trigger("click");

    expect(wrapper.emitted("startTest")).toEqual([
      [
        courseFixture,
        expect.objectContaining({
          source_id: "FINAL-REVIEW-CHAPTER-1",
          question_count: 20,
          pathType: "final_review"
        }),
        "chapter_practice",
        1,
        20
      ]
    ]);
    expect(wrapper.findAll("[data-action='view-history-attempt']").map((node) => node.attributes("href"))).toEqual([
      historyFixture.attempts[1].detail_url
    ]);
  });

  it("does not resume an old-version chapter practice against the current course", async () => {
    const fixture = {
      ...historyFixture,
      attempts: [
        {
          ...historyFixture.attempts[0],
          status: "in_progress" as const,
          content_version_is_current: false,
          content_version_label: "v1.9",
          completed_at: null,
          score: null,
          passed: null
        }
      ]
    };
    vi.stubGlobal("fetch", vi.fn<typeof fetch>().mockImplementation((url) =>
      Promise.resolve(
        okJson(
          url === "/api/v1/learning/overview" ? [courseFixture] : fixture
        )
      )
    ));

    const wrapper = await mountWithRouter(
      LearningHistory,
      "/learn/history?courseId=course-1"
    );
    await flushPromises();

    expect(wrapper.get("[data-active-attempts]").text()).toContain(
      "课程已更新，请从最新期末复习重新开始"
    );
    expect(wrapper.find("[data-action='resume-history-attempt']").exists()).toBe(
      false
    );
    expect(wrapper.emitted("startTest")).toBeUndefined();
  });

  it("keeps the newer course history when an earlier course response resolves late", async () => {
    let resolveOld!: (response: Response) => void;
    vi.stubGlobal("fetch", vi.fn<typeof fetch>((input) => {
      const url = String(input);
      if (url === "/api/v1/learning/overview") return Promise.resolve(okJson([courseFixture]));
      if (url.includes("course-old")) {
        return new Promise<Response>((resolve) => { resolveOld = resolve; });
      }
      return Promise.resolve(okJson({ ...historyFixture, course_title: "新课程" }));
    }));
    const wrapper = await mountWithRouter(LearningHistory, "/learn/history?courseId=course-old");
    await flushPromises();
    await wrapper.vm.$router.replace("/learn/history?courseId=course-new");
    await flushPromises();
    resolveOld(okJson({ ...historyFixture, course_title: "旧课程" }));
    await flushPromises();

    expect(wrapper.text()).toContain("新课程学习历史");
    expect(wrapper.text()).not.toContain("旧课程学习历史");
  });
});
