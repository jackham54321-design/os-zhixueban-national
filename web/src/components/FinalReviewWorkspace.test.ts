import { flushPromises } from "@vue/test-utils";
import { afterEach, describe, expect, it, vi } from "vitest";

import type {
  FinalReview,
  LearningOverview,
  LearningStageOverview
} from "../api";
import { courseFixture, okJson, stageFixture } from "../test/fixtures";
import { mountWithRouter } from "../test/mountWithRouter";
import FinalReviewWorkspace from "./FinalReviewWorkspace.vue";
import sourceScope from "../data/finalReviewScope.json";

const memoryStage: LearningStageOverview = {
  ...stageFixture,
  source_id: "STG-02-1",
  stage_order: 2,
  chapter_order: 2,
  chapter: "内存管理",
  objective: "掌握内存管理基础"
};

const courseWithFinal: LearningOverview = {
  ...courseFixture,
  available_paths: ["beginner", "final_review"],
  chapters: [
    courseFixture.chapters[0],
    {
      chapter_order: 2,
      chapter: "内存管理",
      stage_source_ids: [memoryStage.source_id],
      knowledge_point_count: 1
    }
  ],
  stages: [stageFixture, memoryStage]
};

const diagnosisFixture: FinalReview = {
  course_id: "course-1",
  course_title: "操作系统",
  content_version_id: "content-version-1",
  content_version_label: "v1.9",
  diagnosis: {
    status: "needs_diagnosis",
    required_stage_count: 2,
    completed_stage_count: 0
  },
  anchors: [
    {
      stage_source_id: stageFixture.source_id,
      stage_order: 1,
      chapter: "进程管理",
      objective: "掌握进程管理基础",
      status: "not_started",
      latest_score: null
    },
    {
      stage_source_id: memoryStage.source_id,
      stage_order: 2,
      chapter: "内存管理",
      objective: "掌握内存管理基础",
      status: "not_started",
      latest_score: null
    }
  ],
  practice_chapters: [
    {
      chapter_order: 1,
      chapter: "进程管理",
      available_question_count: 80,
      minimum_question_count: 20,
      difficulty_counts: { 基础: 40, 核心: 30, 进阶: 10 },
      available: true
    },
    {
      chapter_order: 2,
      chapter: "内存管理",
      available_question_count: 60,
      minimum_question_count: 20,
      difficulty_counts: { 基础: 30, 核心: 20, 进阶: 10 },
      available: true
    }
  ],
  actions: [
    {
      kind: "start_diagnosis",
      title: "开始进程管理诊断",
      reason: "先完成这个代表阶段，系统才能用正式证据安排复习。",
      target_url:
        "/learn/stages/STG-01-1?courseId=course-1&pathType=final_review",
      stage_source_id: stageFixture.source_id
    },
    {
      kind: "start_diagnosis",
      title: "开始内存管理诊断",
      reason: "先完成这个代表阶段，系统才能用正式证据安排复习。",
      target_url:
        "/learn/stages/STG-02-1?courseId=course-1&pathType=final_review",
      stage_source_id: memoryStage.source_id
    }
  ],
  algorithm_version: "final-review-v1"
};

const fullCourseDiagnosis: FinalReview = {
  ...diagnosisFixture,
  diagnosis: {
    status: "needs_diagnosis",
    required_stage_count: 8,
    completed_stage_count: 0
  },
  anchors: Array.from({ length: 8 }, (_, index) => ({
    stage_source_id: `STG-${String(index + 1).padStart(2, "0")}-2`,
    stage_order: index + 1,
    chapter: `第 ${index + 1} 章`,
    objective: `诊断第 ${index + 1} 章核心内容`,
    status: "not_started" as const,
    latest_score: null
  })),
  actions: [
    {
      kind: "start_diagnosis",
      title: "开始全课程综合诊断",
      reason: "每章 3 题，共 24 题；完成后再按正式证据安排复习。",
      target_url: "/learn/final?courseId=course-1",
      stage_source_id: "FINAL-REVIEW"
    }
  ],
  algorithm_version: "final-review-v2"
};

