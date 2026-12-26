import { flushPromises } from "@vue/test-utils";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { Exam408, LearningOverview } from "../api";
import { courseFixture, okJson } from "../test/fixtures";
import { mountWithRouter } from "../test/mountWithRouter";
import Exam408Workspace from "./Exam408Workspace.vue";

const overview: LearningOverview = {
  ...courseFixture,
  available_paths: ["beginner", "exam_408"]
};

const exam408: Exam408 = {
  course_id: "course-1",
  course_title: "操作系统",
  content_version_id: "content-version-1",
  content_version_label: "v1.9",
  access_mode: "public",
  prompt_family: "exam-408-isolated-v1",
  algorithm_version: "exam-408-v1",
  stages: [
    {
      source_id: "STG-01-1",
      stage_order: 1,
      chapter_order: 1,
      chapter: "进程管理",
      section_title: "2.1 进程与线程",
      objective: "408 进程范围",
      question_count: 1,
      points: [
        {
          source_id: "KP-01-001",
          name: "进程的定义",
          target_url:
            "/learn/points/KP-01-001?courseId=course-1&stageId=STG-01-1&pathType=exam_408"
        }
      ]
    }
  ]
};

const fullCourseModules = [
  ["OS408-OV", "操作系统概述与程序运行环境", 5],
  ["OS408-PT", "进程、线程与进程通信", 6],
  ["OS408-SC", "CPU调度与上下文切换", 4],
  ["OS408-SD", "同步、互斥与死锁", 7],
  ["OS408-MM", "内存管理与虚拟内存", 6],
  ["OS408-FS", "文件与文件系统", 6],
  ["OS408-IO", "输入输出与设备管理", 5],
  ["OS408-ST", "外存管理与跨层综合应用", 3]
] as const;

const fullCourseStages: Exam408["stages"] = fullCourseModules.flatMap(
  ([moduleId, chapter, lessonCount], moduleIndex) =>
    Array.from({ length: lessonCount }, (_, lessonIndex) => {
      const lessonNumber = String(lessonIndex + 1).padStart(2, "0");
      const globalOrder =
        fullCourseModules
          .slice(0, moduleIndex)
          .reduce((total, item) => total + item[2], 0) +
        lessonIndex +
        1;
      return {
        source_id: `${moduleId}-STG-L${lessonNumber}`,
        stage_order: globalOrder,
        chapter_order: moduleIndex + 1,
        chapter,
        section_title: `${moduleId}-L${lessonNumber} 原创课程`,
        objective: `完成 ${chapter} 第 ${lessonIndex + 1} 课`,
        question_count: 4,
        points: [
          {
            source_id: `${moduleId}-KP-${lessonNumber}`,
            name: `${chapter}知识点${lessonIndex + 1}`,
            target_url:
              `/learn/points/${moduleId}-KP-${lessonNumber}` +
              `?courseId=course-1&stageId=${moduleId}-STG-L${lessonNumber}` +
              "&pathType=exam_408"
          }
        ]
      };
    })
);

