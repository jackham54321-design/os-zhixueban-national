import { flushPromises } from "@vue/test-utils";
import { afterEach, describe, expect, it, vi } from "vitest";

import type {
  LearningOverview,
  LearningStageOverview,
  StageRoadmap
} from "../api";
import {
  courseFixture,
  okJson,
  stageFixture,
  stageRoadmapFixture
} from "../test/fixtures";
import { mountWithRouter } from "../test/mountWithRouter";
import BeginnerRoadmap from "./BeginnerRoadmap.vue";
import curriculum from "../../../scripts/beginner_full_path/data/curriculum.json";

const secondStage: LearningStageOverview = {
  ...stageFixture,
  source_id: "STG-01-2",
  stage_order: 2,
  objective: "掌握进程同步与通信"
};

const macroOverview: LearningOverview = {
  ...courseFixture,
  stages: [secondStage, stageFixture]
};

const attemptedStage: LearningStageOverview = {
  ...stageFixture,
  attempts_used: 1,
  latest_passed: false
};

const passedStage: LearningStageOverview = {
  ...stageFixture,
  attempts_used: 1,
  latest_passed: true,
  retests_remaining: 0
};

const exhaustedStage: LearningStageOverview = {
  ...stageFixture,
  attempts_used: 3,
  latest_passed: false,
  retests_remaining: 0
};

const stageRoadmap: StageRoadmap = {
  ...stageRoadmapFixture,
  ordered_source_ids: ["KP-01-001", "KP-01-002", "KP-01-003"],
  segments: [
    stageRoadmapFixture.segments[0],
    {
      key: "进程状态",
      title: "进程状态",
      points: [
        {
          source_id: "KP-01-003",
          name: "进程的三种基本状态",
          learning_unit: "进程状态",
          position: 3,
          learning_state: "not_started"
        }
      ]
    }
  ],
  edges: [
    {
      source_id: "formal:KP-01-001:KP-01-002",
      from_source_id: "KP-01-001",
      to_source_id: "KP-01-002",
      kind: "formal"
    },
    {
      source_id: "confusable:KP-01-001:KP-01-002",
      from_source_id: "KP-01-001",
      to_source_id: "KP-01-002",
      kind: "confusable"
    },
    {
      source_id: "recommended:KP-01-002:KP-01-003",
      from_source_id: "KP-01-002",
      to_source_id: "KP-01-003",
      kind: "recommended"
    }
  ]
};

function roadmapFetch(input: string | URL | Request): Promise<Response> {
  const url = String(input);
  if (url === "/api/v1/learning/overview") {
    return Promise.resolve(okJson([courseFixture]));
  }
  if (
    url ===
    "/api/v1/learning/stages/STG-01-1/roadmap?course_id=course-1"
  ) {
    return Promise.resolve(okJson(stageRoadmap));
  }
  return Promise.reject(new Error(`unexpected_request:${url}`));
}