const v3Diagnosis: FinalReview = {
  ...fullCourseDiagnosis,
  diagnosis: {
    status: "needs_diagnosis",
    required_stage_count: 8,
    completed_stage_count: 0
  },
  practice_chapters: Array.from({ length: 8 }, (_, index) => ({
    chapter_order: index + 1,
    chapter: `第 ${index + 1} 章`,
    available_question_count: 28 + index,
    minimum_question_count: 20,
    review_band_counts: { foundation: 8, core: 8, challenge: 8 },
    available: true
  })),
  diagnostic_question_count: 24,
  estimated_minutes: 50,
  actions: [
    {
      kind: "start_diagnosis",
      title: "开始全课程综合诊断",
      reason: "24 题覆盖八章，完成后按正式证据安排复习。",
      target_url: "/learn/final?courseId=course-1",
      stage_source_id: "FINAL-REVIEW"
    }
  ],
  algorithm_version: "final-review-v3"
};

function finalReviewFetch(review: FinalReview = diagnosisFixture): typeof fetch {
  return vi.fn<typeof fetch>().mockImplementation((input) => {
    const url = String(input);
    if (url.startsWith("/api/v1/learning/final-review")) {
      return Promise.resolve(okJson(review));
    }
    if (url === "/api/v1/learning/overview") {
      return Promise.resolve(okJson([courseWithFinal]));
    }
    return Promise.reject(new Error(`unexpected_request:${url}`));
  });
}

