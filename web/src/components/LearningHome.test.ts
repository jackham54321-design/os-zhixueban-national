import { flushPromises, mount } from "@vue/test-utils";
import { shallowRef } from "vue";
import { createMemoryHistory } from "vue-router";
import { createAppRouter } from "../router";
import { courseAgentContextKey, type AgentPageSlot } from "../courseAgentContext";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { LearningOverview } from "../api";
import { courseFixture, okJson } from "../test/fixtures";
import { mountWithRouter } from "../test/mountWithRouter";
import LearningHome from "./LearningHome.vue";

const overviewFixture: LearningOverview = {
  ...courseFixture,
  continue_target: {
    path_type: "beginner",
    stage_source_id: "STG-01-1",
    knowledge_point_source_id: "KP-01-001",
    url: "/learn/points/KP-01-001?courseId=course-1&stageId=STG-01-1"
  },
  chapters: [
    courseFixture.chapters[0],
    {
      chapter_order: 2,
      chapter: "内存管理",
      stage_source_ids: ["STG-02-1", "STG-02-2"],
      knowledge_point_count: 42
    }
  ]
};

const fullCourseOverview: LearningOverview = {
  ...overviewFixture,
  chapters: Array.from({ length: 8 }, (_, index) => ({
    chapter_order: index + 1,
    chapter: `第 ${index + 1} 章主题`,
    stage_source_ids: [`STG-${String(index + 1).padStart(2, "0")}-1`],
    knowledge_point_count: index + 10
  }))
};

function emptyDueReviews() {
  return {
    items: [] as const,
    algorithm_version: "review-ladder-v1" as const
  };
}