describe("Exam408Workspace", () => {
  it.each([
    { endpoint: "overview", failure: 429 },
    { endpoint: "exam", failure: 503 },
    { endpoint: "overview", failure: "network" }
  ])("retries a temporary $endpoint $failure failure in the same course", async ({ endpoint, failure }) => {
    let failed = false;
    const fetchMock = vi.fn<typeof fetch>(async input => {
      const isOverview = String(input).includes("/learning/overview");
      if (!failed && isOverview === (endpoint === "overview")) {
        failed = true;
        if (failure === "network") throw new TypeError("temporary offline");
        return new Response(JSON.stringify({ detail: { code: "temporary_failure" } }), {
          status: Number(failure), headers: { "Content-Type": "application/json" }
        });
      }
      return okJson(isOverview ? [overview] : exam408);
    });
    vi.stubGlobal("fetch", fetchMock);
    const wrapper = await mountWithRouter(Exam408Workspace, "/learn/408?courseId=course-1");
    await flushPromises();
    expect(wrapper.get("[role='alert']").text()).toContain("暂时无法读取");
    const beforeRetry = fetchMock.mock.calls.length;
    await wrapper.get("[data-action='retry-exam-408']").trigger("click");
    await flushPromises();
    expect(fetchMock.mock.calls.length).toBe(beforeRetry + 2);
    expect(wrapper.find("[role='alert']").exists()).toBe(false);
    expect(wrapper.get("[data-prompt-family]").attributes("data-prompt-family")).toBe("exam-408-isolated-v1");
    expect(wrapper.get("[data-exam-408-stage]").text()).toContain("进程的定义");
    expect(wrapper.vm.$route.fullPath).toBe("/learn/408?courseId=course-1");
    expect(fetchMock.mock.calls.every(([input, init]) =>
      !String(input).includes("final-review") && (!init?.method || init.method === "GET")
    )).toBe(true);
    expect(wrapper.emitted("startTest")).toBeUndefined();
  });

  it("allows another retry after failure and ignores duplicate clicks while a retry is pending", async () => {
    let overviewRequests = 0;
    let releaseRetry: ((value: Response) => void) | undefined;
    const retryResponse = new Promise<Response>(resolve => { releaseRetry = resolve; });
    const fetchMock = vi.fn<typeof fetch>(input => {
      if (!String(input).includes("/learning/overview")) return Promise.resolve(okJson(exam408));
      overviewRequests += 1;
      if (overviewRequests === 1) return Promise.resolve(new Response("{}", { status: 429 }));
      if (overviewRequests === 2) return retryResponse;
      return Promise.resolve(okJson([overview]));
    });
    vi.stubGlobal("fetch", fetchMock);
    const wrapper = await mountWithRouter(Exam408Workspace, "/learn/408?courseId=course-1");
    await flushPromises();
    const retry = wrapper.get("[data-action='retry-exam-408']");
    await Promise.all([retry.trigger("click"), retry.trigger("click")]);
    expect(overviewRequests).toBe(2);
    expect(wrapper.text()).toContain("正在读取 408 路径");
    expect(wrapper.find("[data-exam-408-stage]").exists()).toBe(false);
    releaseRetry?.(new Response("{}", { status: 503 }));
    await flushPromises();
    expect(overviewRequests).toBe(2);
    await wrapper.get("[data-action='retry-exam-408']").trigger("click");
    await flushPromises();
    expect(overviewRequests).toBe(3);
    expect(wrapper.find("[role='alert']").exists()).toBe(false);
    expect(wrapper.get("[data-exam-408-stage]").text()).toContain("进程的定义");
  });

  it.each([401, 403, 409])("keeps a status%s denial closed when retrying", async status => {
    const fetchMock = vi.fn<typeof fetch>(async input =>
      String(input).includes("/learning/overview") ? okJson([overview]) : new Response(
        JSON.stringify({ detail: { code: status === 409 ? "exam_408_content_binding_unavailable" : "access_denied" } }),
        { status, headers: { "Content-Type": "application/json" } }
      )
    );
    vi.stubGlobal("fetch", fetchMock);
    const wrapper = await mountWithRouter(Exam408Workspace, "/learn/408?courseId=course-1");
    await flushPromises();
    await wrapper.get("[data-action='retry-exam-408']").trigger("click");
    await flushPromises();
    expect(wrapper.find("[role='alert']").exists()).toBe(true);
    expect(wrapper.find("[data-exam-408-stage]").exists()).toBe(false);
    expect(wrapper.find("[data-action='start-exam-408-stage-test']").exists()).toBe(false);
    expect(wrapper.emitted("startTest")).toBeUndefined();
    expect(fetchMock.mock.calls).toHaveLength(4);
    expect(fetchMock.mock.calls.some(([input]) => String(input).includes("final-review"))).toBe(false);
  });

  it("loads a newly selected course while an old course retry is pending", async () => {
    const secondOverview: LearningOverview = { ...overview, course_id: "course-2", course_title: "操作系统 B" };
    const secondExam: Exam408 = { ...exam408, course_id: "course-2", course_title: "新课程408", content_version_id: "new-version" };
    let overviewRequests = 0;
    let releaseOldRetry: ((value: Response) => void) | undefined;
    const oldRetry = new Promise<Response>(resolve => { releaseOldRetry = resolve; });
    const fetchMock = vi.fn<typeof fetch>(input => {
      if (String(input).includes("/learning/overview")) {
        overviewRequests += 1;
        if (overviewRequests === 1) return Promise.resolve(new Response("{}", { status: 503 }));
        if (overviewRequests === 2) return oldRetry;
        return Promise.resolve(okJson([overview, secondOverview]));
      }
      return Promise.resolve(okJson(secondExam));
    });
    vi.stubGlobal("fetch", fetchMock);
    const wrapper = await mountWithRouter(Exam408Workspace, "/learn/408?courseId=course-1");
    await flushPromises();
    await wrapper.get("[data-action='retry-exam-408']").trigger("click");
    await wrapper.vm.$router.push("/learn/408?courseId=course-2");
    await flushPromises();
    expect(wrapper.text()).toContain("新课程408");
    releaseOldRetry?.(okJson([overview, secondOverview]));
    await flushPromises();
    expect(wrapper.text()).toContain("新课程408");
    expect(wrapper.vm.$route.query.courseId).toBe("course-2");
    expect(fetchMock.mock.calls.filter(([input]) => String(input).includes("/learning/exam-408")))
      .toHaveLength(1);
    expect(fetchMock.mock.calls.some(([input]) => String(input).includes("course_id=course-1"))).toBe(false);
  });

  it("never counts external source links as locally available true questions", async () => {
    vi.stubGlobal("fetch", vi.fn<typeof fetch>(async input =>
      String(input).includes("/learning/overview") ? okJson([overview]) : okJson({ ...exam408, past_exam_index: [{
        year: 2026, source_url: "https://csgraduates.com/study_methods/408quiz/2026/", available_count: 0,
        questions: [{ number: 45, question_type: "comprehensive", source_url: "https://csgraduates.com/study_methods/408quiz/2026/#45", source_id: null, learning_url: null }]
      }, {
        year: 2019, source_url: "https://csgraduates.com/study_methods/408quiz/2019/", available_count: 1,
        questions: [{ number: 23, question_type: "single_choice", source_url: "https://csgraduates.com/study_methods/408quiz/2019/#23", source_id: "TRUE-2019-23", learning_url: exam408.stages[0]!.points[0]!.target_url }]
      }] })
    ));
    const wrapper = await mountWithRouter(Exam408Workspace, "/learn/408?courseId=course-1");
    await flushPromises();
    expect(wrapper.get("[data-exam-coverage]").text()).toBe("本站已收录 1 / 2 题");
    expect(wrapper.get(".exam408-exam-index").text()).toContain("综合题 · 待补齐");
    expect(wrapper.get(".exam408-exam-index a").attributes("target")).toBe("_blank");
    expect(wrapper.get(".exam408-exam-index a").attributes("href")).toContain("#45");
    expect(wrapper.get(".exam408-chapter-list").element.compareDocumentPosition(wrapper.get(".exam408-year-library").element) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    await wrapper.findAll(".exam408-year-picker button")[1]!.trigger("click");
    expect(wrapper.get(".exam408-exam-index").text()).toContain("本站已收录");
    expect(wrapper.find(".exam408-exam-index a[href^='/learn/points/']").exists()).toBe(true);
  });
  it("filters actual server-provided lessons and restores the full catalog", async () => {
    vi.stubGlobal("fetch", vi.fn<typeof fetch>(async input =>
      String(input).includes("/learning/overview") ? okJson([overview]) : okJson({ ...exam408, stages: fullCourseStages })
    ));
    const wrapper = await mountWithRouter(Exam408Workspace, "/learn/408?courseId=course-1");
    await flushPromises();
    await wrapper.get("#exam408-course-search").setValue("CPU调度");
    expect(wrapper.findAll("[data-exam-408-chapter]")[2]!.attributes("open")).toBeDefined();
    expect(wrapper.get(".exam408-course-search").text()).toContain("找到 4 课");
    expect(wrapper.findAll("[data-exam-408-stage]").filter(item => item.attributes("style") !== "display: none;")).toHaveLength(4);
    await wrapper.get("#exam408-course-search").setValue("不存在的主题");
    expect(wrapper.get(".exam408-course-search").text()).toContain("找到 0 课");
    await wrapper.get(".exam408-course-search button").trigger("click");
    expect(wrapper.findAll("[data-exam-408-stage]").filter(item => item.attributes("style") !== "display: none;")).toHaveLength(42);
  });
  it("reopens a manually collapsed first module when search matches its lessons", async () => {
    vi.stubGlobal("fetch", vi.fn<typeof fetch>(async input =>
      String(input).includes("/learning/overview") ? okJson([overview]) : okJson({ ...exam408, stages: fullCourseStages })
    ));
    const wrapper = await mountWithRouter(Exam408Workspace, "/learn/408?courseId=course-1");
    await flushPromises();
    const first = wrapper.findAll("[data-exam-408-chapter]")[0]!;
    (first.element as HTMLDetailsElement).open = false;
    await first.trigger("toggle");
    expect(first.attributes("open")).toBeUndefined();
    await wrapper.get("#exam408-course-search").setValue("操作系统概述");
    expect(first.attributes("open")).toBeDefined();
  });
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("renders the isolated 408 path instead of a final-review shell", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn<typeof fetch>(async (input) => {
        const url = String(input);
        if (url.includes("/learning/overview")) return okJson([overview]);
        if (url.includes("/learning/exam-408")) return okJson(exam408);
        if (url.includes("/learning/final-review")) {
          throw new Error("must not reuse final-review");
        }
        throw new Error(url);
      })
    );

    const wrapper = await mountWithRouter(
      Exam408Workspace,
      "/learn/408?courseId=course-1"
    );
    await flushPromises();

    expect(wrapper.get("[data-path='exam_408']").text()).toContain("408 考研路径");
    expect(wrapper.get("[data-prompt-family]").attributes("data-prompt-family")).toBe("exam-408-isolated-v1");
    expect(wrapper.get("a[data-exam-408-point][href*='pathType=exam_408']").text()).toContain(
      "进程的定义"
    );
    expect(wrapper.text()).not.toContain("期末复习");
  });

  it("opens the stage test flow with the exact published original path context", async () => {
    const originalExam = {
      ...exam408,
      content_version_id: "original-process-thread-version",
      course_path_binding_id: "exam-binding-a1",
      content_version_label: "原创进程与线程 v1"
    };
    vi.stubGlobal(
      "fetch",
      vi.fn<typeof fetch>(async (input) =>
        String(input).includes("/learning/overview")
          ? okJson([overview])
          : okJson(originalExam)
      )
    );
    const wrapper = await mountWithRouter(
      Exam408Workspace,
      "/learn/408?courseId=course-1"
    );
    await flushPromises();

    await wrapper
      .get("[data-action='start-exam-408-stage-test']")
      .trigger("click");

    const event = wrapper.emitted("startTest")?.[0];
    expect(event?.[0]).toEqual(
      expect.objectContaining({
        course_id: "course-1",
        content_version_id: "original-process-thread-version",
        content_version_label: "原创进程与线程 v1"
      })
    );
    expect(event?.[1]).toEqual(
      expect.objectContaining({
        source_id: "STG-01-1",
        pathType: "exam_408",
        firstPointSourceId: "KP-01-001",
        coursePathBindingId: "exam-binding-a1"
      })
    );
  });

  it("labels online teacher review and removes every stage-test launch", async () => {
    const reviewExam: Exam408 = {
      ...exam408,
      content_version_id: "original-process-thread-review",
      content_version_label: "原创进程与线程 · 老师审核稿",
      access_mode: "teacher_review_online"
    };
    vi.stubGlobal(
      "fetch",
      vi.fn<typeof fetch>(async (input) =>
        String(input).includes("/learning/overview")
          ? okJson([overview])
          : okJson(reviewExam)
      )
    );

    const wrapper = await mountWithRouter(
      Exam408Workspace,
      "/learn/408?courseId=course-1"
    );
    await flushPromises();

    expect(wrapper.get("[data-review-mode='teacher_review_online']").text())
      .toContain("线上审核版");
    expect(wrapper.text()).toContain("只读");
    expect(
      wrapper.find("[data-action='start-exam-408-stage-test']").exists()
    ).toBe(false);
    expect(wrapper.emitted("startTest")).toBeUndefined();
  });

  it("keeps the 408 route usable when review is pending", async () => {
    const pendingCourse: LearningOverview = {
      ...overview,
      teacher_review_status: "pending",
      exam_408_teacher_review_status: "pending"
    };
    vi.stubGlobal(
      "fetch",
      vi.fn<typeof fetch>(async (input) =>
        String(input).includes("/learning/overview")
          ? okJson([pendingCourse])
          : okJson(exam408)
      )
    );

    const wrapper = await mountWithRouter(
      Exam408Workspace,
      "/learn/408?courseId=course-1"
    );
    await flushPromises();

    expect(wrapper.find("[data-teacher-review-status]").exists()).toBe(false);
    expect(wrapper.text()).not.toContain("教师待审");
    expect(wrapper.find("[data-exam-408-stage]").exists()).toBe(true);
  });

  it("presents the approved eight-module 42-lesson candidate instead of a single-chapter banner", async () => {
    const fullReviewExam: Exam408 = {
      ...exam408,
      content_version_id: "original-full-course-review",
      content_version_label: "原创408操作系统全课程 · 老师审核稿",
      access_mode: "teacher_review_online",
      stages: fullCourseStages
    };
    vi.stubGlobal(
      "fetch",
      vi.fn<typeof fetch>(async (input) =>
        String(input).includes("/learning/overview")
          ? okJson([overview])
          : okJson(fullReviewExam)
      )
    );

    const wrapper = await mountWithRouter(
      Exam408Workspace,
      "/learn/408?courseId=course-1"
    );
    await flushPromises();

    expect(wrapper.findAll("[data-exam-408-chapter]")).toHaveLength(8);
    expect(wrapper.findAll("[data-exam-408-stage]")).toHaveLength(42);
    expect(wrapper.get("[data-exam-408-course-summary]").text()).toContain(
      "8 个模块"
    );
    expect(wrapper.get("[data-exam-408-course-summary]").text()).toContain(
      "42 课"
    );
    expect(wrapper.findAll("[data-exam-408-module-jump]")).toHaveLength(8);
    const modules = wrapper.findAll("[data-exam-408-chapter]");
    expect(modules.every(module => module.element instanceof HTMLDetailsElement)).toBe(true);
    expect(modules.map(module => (module.element as HTMLDetailsElement).open)).toEqual([true, false, false, false, false, false, false, false]);
    expect(wrapper.get("[data-review-mode='teacher_review_online']").text())
      .toContain("审核发布前学生不可见");
    expect(wrapper.text()).not.toContain("“进程与线程”原创试点");
  });

  it("jumps to a module without reloading the full course", async () => {
    const fullReviewExam: Exam408 = {
      ...exam408,
      access_mode: "teacher_review_online",
      stages: fullCourseStages
    };
    const fetchMock = vi.fn<typeof fetch>(async (input) =>
      String(input).includes("/learning/overview")
        ? okJson([overview])
        : okJson(fullReviewExam)
    );
    vi.stubGlobal("fetch", fetchMock);
    const scrollIntoView = vi.fn();
    const originalScrollIntoView = HTMLElement.prototype.scrollIntoView;
    Object.defineProperty(HTMLElement.prototype, "scrollIntoView", {
      configurable: true,
      value: scrollIntoView
    });

    try {
      const wrapper = await mountWithRouter(
        Exam408Workspace,
        "/learn/408?courseId=course-1"
      );
      await flushPromises();
      expect(fetchMock).toHaveBeenCalledTimes(2);

      await wrapper
        .findAll("[data-exam-408-module-jump]")
        .at(-1)
        ?.trigger("click");
      await flushPromises();

      expect(wrapper.vm.$route.hash).toBe("#exam-408-chapter-7");
      expect(wrapper.get("#exam-408-chapter-7").attributes("open")).toBeDefined();
      expect(fetchMock).toHaveBeenCalledTimes(2);
      expect(scrollIntoView).toHaveBeenCalledWith({ block: "start" });
      expect(
        wrapper.findAll("[data-exam-408-chapter]").at(-1)?.attributes("id")
      ).toBe("exam-408-chapter-7");

      await wrapper.get("#exam408-course-search").setValue("CPU调度");
      await wrapper.findAll("[data-exam-408-module-jump]").at(-1)?.trigger("click");
      await flushPromises();
      expect(wrapper.vm.$route.hash).toBe("#exam-408-chapter-7");
      expect(wrapper.get("#exam408-course-search").element).toHaveProperty("value", "");
      expect(wrapper.get("#exam-408-chapter-7").attributes("open")).toBeDefined();
      expect(fetchMock).toHaveBeenCalledTimes(2);

      await wrapper.vm.$router.replace(
        "/learn/408?courseId=course-1"
      );
      await flushPromises();
      scrollIntoView.mockClear();
      await wrapper
        .findAll("[data-exam-408-module-jump]")
        .at(-2)
        ?.trigger("keydown.enter");
      await flushPromises();

      expect(wrapper.vm.$route.hash).toBe("#exam-408-chapter-6");
      expect(fetchMock).toHaveBeenCalledTimes(2);
      expect(scrollIntoView).toHaveBeenCalledWith({ block: "start" });
    } finally {
      if (originalScrollIntoView) {
        Object.defineProperty(HTMLElement.prototype, "scrollIntoView", {
          configurable: true,
          value: originalScrollIntoView
        });
      } else {
        Reflect.deleteProperty(HTMLElement.prototype, "scrollIntoView");
      }
    }
  });

  it("fails closed instead of falling back when the original binding is unavailable", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn<typeof fetch>(async (input) => {
        if (String(input).includes("/learning/overview")) {
          return okJson([overview]);
        }
        return new Response(
          JSON.stringify({
            detail: { code: "exam_408_content_binding_unavailable" }
          }),
          { status: 409, headers: { "Content-Type": "application/json" } }
        );
      })
    );

    const wrapper = await mountWithRouter(
      Exam408Workspace,
      "/learn/408?courseId=course-1"
    );
    await flushPromises();

    expect(wrapper.get("[role='alert']").text()).toContain(
      "不会回退到旧版本"
    );
    expect(wrapper.find("[data-exam-408-stage]").exists()).toBe(false);
  });

  it("rejects an unknown course id instead of opening another course", async () => {
    const fetchMock = vi.fn<typeof fetch>(async (input) => {
      if (String(input).includes("/learning/overview")) return okJson([overview]);
      throw new Error("exam endpoint must not be called for an unknown course");
    });
    vi.stubGlobal("fetch", fetchMock);

    const wrapper = await mountWithRouter(
      Exam408Workspace,
      "/learn/408?courseId=unknown-course"
    );
    await flushPromises();

    expect(wrapper.get("[role='alert']").text()).toContain(
      "课程地址已经失效"
    );
    expect(wrapper.find("[data-exam-408-stage]").exists()).toBe(false);
    expect(
      fetchMock.mock.calls.some(([input]) =>
        String(input).includes("/learning/exam-408")
      )
    ).toBe(false);
  });

  it("abandons a stale exam-408 response that resolves after a newer navigation", async () => {
    const secondOverview: LearningOverview = {
      ...courseFixture,
      course_id: "course-2",
      course_title: "操作系统 B",
      available_paths: ["beginner", "exam_408"]
    };
    const staleExam408: Exam408 = {
      ...exam408,
      course_id: "course-1",
      course_title: "旧 408 课程",
      stages: [
        {
          source_id: "STG-01-1",
          stage_order: 1,
          chapter_order: 1,
          chapter: "旧章节",
          section_title: "1.1 旧小节",
          objective: "旧范围",
          question_count: 1,
          points: [
            {
              source_id: "KP-OLD",
              name: "旧知识点",
              target_url:
                "/learn/points/KP-OLD?courseId=course-1&stageId=STG-01-1&pathType=exam_408"
            }
          ]
        }
      ]
    };
    const newerExam408: Exam408 = {
      ...exam408,
      course_id: "course-2",
      course_title: "新 408 课程",
      stages: [
        {
          source_id: "STG-01-1",
          stage_order: 1,
          chapter_order: 1,
          chapter: "新章节",
          section_title: "1.1 新小节",
          objective: "新范围",
          question_count: 1,
          points: [
            {
              source_id: "KP-NEW",
              name: "新知识点",
              target_url:
                "/learn/points/KP-NEW?courseId=course-2&stageId=STG-01-1&pathType=exam_408"
            }
          ]
        }
      ]
    };
    let resolveStale: ((r: Response) => void) | undefined;
    const staleResponse = new Promise<Response>((resolve) => {
      resolveStale = resolve;
    });
    const fetchMock = vi.fn<typeof fetch>((input) => {
      const url = String(input);
      if (url.includes("/learning/overview")) {
        return Promise.resolve(okJson([overview, secondOverview]));
      }
      if (url.includes("course_id=course-1")) {
        return staleResponse;
      }
      if (url.includes("course_id=course-2")) {
        return Promise.resolve(okJson(newerExam408));
      }
      return Promise.reject(new Error(`unexpected_request:${url}`));
    });
    vi.stubGlobal("fetch", fetchMock);

    const wrapper = await mountWithRouter(
      Exam408Workspace,
      "/learn/408?courseId=course-1"
    );
    await flushPromises();

    await wrapper.vm.$router.push("/learn/408?courseId=course-2");
    await flushPromises();
    expect(wrapper.text()).toContain("新 408 课程");
    expect(wrapper.text()).toContain("新章节");

    resolveStale?.(okJson(staleExam408));
    await flushPromises();

    // 旧课程 408 响应晚到，页面必须仍显示第二次加载的数据，而不是被覆盖
    expect(wrapper.text()).toContain("新 408 课程");
    expect(wrapper.text()).not.toContain("旧 408 课程");
    expect(wrapper.text()).not.toContain("旧章节");
  });

  it("groups stages by chapter and preserves stage and point order", async () => {
    const groupedExam: Exam408 = {
      ...exam408,
      stages: [
        {
          source_id: "WD408-STG-01-02",
          stage_order: 2,
          chapter_order: 1,
          chapter: "第 1 章 计算机系统概述",
          section_title: "1.2 操作系统的发展历程",
          objective: "理解发展脉络",
          question_count: 2,
          points: [
            {
              source_id: "WD408-KP-01-003",
              name: "分时操作系统",
              target_url: "/point-3"
            },
            {
              source_id: "WD408-KP-01-004",
              name: "实时操作系统",
              target_url: "/point-4"
            }
          ]
        },
        {
          source_id: "WD408-STG-02-01",
          stage_order: 3,
          chapter_order: 2,
          chapter: "第 2 章 进程与线程",
          section_title: "2.1 进程与线程",
          objective: "掌握进程基础",
          question_count: 3,
          points: [
            {
              source_id: "WD408-KP-02-001",
              name: "进程的概念和特征",
              target_url: "/point-5"
            }
          ]
        },
        {
          source_id: "WD408-STG-01-01",
          stage_order: 1,
          chapter_order: 1,
          chapter: "第 1 章 计算机系统概述",
          section_title: "1.1 操作系统的基本概念",
          objective: "掌握基本概念",
          question_count: 1,
          points: [
            {
              source_id: "WD408-KP-01-001",
              name: "操作系统的概念",
              target_url: "/point-1"
            },
            {
              source_id: "WD408-KP-01-002",
              name: "操作系统的特征",
              target_url: "/point-2"
            }
          ]
        }
      ]
    };
    vi.stubGlobal(
      "fetch",
      vi.fn<typeof fetch>(async (input) =>
        String(input).includes("/learning/overview")
          ? okJson([overview])
          : okJson(groupedExam)
      )
    );

    const wrapper = await mountWithRouter(
      Exam408Workspace,
      "/learn/408?courseId=course-1"
    );
    await flushPromises();

    const chapters = wrapper.findAll("[data-exam-408-chapter]");
    expect(chapters).toHaveLength(2);
    expect(chapters[0]?.text()).toContain("第 1 章 计算机系统概述");
    expect(chapters[1]?.text()).toContain("第 2 章 进程与线程");
    expect(
      wrapper.findAll("[data-exam-408-stage]").map((item) =>
        item.attributes("data-exam-408-stage")
      )
    ).toEqual([
      "WD408-STG-01-01",
      "WD408-STG-01-02",
      "WD408-STG-02-01"
    ]);
    expect(chapters[0]?.text()).toContain("1.1 操作系统的基本概念");
    expect(chapters[0]?.text()).toContain("1.2 操作系统的发展历程");
    expect(
      chapters[0]?.findAll("[data-exam-408-point]").map((item) => item.text())
    ).toEqual([
      expect.stringContaining("操作系统的概念"),
      expect.stringContaining("操作系统的特征"),
      expect.stringContaining("分时操作系统"),
      expect.stringContaining("实时操作系统")
    ]);
  });

  it("shows the source chapter order when a private preview exposes only chapter 5", async () => {
    const finalChapterOnly: Exam408 = {
      ...exam408,
      stages: [
        {
          ...exam408.stages[0]!,
          source_id: "WD408-STG-05-01",
          chapter_order: 5,
          chapter: "输入/输出管理",
          section_title: "5.1 I/O 管理概述"
        }
      ]
    };
    vi.stubGlobal(
      "fetch",
      vi.fn<typeof fetch>(async (input) =>
        String(input).includes("/learning/overview")
          ? okJson([overview])
          : okJson(finalChapterOnly)
      )
    );

    const wrapper = await mountWithRouter(
      Exam408Workspace,
      "/learn/408?courseId=course-1"
    );
    await flushPromises();

    const chapter = wrapper.get("[data-exam-408-chapter]");
    expect(chapter.text()).toContain("第 5 章");
    expect(chapter.text()).not.toContain("第 1 章");
  });
});