describe("FinalReviewWorkspace", () => {
  it("quarantines the mislabeled local question pool while retaining teacher exercises", async () => {
    const course = { ...courseWithFinal, course_id: sourceScope.course_id, content_version_id: sourceScope.content_version_id, teacher_review_status: "pending" as const };
    const review = { ...v3Diagnosis, course_id: sourceScope.course_id, content_version_id: sourceScope.content_version_id };
    vi.stubGlobal("fetch", vi.fn<typeof fetch>().mockImplementation(input => String(input).startsWith("/api/v1/learning/final-review")
      ? Promise.resolve(okJson(review)) : Promise.resolve(okJson([course]))));
    const wrapper = await mountWithRouter(FinalReviewWorkspace, `/learn/final?courseId=${sourceScope.course_id}`);
    await flushPromises();
    expect(wrapper.text()).not.toContain("教师待审");
    expect(wrapper.find("[data-final-scope-pending]").exists()).toBe(true);
    expect(wrapper.find("[data-v3-diagnostic-control]").exists()).toBe(false);
    expect(wrapper.find("[data-chapter-practice]").exists()).toBe(false);
    expect(wrapper.emitted("startTest")).toBeUndefined();
    const worked = wrapper.get('[aria-labelledby="school-worked-problems-title"]');
    expect(worked.findAll('a[href*="/learn/final/problems/"]')).toHaveLength(13);
    for (const slug of ["file-directory", "file-linked", "file-bitmap"]) {
      expect(worked.find(`a[href*="/problems/${slug}?"]`).exists()).toBe(true);
    }
    expect(worked.get('details').text()).toContain('同范围补充练习');
    expect(worked.get('details').find('a[href*="/problems/address?"]').exists()).toBe(true);
    expect(worked.find('a[href*="/problems/address-homework?"]').exists()).toBe(true);
    expect(wrapper.find("[data-network-reference-pages]").exists()).toBe(false);
    expect(wrapper.find('[data-school-final-home]').exists()).toBe(true);
    expect(wrapper.findAll('a[href*="/learn/final/essentials/"]')).toHaveLength(25);
    expect(wrapper.find('a[href*="/learn/final/essentials/file-basics"]').exists()).toBe(true);
    expect(vi.mocked(fetch).mock.calls.some(([input])=>String(input).startsWith('/api/v1/learning/final-review'))).toBe(false);
    wrapper.unmount();
  });
  it.each(["teacher_review_online", "review_qa"] as const)(
    "uses backend %s mode to control every practice entry",
    async (mode) => {
      vi.stubGlobal("fetch", vi.fn<typeof fetch>().mockImplementation((input) =>
        Promise.resolve(okJson(String(input).includes("/overview")
          ? [{ ...courseWithFinal, access_mode: "preview", learning_access_mode: mode }]
          : v3Diagnosis))
      ));
      const wrapper = await mountWithRouter(FinalReviewWorkspace, "/learn/final?courseId=course-1");
      await flushPromises();
      expect(wrapper.find(`[data-review-mode='${mode}']`).exists()).toBe(true);
      const diagnostic = wrapper.get("[data-v3-diagnostic-control]");
      const practice = wrapper.get("button[data-chapter-order='1']");
      expect(diagnostic.attributes("disabled") !== undefined).toBe(mode === "teacher_review_online");
      expect(practice.attributes("disabled") !== undefined).toBe(mode === "teacher_review_online");
      await diagnostic.trigger("click");
      expect(Boolean(wrapper.emitted("startTest"))).toBe(mode === "review_qa");
    }
  );

  it("shows under-review guidance for a direct final-review URL without retrying as a network error", async () => {
    vi.stubGlobal("fetch", vi.fn<typeof fetch>().mockImplementation((input) =>
      Promise.resolve(String(input).includes("/overview")
        ? okJson([])
        : new Response(JSON.stringify({ detail: { code: "content_under_review" } }), {
          status: 409, headers: { "Content-Type": "application/json" }
        }))
    ));
    const wrapper = await mountWithRouter(FinalReviewWorkspace, "/learn/final?courseId=course-1");
    await flushPromises();
    expect(wrapper.find("[data-review-mode='content_under_review']").exists()).toBe(true);
    expect(wrapper.find("[data-action='retry-final-review']").exists()).toBe(false);
    expect(wrapper.find("[data-final-mode]").exists()).toBe(false);
  });
  it("explains legacy-pool isolation without suggesting a network retry", async () => {
    vi.stubGlobal("fetch", vi.fn<typeof fetch>().mockImplementation((input) =>
      Promise.resolve(String(input).includes("/overview") ? okJson([]) : new Response(
        JSON.stringify({ detail: { code: "school_final_legacy_pool_isolated" } }),
        { status: 409, headers: { "Content-Type": "application/json" } }
      ))));
    const wrapper = await mountWithRouter(FinalReviewWorkspace, "/learn/final?courseId=course-1");
    await flushPromises();
    expect(wrapper.text()).toContain("隔离");
    expect(wrapper.text()).toContain("记录");
    expect(wrapper.find("[data-action='retry-final-review']").exists()).toBe(false);
    expect(wrapper.find("[data-final-mode]").exists()).toBe(false);
    wrapper.unmount();
  });
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("shows diagnosis coverage and starts the selected real stage exactly once", async () => {
    vi.stubGlobal("fetch", finalReviewFetch());

    const wrapper = await mountWithRouter(
      FinalReviewWorkspace,
      "/learn/final?courseId=course-1"
    );
    await flushPromises();

    expect(wrapper.get("[data-diagnosis-progress]").text()).toContain("0 / 2");
    expect(wrapper.findAll("[data-final-action]").map((node) => node.text()))
      .toEqual([
        expect.stringContaining("开始进程管理诊断"),
        expect.stringContaining("开始内存管理诊断")
      ]);
    expect(wrapper.text()).not.toContain("STG-");
    expect(wrapper.text()).not.toContain("KP-");

    await wrapper
      .get("[data-final-action][data-action-kind='start_diagnosis']")
      .trigger("click");

    expect(wrapper.emitted("startTest")).toEqual([
      [courseWithFinal, stageFixture]
    ]);
  });

  it("starts one balanced full-course diagnostic instead of eight stage tests", async () => {
    vi.stubGlobal("fetch", finalReviewFetch(fullCourseDiagnosis));

    const wrapper = await mountWithRouter(
      FinalReviewWorkspace,
      "/learn/final?courseId=course-1"
    );
    await flushPromises();

    expect(wrapper.get("[data-diagnosis-progress]").text()).toContain("0 / 8");
    expect(wrapper.findAll("[data-final-action]")).toHaveLength(1);
    expect(wrapper.get("[data-final-action]").text()).toContain("共 24 题");

    await wrapper.get("[data-final-action]").trigger("click");

    expect(wrapper.emitted("startTest")).toEqual([
      [
        courseWithFinal,
        expect.objectContaining({
          source_id: "FINAL-REVIEW",
          chapter: "全课程期末诊断",
          question_count: 24
        }),
        "final_review"
      ]
    ]);
  });

  it("keeps both V3 entrances expanded with backend-owned 24-question facts", async () => {
    vi.stubGlobal("fetch", finalReviewFetch(v3Diagnosis));

    const wrapper = await mountWithRouter(
      FinalReviewWorkspace,
      "/learn/final?courseId=course-1"
    );
    await flushPromises();

    expect(wrapper.get("[data-final-mode='diagnostic']").text()).toContain("24 题");
    expect(wrapper.get("[data-final-mode='diagnostic']").text()).toContain("约 50 分钟");
    expect(wrapper.findAll("[data-final-mode-card]")).toHaveLength(2);
    expect(wrapper.findAll("[data-v3-diagnostic-control]")).toHaveLength(1);
    expect(wrapper.findAll("button[data-diagnosis-anchor]")).toHaveLength(0);
    const coverage = wrapper.findAll("[data-v3-diagnosis-coverage-item]");
    expect(coverage).toHaveLength(8);
    expect(coverage.every((item) => !item.classes().includes("route-card"))).toBe(
      true
    );
    expect(coverage[0]?.text()).toContain("第 1 章");
    expect(coverage[0]?.text()).toContain("尚未诊断");
    expect(coverage[0]?.text()).not.toContain("诊断第 1 章核心内容");
    expect(wrapper.get("[data-v3-diagnosis-coverage]").text()).not.toContain(
      "诊断第 1 章核心内容"
    );
    expect(wrapper.findAll("[data-chapter-practice]")).toHaveLength(8);
    const practiceButtons = wrapper.findAll<HTMLButtonElement>("[data-chapter-order]");
    expect(practiceButtons).toHaveLength(8);
    expect(practiceButtons.every((button) => !button.element.disabled)).toBe(true);
    expect(wrapper.get("[data-chapter-practice]").text()).toContain(
      "可用 28 题 · 基础档 8 · 核心档 8 · 挑战档 8"
    );
    expect(wrapper.get("[data-chapter-practice]").text()).not.toContain("审阅带");
    expect(
      wrapper.findAll("[data-final-action][data-action-kind='start_diagnosis']")
    ).toHaveLength(0);

    await wrapper.get("[data-v3-diagnostic-control]").trigger("click");

    expect(wrapper.emitted("startTest")).toEqual([
      [
        courseWithFinal,
        expect.objectContaining({
          source_id: "FINAL-REVIEW",
          question_count: 24
        }),
        "final_review"
      ]
    ]);
  });

  it("starts chapter practice with a custom count within inventory", async () => {
    vi.stubGlobal("fetch", finalReviewFetch(fullCourseDiagnosis));

    const wrapper = await mountWithRouter(
      FinalReviewWorkspace,
      "/learn/final?courseId=course-1"
    );
    await flushPromises();

    expect(wrapper.findAll("[data-chapter-practice]")).toHaveLength(2);
    const count = wrapper.get<HTMLInputElement>("[aria-label='进程管理题量']");
    await count.setValue(35);
    await wrapper.get("[data-chapter-order='1']").trigger("click");

    expect(wrapper.emitted("startTest")?.at(-1)).toEqual([
      courseWithFinal,
      expect.objectContaining({
        source_id: "FINAL-REVIEW-CHAPTER-1",
        question_count: 35
      }),
      "chapter_practice",
      1,
      35,
      true
    ]);
  });

  it("validates integer chapter-practice counts against the backend bounds", async () => {
    vi.stubGlobal("fetch", finalReviewFetch(v3Diagnosis));

    const wrapper = await mountWithRouter(
      FinalReviewWorkspace,
      "/learn/final?courseId=course-1"
    );
    await flushPromises();

    const count = wrapper.get<HTMLInputElement>("[aria-label='第 1 章题量']");
    await count.setValue(19);
    expect(wrapper.get("[data-chapter-order='1']").attributes("disabled")).toBeDefined();
    expect(wrapper.get("[data-practice-count-error='1']").text()).toContain("20 到 28");
    await wrapper.get("[data-chapter-order='1']").trigger("click");
    expect(wrapper.emitted("startTest")).toBeUndefined();

    await count.setValue(29);
    expect(wrapper.get("[data-chapter-order='1']").attributes("disabled")).toBeDefined();
    expect(wrapper.get("[data-practice-count-error='1']").text()).toContain("20 到 28");

    await count.setValue(20.5);
    expect(wrapper.get("[data-chapter-order='1']").attributes("disabled")).toBeDefined();
    expect(wrapper.get("[data-practice-count-error='1']").text()).toContain("整数");

    await count.setValue(20);
    await wrapper.get("[data-chapter-order='1']").trigger("click");
    expect(wrapper.emitted("startTest")?.at(-1)).toEqual([
      courseWithFinal,
      expect.objectContaining({
        source_id: "FINAL-REVIEW-CHAPTER-1",
        question_count: 20
      }),
      "chapter_practice",
      1,
      20,
      true
    ]);

    await count.setValue(28);
    await wrapper.get("[data-chapter-order='1']").trigger("click");
    expect(wrapper.emitted("startTest")?.at(-1)).toEqual([
      courseWithFinal,
      expect.objectContaining({ question_count: 28 }),
      "chapter_practice",
      1,
      28,
      true
    ]);
  });

  it("keeps awaiting teacher review reopenable after refresh and remount without official actions", async () => {
    const awaitingReview: FinalReview = {
      ...v3Diagnosis,
      diagnosis: {
        ...v3Diagnosis.diagnosis,
        status: "awaiting_review"
      },
      actions: []
    };
    vi.stubGlobal("fetch", finalReviewFetch(awaitingReview));

    const wrapper = await mountWithRouter(
      FinalReviewWorkspace,
      "/learn/final?courseId=course-1"
    );
    await flushPromises();
    expect(wrapper.get("[data-final-mode='diagnostic']").text()).toContain(
      "等待教师复核"
    );
    expect(wrapper.findAll("[data-final-action]")).toHaveLength(0);
    expect(wrapper.findAll("[data-v3-diagnostic-control]")).toHaveLength(1);
    expect(wrapper.get("[data-v3-diagnostic-control]").text()).toContain(
      "查看待复核答卷"
    );
    expect(wrapper.findAll("[data-v3-diagnosis-coverage-item]")).toHaveLength(8);

    await wrapper.setProps({ refreshKey: 1 });
    await flushPromises();
    expect(wrapper.findAll("[data-final-action]")).toHaveLength(0);
    wrapper.unmount();

    const reloaded = await mountWithRouter(
      FinalReviewWorkspace,
      "/learn/final?courseId=course-1"
    );
    await flushPromises();
    expect(reloaded.get("[data-final-mode='diagnostic']").text()).toContain(
      "等待教师复核"
    );
    expect(reloaded.findAll("[data-final-action]")).toHaveLength(0);
    await reloaded.get("[data-v3-diagnostic-control]").trigger("click");
    expect(reloaded.emitted("startTest")?.at(-1)).toEqual([
      courseWithFinal,
      expect.objectContaining({
        source_id: "FINAL-REVIEW",
        question_count: 24
      }),
      "final_review"
    ]);
  });

  it("preserves backend action order and links after diagnosis is ready", async () => {
    const ready: FinalReview = {
      ...diagnosisFixture,
      diagnosis: {
        status: "ready",
        required_stage_count: 2,
        completed_stage_count: 2
      },
      actions: [
        {
          kind: "review_weak_point",
          title: "复习上下文切换",
          reason: "这是当前证据最薄弱的一项。",
          target_url:
            "/learn/points/KP-01-2?courseId=course-1&stageId=STG-01-1&pathType=final_review",
          stage_source_id: null
        },
        {
          kind: "prepare_retest",
          title: "补弱后换题重测 - 进程管理",
          reason: "完成薄弱点学习后再换题。",
          target_url:
            "/learn/stages/STG-01-1?courseId=course-1&pathType=final_review",
          stage_source_id: stageFixture.source_id
        }
      ]
    };
    vi.stubGlobal("fetch", finalReviewFetch(ready));

    const wrapper = await mountWithRouter(
      FinalReviewWorkspace,
      "/learn/final?courseId=course-1"
    );
    await flushPromises();

    expect(wrapper.findAll("[data-final-action]").map((node) => node.text()))
      .toEqual([
        expect.stringContaining("复习上下文切换"),
        expect.stringContaining("补弱后换题重测")
      ]);
    expect(
      wrapper.findAll("[data-final-action]").map((node) => node.attributes("href"))
    ).toEqual(ready.actions.map((action) => action.target_url));
  });

  it("keeps a network failure distinct and retries the two read contracts", async () => {
    let finalCalls = 0;
    const fetchMock = vi.fn<typeof fetch>().mockImplementation((input) => {
      const url = String(input);
      if (url.startsWith("/api/v1/learning/final-review")) {
        finalCalls += 1;
        return finalCalls === 1
          ? Promise.reject(new Error("network_down"))
          : Promise.resolve(okJson(diagnosisFixture));
      }
      return Promise.resolve(okJson([courseWithFinal]));
    });
    vi.stubGlobal("fetch", fetchMock);

    const wrapper = await mountWithRouter(
      FinalReviewWorkspace,
      "/learn/final?courseId=course-1"
    );
    await flushPromises();
    expect(wrapper.text()).toContain("暂时无法读取期末复习计划");

    await wrapper.get("[data-action='retry-final-review']").trigger("click");
    await flushPromises();

    expect(finalCalls).toBe(2);
    expect(wrapper.text()).toContain("开始进程管理诊断");
  });
});