function stubHomeApis(
  overview: LearningOverview[] | Response | Error
): ReturnType<typeof vi.fn<typeof fetch>> {
  const fetchMock = vi.fn<typeof fetch>().mockImplementation((input) => {
    const url = String(input);
    if (url.includes("/learning/review-schedules")) {
      return Promise.resolve(okJson(emptyDueReviews()));
    }
    if (url.includes("/learning/recheck-assignments")) {
      return Promise.resolve(okJson([]));
    }
    if (overview instanceof Error) {
      return Promise.reject(overview);
    }
    if (overview instanceof Response) {
      return Promise.resolve(overview);
    }
    return Promise.resolve(okJson(overview));
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

function errorJson(status: number, code: string): Response {
  return new Response(JSON.stringify({ detail: { code } }), {
    status,
    headers: { "Content-Type": "application/json" }
  });
}

describe("LearningHome", () => {
  it("does not let a teacher preview take over the active student course", async () => {
    const slot=shallowRef<AgentPageSlot>(null);
    const student:LearningOverview={...overviewFixture,course_id:"main",course_title:"学生主课",content_version_id:"current",
      next_action:{kind:"continue",title:"读课",reason:"上次位置",target_url:"/learn/points/one?courseId=main"}};
    stubHomeApis([{...student,course_id:"teacher",course_title:"教师预览",access_mode:"preview",
      learning_access_mode:"teacher_review_online",next_action:null},student]);
    const router=createAppRouter(createMemoryHistory());
    await router.push("/learn");await router.isReady();
    const wrapper=mount(LearningHome,{props:{accessToken:"test",refreshKey:0},global:{
      plugins:[router],provide:{[courseAgentContextKey as symbol]:slot}
    }});
    await flushPromises();
    expect(slot.value?.page).toMatchObject({course_id:"main",content_version_id:"current"});
    expect(slot.value?.label).toBe("学生主课");
    wrapper.unmount();
    expect(slot.value).toBeNull();
  });
  it("does not call a saved reading position a pass or a new start", async () => {
    stubHomeApis([overviewFixture]);
    const wrapper = await mountWithRouter(LearningHome, "/learn");
    await flushPromises();
    const label = wrapper.get("[data-path-entry='beginner']").text();
    expect(label).toContain("已开始");
    expect(label).toContain("已通过 0 /");
    expect(label).not.toContain("尚未开始");
    wrapper.unmount();
  });

  it("groups a coincident teacher and scheduled review only within the same course and version", async () => {
    const task = {
      course_id: "course-1", course_title: "操作系统", due_at: "2026-12-14T08:00:00Z",
      target_url: "/learn/points/KP-01-001?courseId=course-1&stageId=STG-01-1",
      content_version_label: "test-v1", knowledge_point_name: "进程状态", status: "assigned"
    };
    const review = { ...task, content_version_is_current: true, interval_days: 3, title: "复习进程状态" };
    vi.stubGlobal("fetch", vi.fn(async (input) => {
      if (String(input).includes("review-schedules")) return okJson({ items: [review] });
      if (String(input).includes("recheck-assignments")) return okJson([task, { ...task, status: "completed" }]);
      return okJson([courseFixture]);
    }));
    const wrapper = await mountWithRouter(LearningHome, "/learn");
    await flushPromises();
    expect(wrapper.findAll("[data-home-recheck], [data-home-due-review]")).toHaveLength(1);
    const row = wrapper.get("[data-home-recheck][data-home-due-review]");
    expect(row.attributes("href")).toBe(task.target_url);
    expect(row.text()).toContain("复习间隔 3 天");
    expect(row.text()).toContain("老师布置");
    expect(row.text()).toContain("正式作答正确一次");
    wrapper.unmount();
  });
  it("shows a review holding page without exposing old learning links", async () => {
    stubHomeApis([{
      ...overviewFixture,
      learning_access_mode: "content_under_review"
    }]);
    const wrapper = await mountWithRouter(LearningHome, "/learn");
    await flushPromises();
    expect(wrapper.get("[data-review-mode='content_under_review']").text()).toContain("课程内容正在审核");
    expect(wrapper.find("[data-path-entry]").exists()).toBe(false);
    expect(wrapper.find("[data-action='continue-learning']").exists()).toBe(false);
    expect(wrapper.find("[data-chapter-card]").exists()).toBe(false);
    expect(wrapper.get("a[href='/learn/history?courseId=course-1']").text()).toBe("查看历史作答");
  });

  it("distinguishes a writable QA account from a read-only reviewer", async () => {
    stubHomeApis([{
      ...overviewFixture,
      access_mode: "preview",
      learning_access_mode: "review_qa"
    }]);
    const wrapper = await mountWithRouter(LearningHome, "/learn");
    await flushPromises();
    expect(wrapper.get("[data-review-mode='review_qa']").text()).toContain("验收账号");
    expect(wrapper.find("[data-review-mode='teacher_review_online']").exists()).toBe(false);
    expect(wrapper.find("[data-path-entry='beginner']").exists()).toBe(true);
  });
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("shows the available beginner path, continue target and one chapter per card", async () => {
    stubHomeApis([overviewFixture]);

    const wrapper = await mountWithRouter(LearningHome, "/learn");
    await flushPromises();

    expect(wrapper.get("[data-action='continue-learning']").attributes("href"))
      .toBe(overviewFixture.continue_target?.url);
    expect(wrapper.get("[data-path-entry='beginner']").text()).toContain(
      "初学者学习路线"
    );
    expect(wrapper.get("[data-action='view-learning-record']").text()).toContain(
      "学习档案"
    );
    expect(
      wrapper.get("[data-action='view-learning-record']").attributes("href")
    ).toBe("/learn/record?courseId=course-1");
    expect(wrapper.findAll("[data-chapter-card]").map((node) => node.text()))
      .toEqual([
        expect.stringContaining("进程管理"),
        expect.stringContaining("内存管理")
      ]);
    expect(wrapper.text()).not.toContain("408 学习入口");
    expect(wrapper.find("[data-path-entry='final_review']").exists()).toBe(false);
  });

  it("presents the beginner entry as a full-course route with eight chapters", async () => {
    stubHomeApis([fullCourseOverview]);

    const wrapper = await mountWithRouter(LearningHome, "/learn");
    await flushPromises();

    expect(wrapper.get("#learning-home-title").text()).toBe("学习首页");
    expect(
      wrapper.get("#chapter-summary-title-course-1").text()
    ).toBe("课程章节概览 8 章");
    expect(wrapper.findAll("[data-chapter-card]")).toHaveLength(8);
  });

  it("keeps each course title, version and route entry bound to that course", async () => {
    const secondCourse: LearningOverview = {
      ...overviewFixture,
      course_id: "course-2",
      course_code: "OS-SECOND",
      course_title: "操作系统进阶",
      content_version_id: "version-2",
      content_version_label: "test-v2",
      continue_target: null,
      chapters: [
        {
          chapter_order: 2,
          chapter: "内存管理",
          stage_source_ids: ["STG-02-1"],
          knowledge_point_count: 1
        }
      ]
    };
    stubHomeApis([overviewFixture, secondCourse]);

    const wrapper = await mountWithRouter(LearningHome, "/learn");
    await flushPromises();

    const courseCards = wrapper.findAll("[data-course-id]");
    expect(courseCards).toHaveLength(2);
    expect(courseCards[0].text()).toContain("test-v1");
    expect(courseCards[1].text()).toContain("操作系统进阶");
    expect(courseCards[1].text()).toContain("test-v2");
    expect(
      courseCards[0].get("[data-path-entry='beginner']").attributes("href")
    ).toBe("/learn/beginner?courseId=course-1");
    expect(
      courseCards[1].get("[data-path-entry='beginner']").attributes("href")
    ).toBe("/learn/beginner?courseId=course-2");
    expect(wrapper.findAll("[id^='chapter-summary-title-']")).toHaveLength(2);
  });

  it("labels exact-version owner access as a preview, not a publication", async () => {
    stubHomeApis([{ ...overviewFixture, access_mode: "preview" }]);

    const wrapper = await mountWithRouter(LearningHome, "/learn");
    await flushPromises();

    expect(wrapper.get("[data-access-mode='preview']").text()).toContain(
      "在线审核 · 只读"
    );
    expect(wrapper.text()).toContain("不会把课程开放给普通学生");
  });

  it("shows the final-review card only when the backend advertises it", async () => {
    stubHomeApis([
      {
        ...overviewFixture,
        available_paths: ["beginner", "final_review"]
      }
    ]);

    const wrapper = await mountWithRouter(LearningHome, "/learn");
    await flushPromises();

    const entry = wrapper.get("[data-path-entry='final_review']");
    expect(entry.text()).toContain("期末复习");
    expect(entry.attributes("href")).toBe("/learn/final?courseId=course-1");
  });

  it("shows the 408 card only when the backend advertises it", async () => {
    stubHomeApis([
      {
        ...overviewFixture,
        available_paths: ["beginner", "exam_408"]
      }
    ]);

    const wrapper = await mountWithRouter(LearningHome, "/learn");
    await flushPromises();

    const entry = wrapper.get("[data-path-entry='exam_408']");
    expect(entry.text()).toContain("408 考研路径");
    expect(entry.attributes("href")).toBe("/learn/408?courseId=course-1");
  });

  it("explains when no published learning content is available", async () => {
    stubHomeApis([]);

    const wrapper = await mountWithRouter(LearningHome, "/learn");
    await flushPromises();

    expect(wrapper.text()).toContain("当前没有可学习的已发布课程");
  });

  it("turns a forbidden response into an actionable permission message", async () => {
    stubHomeApis(errorJson(403, "course_scope_forbidden"));

    const wrapper = await mountWithRouter(LearningHome, "/learn");
    await flushPromises();

    expect(wrapper.text()).toContain("你暂时没有这门课程的访问权限");
  });

  it("offers a real retry after a temporary loading failure", async () => {
    const fetchMock = stubHomeApis(new Error("network_down"));

    const wrapper = await mountWithRouter(LearningHome, "/learn");
    await flushPromises();
    expect(wrapper.text()).toContain("暂时无法读取学习路线");

    fetchMock.mockImplementation((input) => {
      const url = String(input);
      if (url.includes("/learning/review-schedules")) {
        return Promise.resolve(okJson(emptyDueReviews()));
      }
      if (url.includes("/learning/recheck-assignments")) {
        return Promise.resolve(okJson([]));
      }
      return Promise.resolve(okJson([overviewFixture]));
    });
    await wrapper.get("[data-action='retry-overview']").trigger("click");
    await flushPromises();

    expect(wrapper.text()).toContain("初学者学习路线");
  });

  it("shows due reviews and assigned rechecks across enrolled courses", async () => {
    const fetchMock = vi.fn<typeof fetch>().mockImplementation((input) => {
      const url = String(input);
      if (url.endsWith("/api/v1/learning/review-schedules")) {
        return Promise.resolve(
          okJson({
            items: [
              {
                course_id: "course-1",
                course_title: "操作系统",
                content_version_label: "test-v1",
                content_version_is_current: true,
                knowledge_point_source_id: "KP-01-001",
                title: "复习进程状态",
                due_at: "2026-08-16T00:00:00Z",
                interval_days: 1,
                target_url:
                  "/learn/points/KP-01-001?courseId=course-1&stageId=STG-01-1",
                unavailable_reason_code: null
              },
              {
                course_id: "course-2",
                course_title: "操作系统进阶",
                content_version_label: "test-v1",
                content_version_is_current: true,
                knowledge_point_source_id: "KP-01-001",
                title: "复习进程状态",
                due_at: "2026-08-16T00:00:00Z",
                interval_days: 3,
                target_url:
                  "/learn/points/KP-01-001?courseId=course-2&stageId=STG-01-1",
                unavailable_reason_code: null
              }
            ],
            algorithm_version: "review-ladder-v1"
          })
        );
      }
      if (url.endsWith("/api/v1/learning/recheck-assignments")) {
        return Promise.resolve(
          okJson([
            {
              course_id: "course-2",
              course_title: "操作系统进阶",
              content_version_label: "test-v2",
              knowledge_point_name: "进程状态",
              due_at: "2026-08-23T04:00:00Z",
              status: "assigned",
              target_url:
                "/learn/points/KP-01-001?courseId=course-2&stageId=STG-01-1",
              cancellation_reason_code: null
            }
          ])
        );
      }
      return Promise.resolve(okJson([overviewFixture]));
    });
    vi.stubGlobal("fetch", fetchMock);

    const wrapper = await mountWithRouter(LearningHome, "/learn");
    await flushPromises();

    const reviews = wrapper.get("[data-home-due-reviews]");
    expect((reviews.element as HTMLDetailsElement).open).toBe(false);
    expect(reviews.get("summary").text()).toContain("2 项");
    expect(reviews.text()).toContain("操作系统进阶");
    expect(wrapper.get("[data-home-due-reviews]").text()).toContain("复习进程状态");
    expect(wrapper.get("[data-home-due-review='course-2']").attributes("href")).toBe(
      "/learn/points/KP-01-001?courseId=course-2&stageId=STG-01-1"
    );
    expect(wrapper.get("[data-home-rechecks]").text()).toContain("进程状态");
    expect(wrapper.get("[data-home-recheck]").attributes("href")).toBe(
      "/learn/points/KP-01-001?courseId=course-2&stageId=STG-01-1"
    );
  });

  it("does not silently present a network error as an empty task list",async()=>{
    const fetchMock = vi.fn<typeof fetch>(async input=>{
      if (String(input).includes("/learning/overview")) return okJson([overviewFixture]);
      if (String(input).includes("review-schedules")) return okJson(emptyDueReviews());
      return errorJson(503,"unavailable");
    });
    vi.stubGlobal("fetch",fetchMock);
    const w=await mountWithRouter(LearningHome,"/learn");
    await flushPromises();
    expect(w.get("[role=status]").text()).toContain("老师布置的复习暂时无法读取");
    expect(w.find("[data-path-entry=beginner]").exists()).toBe(true);
    w.unmount();
  });
  it("keeps due reviews visible when the course overview request fails", async () => {
    const fetchMock = vi.fn<typeof fetch>().mockImplementation((input) => {
      const url = String(input);
      if (url.includes("/learning/overview")) {
        return Promise.resolve(errorJson(403, "course_scope_forbidden"));
      }
      if (url.endsWith("/api/v1/learning/review-schedules")) {
        return Promise.resolve(
          okJson({
            items: [
              {
                course_id: "course-2",
                course_title: "操作系统进阶",
                content_version_label: "test-v1",
                content_version_is_current: true,
                knowledge_point_source_id: "KP-01-001",
                title: "复习进程状态",
                due_at: "2026-08-16T00:00:00Z",
                interval_days: 3,
                target_url:
                  "/learn/points/KP-01-001?courseId=course-2&stageId=STG-01-1",
                unavailable_reason_code: null
              }
            ],
            algorithm_version: "review-ladder-v1"
          })
        );
      }
      return Promise.resolve(okJson([]));
    });
    vi.stubGlobal("fetch", fetchMock);

    const wrapper = await mountWithRouter(LearningHome, "/learn");
    await flushPromises();

    expect(wrapper.text()).toContain("你暂时没有这门课程的访问权限");
    expect(wrapper.get("[data-home-due-reviews]").text()).toContain("复习进程状态");
  });

  it("shows stale due reviews without linking into the current version", async () => {
    const fetchMock = vi.fn<typeof fetch>().mockImplementation((input) => {
      const url = String(input);
      if (url.endsWith("/api/v1/learning/review-schedules")) {
        return Promise.resolve(
          okJson({
            items: [
              {
                course_id: "course-1",
                course_title: "操作系统",
                content_version_label: "test-v1",
                content_version_is_current: false,
                knowledge_point_source_id: "KP-01-001",
                title: "复习进程状态",
                due_at: "2026-08-16T00:00:00Z",
                interval_days: 1,
                target_url: null,
                unavailable_reason_code: "target_version_not_current"
              }
            ],
            algorithm_version: "review-ladder-v1"
          })
        );
      }
      if (url.includes("/learning/recheck-assignments")) {
        return Promise.resolve(okJson([]));
      }
      return Promise.resolve(okJson([overviewFixture]));
    });
    vi.stubGlobal("fetch", fetchMock);

    const wrapper = await mountWithRouter(LearningHome, "/learn");
    await flushPromises();

    expect(wrapper.find("[data-home-due-reviews]").exists()).toBe(false);
    expect(wrapper.get("[data-review-archive]").attributes("open")).toBeUndefined();
    expect(wrapper.get("[data-home-stale-due-review]").text()).toContain(
      "课程已更新"
    );
    expect(wrapper.find("[data-home-due-review]").exists()).toBe(false);
    expect(wrapper.get("[data-home-stale-due-review]").element.tagName).toBe(
      "ARTICLE"
    );
  });
});