describe("BeginnerRoadmap", () => {
  it("renders the plain process-control sequence as nine rows inside its one existing link", async () => {
    const titles = curriculum.lessons.filter(item=>item.stage_id==="STG-02-2").map(item=>item.title);
    const stage = {...secondStage, source_id:"STG-02-2", chapter_order:2, chapter:"进程、线程与同步互斥", objective:titles.join("、")};
    vi.stubGlobal("fetch",vi.fn<typeof fetch>().mockResolvedValue(okJson([{...courseFixture,stages:[stage]}])));
    const wrapper=await mountWithRouter(BeginnerRoadmap,"/learn/beginner?courseId=course-1");
    await flushPromises();
    const card=wrapper.get("[data-stage-card]");
    expect(card.findAll("li").map(item=>item.text())).toEqual(titles);
    expect(card.findAll("li")).toHaveLength(9);
    expect(card.attributes("href")).toContain("/learn/stages/STG-02-2?courseId=course-1");
    expect(card.get("li strong").text()).toBe("进程控制：");
    wrapper.unmount();
  });
  it("renders the real second section as three concise topics with its original target", async () => {
    const selected = curriculum.stages.find(item => item.stage_id === "STG-01-2")!;
    const names = new Map(curriculum.lessons.map(item => [item.anchor_id, item.title]));
    const objective = `学完 ${selected.lesson_anchor_ids.map(id => names.get(id)).join("、")}，能完成概念辨析、迁移与期末题。`;
    vi.stubGlobal("fetch", vi.fn<typeof fetch>().mockResolvedValue(okJson([
      { ...courseFixture, stages: [{ ...secondStage, objective }] }
    ])));
    const wrapper = await mountWithRouter(BeginnerRoadmap, "/learn/beginner?courseId=course-1");
    await flushPromises();
    const card = wrapper.get("[data-stage-card]");
    expect(card.findAll("li").map(item => item.text())).toEqual([
      "并发、共享、虚拟、异步", "系统调用", "用户态、内核态与特权指令"
    ]);
    expect(card.attributes("href")).toContain("/learn/stages/STG-01-2?courseId=course-1");
    expect(card.get("ul").attributes("aria-label")).toBeUndefined();
    expect(card.text()).not.toContain("能完成概念辨析");
  });
  it("launches a direct 408 roadmap using its own version and generation", async () => {
    vi.stubGlobal("fetch", vi.fn<typeof fetch>((input) => Promise.resolve(okJson(
      String(input).includes("/learning/overview") ? [courseFixture] : {
        ...stageRoadmap, content_version_id: "exam-version", course_path_binding_id: "exam-a1"
      }
    ))));
    const wrapper = await mountWithRouter(BeginnerRoadmap,
      "/learn/stages/STG-01-1?courseId=course-1&pathType=exam_408");
    await flushPromises();
    await wrapper.get("[data-action='start-test']").trigger("click");
    const event = wrapper.emitted("startTest")?.[0];
    expect(event?.[0]).toMatchObject({content_version_id: "exam-version"});
    expect(event?.[1]).toMatchObject({pathType: "exam_408", coursePathBindingId: "exam-a1"});
  });
  it("resumes an unfinished test without requiring any remaining retest", async () => {
    const unfinished = {...stageFixture, attempts_used: 1, latest_passed: null, retests_remaining: 0};
    vi.stubGlobal("fetch", vi.fn<typeof fetch>((input) => Promise.resolve(okJson(
      String(input).includes("/learning/overview")
        ? [{...courseFixture, stages: [unfinished]}]
        : {...stageRoadmap, stage: unfinished}
    ))));
    const wrapper = await mountWithRouter(BeginnerRoadmap,
      "/learn/stages/STG-01-1?courseId=course-1");
    await flushPromises();
    const button = wrapper.get("[data-action='start-test']");
    expect(button.text()).toBe("继续未完成的测试");
    expect(button.attributes("disabled")).toBeUndefined();
    await button.trigger("click");
    expect(wrapper.emitted("startTest")).toHaveLength(1);
  });
  it("lets a reviewer read the stage but never start a test", async () => {
    vi.stubGlobal("fetch", vi.fn<typeof fetch>().mockImplementation((input) =>
      Promise.resolve(okJson(String(input).includes("/overview")
        ? [{ ...courseFixture, access_mode: "preview", learning_access_mode: "teacher_review_online" }]
        : stageRoadmap))
    ));
    const wrapper = await mountWithRouter(BeginnerRoadmap, "/learn/stages/STG-01-1?courseId=course-1");
    await flushPromises();
    expect(wrapper.find("[data-action='enter-learning']").exists()).toBe(true);
    const button = wrapper.get("[data-action='start-test']");
    expect(button.attributes("disabled")).toBeDefined();
    await button.trigger("click");
    expect(wrapper.emitted("startTest")).toBeUndefined();
  });
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("orders the macro stage route instead of trusting response order", async () => {
    const fetchMock = vi
      .fn<typeof fetch>()
      .mockResolvedValue(okJson([macroOverview]));
    vi.stubGlobal("fetch", fetchMock);

    const wrapper = await mountWithRouter(
      BeginnerRoadmap,
      "/learn/beginner?courseId=course-1"
    );
    await flushPromises();

    expect(wrapper.findAll("[data-stage-card]").map((node) => node.text()))
      .toEqual([
        expect.stringContaining("掌握进程管理基础"),
        expect.stringContaining("掌握进程同步与通信")
      ]);
    expect(wrapper.get("#roadmap-title").text()).toBe("初学者完整课程路线");
    expect(wrapper.findAll("[data-beginner-chapter]")).toHaveLength(1);
    expect(wrapper.get("[data-beginner-chapter] summary").text()).toContain(
      "2 个小节"
    );
    expect(wrapper.get("[data-beginner-sections]").text()).toContain(
      "查看知识点"
    );
    expect(wrapper.text()).not.toContain("STG-01-1");
    expect(wrapper.text()).not.toContain(
      `${stageFixture.difficulty_level} · ${stageFixture.question_count}`
    );
    expect(wrapper.findAll("[data-macro-arrow]")).toHaveLength(1);
    expect(fetchMock.mock.calls.every(([, init]) => init?.method !== "POST"))
      .toBe(true);
  });

  it("keeps the beginner route usable when review is pending", async () => {
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(
      okJson([
        {
          ...macroOverview,
          teacher_review_status: "pending",
          exam_408_teacher_review_status: "approved"
        }
      ])
    );
    vi.stubGlobal("fetch", fetchMock);

    const wrapper = await mountWithRouter(
      BeginnerRoadmap,
      "/learn/beginner?courseId=course-1"
    );
    await flushPromises();

    expect(wrapper.text()).not.toContain("教师待审");
    expect(wrapper.find("[data-stage-card]").exists()).toBe(true);
  });

  it("renders one ordered point per row and separates learning from testing", async () => {
    const fetchMock = vi.fn<typeof fetch>(roadmapFetch);
    vi.stubGlobal("fetch", fetchMock);

    const wrapper = await mountWithRouter(
      BeginnerRoadmap,
      "/learn/stages/STG-01-1?courseId=course-1"
    );
    await flushPromises();

    expect(wrapper.findAll("[data-roadmap-point]").map((node) => node.text()))
      .toEqual([
        expect.stringContaining("进程的定义"),
        expect.stringContaining("进程的特征"),
        expect.stringContaining("进程的三种基本状态")
      ]);
    expect(wrapper.text()).not.toContain("KP-01-001");
    expect(wrapper.get("[data-edge-kind='formal']").text()).toContain("必须先学");
    expect(wrapper.get("[data-segment-arrow]").text()).toContain("建议接着学");
    expect(wrapper.get("[data-confusable]").text()).toContain(
      "进程的定义 ↔ 进程的特征"
    );
    expect(
      wrapper.get("[data-action='enter-learning']").attributes("href")
    ).toContain("/learn/points/KP-01-001");
    expect(wrapper.get("[data-action='start-test']").text()).toContain(
      "开始阶段测试"
    );

    await wrapper.get("[data-action='start-test']").trigger("click");

    expect(wrapper.emitted("startTest")).toHaveLength(1);
    expect(wrapper.emitted("startTest")?.[0]).toEqual([
      courseFixture,
      stageFixture
    ]);
    expect(fetchMock.mock.calls.every(([, init]) => init?.method !== "POST"))
      .toBe(true);
  });

  it("labels the current chapter section instead of leaking a legacy global stage number", async () => {
    const chapterStageOne: LearningStageOverview = {
      ...stageFixture,
      source_id: "STG-02-1",
      stage_order: 4,
      chapter_order: 2,
      chapter: "进程与线程"
    };
    const chapterStageTwo: LearningStageOverview = {
      ...chapterStageOne,
      source_id: "STG-02-2",
      stage_order: 5
    };
    const pilotCourse: LearningOverview = {
      ...courseFixture,
      stages: [chapterStageOne, chapterStageTwo]
    };
    const pilotRoadmap: StageRoadmap = {
      ...stageRoadmap,
      stage: chapterStageOne
    };
    const fetchMock = vi.fn<typeof fetch>((input) => {
      const url = String(input);
      if (url === "/api/v1/learning/overview") {
        return Promise.resolve(okJson([pilotCourse]));
      }
      return Promise.resolve(okJson(pilotRoadmap));
    });
    vi.stubGlobal("fetch", fetchMock);

    const wrapper = await mountWithRouter(
      BeginnerRoadmap,
      "/learn/stages/STG-02-1?courseId=course-1"
    );
    await flushPromises();

    expect(wrapper.get("[aria-current='page']").text()).toBe("第 1 节");
    expect(wrapper.text()).not.toContain("第 4 阶段");
  });

  it("preserves final-review context while reusing the shared stage page", async () => {
    const finalCourse = {
      ...courseFixture,
      available_paths: ["beginner", "final_review"]
    };
    const fetchMock = vi.fn<typeof fetch>((input) => {
      const url = String(input);
      if (url === "/api/v1/learning/overview") {
        return Promise.resolve(okJson([finalCourse]));
      }
      return Promise.resolve(okJson(stageRoadmap));
    });
    vi.stubGlobal("fetch", fetchMock);

    const wrapper = await mountWithRouter(
      BeginnerRoadmap,
      "/learn/stages/STG-01-1?courseId=course-1&pathType=final_review"
    );
    await flushPromises();

    expect(wrapper.get("[data-action='back-to-path']").attributes("href"))
      .toBe("/learn/final?courseId=course-1");
    expect(wrapper.get("[data-action='back-to-path']").text()).toContain(
      "期末复习"
    );
    expect(wrapper.get("[data-action='enter-learning']").attributes("href"))
      .toContain("pathType=final_review");

    await wrapper.get("[data-action='start-test']").trigger("click");

    expect(wrapper.emitted("startTest")?.[0]).toEqual([
      finalCourse,
      {
        ...stageFixture,
        pathType: "final_review",
        firstPointSourceId: "KP-01-001"
      }
    ]);
  });

  it("loads and launches an exam 408 roadmap in its isolated version", async () => {
    const examCourse = {
      ...courseFixture,
      available_paths: ["beginner", "exam_408"]
    };
    const examRoadmap: StageRoadmap = {
      ...stageRoadmap,
      content_version_id: "wangdao-version-1",
      stage: {
        ...stageFixture,
        source_id: "WD408-STG-01-01"
      }
    };
    const fetchMock = vi.fn<typeof fetch>((input) => {
      const url = String(input);
      if (url === "/api/v1/learning/overview") {
        return Promise.resolve(okJson([examCourse]));
      }
      if (
        url ===
        "/api/v1/learning/stages/WD408-STG-01-01/roadmap?course_id=course-1&path_type=exam_408"
      ) {
        return Promise.resolve(okJson(examRoadmap));
      }
      return Promise.reject(new Error(`unexpected_request:${url}`));
    });
    vi.stubGlobal("fetch", fetchMock);

    const wrapper = await mountWithRouter(
      BeginnerRoadmap,
      "/learn/stages/WD408-STG-01-01?courseId=course-1&pathType=exam_408"
    );
    await flushPromises();

    expect(wrapper.get("[data-action='back-to-path']").attributes("href"))
      .toBe("/learn/408?courseId=course-1");
    await wrapper.get("[data-action='start-test']").trigger("click");
    expect(wrapper.emitted("startTest")?.[0]).toEqual([
      {
        ...examCourse,
        content_version_id: "wangdao-version-1"
      },
      {
        ...examRoadmap.stage,
        pathType: "exam_408",
        firstPointSourceId: "KP-01-001"
      }
    ]);
  });

  it("offers remediation recovery for an attempted stage that has not passed", async () => {
    const attemptedCourse: LearningOverview = {
      ...courseFixture,
      stages: [attemptedStage]
    };
    const attemptedRoadmap: StageRoadmap = {
      ...stageRoadmap,
      stage: attemptedStage
    };
    const fetchMock = vi.fn<typeof fetch>((input) => {
      const url = String(input);
      if (url === "/api/v1/learning/overview") {
        return Promise.resolve(okJson([attemptedCourse]));
      }
      return Promise.resolve(okJson(attemptedRoadmap));
    });
    vi.stubGlobal("fetch", fetchMock);

    const wrapper = await mountWithRouter(
      BeginnerRoadmap,
      "/learn/stages/STG-01-1?courseId=course-1"
    );
    await flushPromises();

    expect(wrapper.get("[data-action='start-test']").text()).toContain(
      "继续补弱或重测"
    );
    expect(wrapper.text()).not.toContain("attempt-1");
    await wrapper.get("[data-action='start-test']").trigger("click");
    expect(wrapper.emitted("startTest")).toHaveLength(1);
  });

  it("does not offer remediation recovery for a passed stage", async () => {
    const passedCourse: LearningOverview = {
      ...courseFixture,
      stages: [passedStage]
    };
    const passedRoadmap: StageRoadmap = {
      ...stageRoadmap,
      stage: passedStage
    };
    const fetchMock = vi.fn<typeof fetch>((input) => {
      const url = String(input);
      if (url === "/api/v1/learning/overview") {
        return Promise.resolve(okJson([passedCourse]));
      }
      return Promise.resolve(okJson(passedRoadmap));
    });
    vi.stubGlobal("fetch", fetchMock);

    const wrapper = await mountWithRouter(
      BeginnerRoadmap,
      "/learn/stages/STG-01-1?courseId=course-1"
    );
    await flushPromises();

    expect(wrapper.text()).not.toContain("继续补弱或重测");
    expect(wrapper.get("[data-action='start-test']").text()).toContain(
      "该阶段已通过"
    );
    expect(wrapper.get("[data-action='start-test']").attributes("disabled"))
      .toBeDefined();
  });

  it("keeps learning open but disables testing after retries are exhausted", async () => {
    const exhaustedCourse: LearningOverview = {
      ...courseFixture,
      stages: [exhaustedStage]
    };
    const exhaustedRoadmap: StageRoadmap = {
      ...stageRoadmap,
      stage: exhaustedStage
    };
    const fetchMock = vi.fn<typeof fetch>((input) => {
      const url = String(input);
      if (url === "/api/v1/learning/overview") {
        return Promise.resolve(okJson([exhaustedCourse]));
      }
      return Promise.resolve(okJson(exhaustedRoadmap));
    });
    vi.stubGlobal("fetch", fetchMock);

    const wrapper = await mountWithRouter(
      BeginnerRoadmap,
      "/learn/stages/STG-01-1?courseId=course-1"
    );
    await flushPromises();

    expect(
      wrapper.get("[data-action='enter-learning']").attributes("href")
    ).toContain("/learn/points/KP-01-001");
    expect(wrapper.get("[data-action='start-test']").text()).toContain(
      "重测机会已用完"
    );
    expect(wrapper.get("[data-action='start-test']").attributes("disabled"))
      .toBeDefined();

    await wrapper.get("[data-action='start-test']").trigger("click");

    expect(wrapper.emitted("startTest")).toBeUndefined();
  });

  it("abandons a stale roadmap response that resolves after a newer navigation", async () => {
    const staleRoadmap: StageRoadmap = {
      ...stageRoadmapFixture,
      ordered_source_ids: ["KP-OLD"],
      segments: [
        {
          key: "旧路线",
          title: "旧路线",
          points: [
            {
              source_id: "KP-OLD",
              name: "旧知识点",
              learning_unit: "旧路线",
              position: 1,
              learning_state: "not_started"
            }
          ]
        }
      ]
    };
    const newerRoadmap: StageRoadmap = {
      ...stageRoadmapFixture,
      stage: secondStage,
      ordered_source_ids: ["KP-NEW"],
      segments: [
        {
          key: "新路线",
          title: "新路线",
          points: [
            {
              source_id: "KP-NEW",
              name: "新知识点",
              learning_unit: "新路线",
              position: 1,
              learning_state: "not_started"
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
      if (url === "/api/v1/learning/overview") {
        return Promise.resolve(okJson([courseFixture]));
      }
      if (url.includes("STG-01-1")) {
        return staleResponse;
      }
      if (url.includes("STG-01-2")) {
        return Promise.resolve(okJson(newerRoadmap));
      }
      return Promise.reject(new Error(`unexpected_request:${url}`));
    });
    vi.stubGlobal("fetch", fetchMock);

    const wrapper = await mountWithRouter(
      BeginnerRoadmap,
      "/learn/stages/STG-01-1?courseId=course-1"
    );
    await flushPromises();

    await wrapper.vm.$router.push(
      "/learn/stages/STG-01-2?courseId=course-1"
    );
    await flushPromises();
    expect(wrapper.text()).toContain("新路线");

    resolveStale?.(okJson(staleRoadmap));
    await flushPromises();

    // 旧路线响应晚到，页面必须仍显示第二次加载的路线，而不是被覆盖
    expect(wrapper.text()).toContain("新路线");
    expect(wrapper.text()).not.toContain("旧路线");
  });
});