describe("diagnosis anchor cards", () => {
  it("starts the diagnosis when an anchor card is clicked (keyboard too) without manual scrolling", async () => {
    vi.stubGlobal("fetch", finalReviewFetch(fullCourseDiagnosis));

    const wrapper = await mountWithRouter(
      FinalReviewWorkspace,
      "/learn/final?courseId=course-1"
    );
    await flushPromises();

    const anchors = wrapper.findAll("[data-diagnosis-anchor]");
    expect(anchors.length).toBeGreaterThan(0);
    for (const anchor of anchors) {
      expect(anchor.element.tagName).toBe("BUTTON");
    }

    const testPanel = document.createElement("section");
    testPanel.className = "stage-test-panel";
    testPanel.scrollIntoView = vi.fn();
    document.body.appendChild(testPanel);

    await anchors[0]!.trigger("click");
    await flushPromises();
    expect(wrapper.emitted("startTest")).toEqual([
      [
        courseWithFinal,
        expect.objectContaining({ source_id: "FINAL-REVIEW" }),
        "final_review"
      ]
    ]);
    expect(testPanel.scrollIntoView).not.toHaveBeenCalled();
    testPanel.remove();

    await anchors[1]!.trigger("keydown.enter");
    expect(wrapper.emitted("startTest")).toHaveLength(2);
  });
});
