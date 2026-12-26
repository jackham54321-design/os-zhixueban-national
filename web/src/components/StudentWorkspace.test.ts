import { flushPromises, mount } from "@vue/test-utils";
import { createMemoryHistory, createRouter } from "vue-router";
import { describe, expect, it } from "vitest";

import StudentWorkspace from "./StudentWorkspace.vue";

async function mountAt(path: string) {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: "/learn", name: "learning-home", component: { template: "<div>home</div>" } },
      {
        path: "/learn/points/:pointId",
        name: "knowledge-point",
        component: { template: "<div>point</div>" }
      }
    ]
  });
  await router.push(path);
  await router.isReady();
  return mount(StudentWorkspace, {
    props: { accessToken: "review-token" },
    global: {
      plugins: [router],
      stubs: { StageTestPanel: true }
    }
  });
}

describe("StudentWorkspace", () => {
  it("lets the learning home own its heading without a duplicate workspace introduction", async () => {
    const wrapper = await mountAt("/learn");
    expect(wrapper.find(".workspace-heading").exists()).toBe(false);
    expect(wrapper.text()).toContain("home");
  });

  it("does not repeat the course-route heading above a deep learning page", async () => {
    const wrapper = await mountAt("/learn/points/OS408-PT-KP-01");
    expect(wrapper.find(".workspace-heading").exists()).toBe(false);
    expect(wrapper.text()).toContain("point");
  });

  it("opens a directly addressable practice page from a remediation lesson", async () => {
    const launcher = {
      emits: ["startTest"],
      data: () => ({
        course: { course_id: "course-1", title: "操作系统" },
        stage: {
          source_id: "STG-01-1",
          stage_order: 1,
          chapter: "操作系统引论",
          first_point_source_id: "KP-01-001"
        }
      }),
      template: `
        <button data-launch @click="$emit('startTest', course, stage)">
          start
        </button>
      `
    };
    const router = createRouter({
      history: createMemoryHistory(),
      routes: [
        { path: "/learn/points/:pointId", component: launcher },
        {
          path: "/learn/stages/:stageId",
          name: "stage-roadmap",
          component: { template: "<div>stage</div>" }
        },
        {
          path: "/learn/final",
          name: "final-review",
          component: { template: "<div>final</div>" }
        },
        {
          path: "/learn/408",
          name: "exam-408",
          component: { template: "<div>408</div>" }
        },
        {
          path: "/learn/practice/:stageId",
          name: "practice",
          component: { template: "<div>practice</div>" }
        }
      ]
    });
    await router.push(
      "/learn/points/KP-01-005?courseId=course-1&stageId=STG-01-1&from=remediation"
    );
    await router.isReady();
    const wrapper = mount(StudentWorkspace, {
      props: { accessToken: "review-token" },
      global: {
        plugins: [router],
        stubs: { StageTestPanel: true }
      }
    });

    await wrapper.get("[data-launch]").trigger("click");
    await flushPromises();

    expect(router.currentRoute.value.name).toBe("practice");
    expect(router.currentRoute.value.params.stageId).toBe("STG-01-1");
    expect(router.currentRoute.value.query.courseId).toBe("course-1");
  });

  it("keeps chapter-practice mode and count in its refreshable URL", async () => {
    const launcher = {
      emits: ["startTest"],
      data: () => ({
        course: { course_id: "course-1", content_version_id: "version-1" },
        stage: {
          source_id: "FINAL-REVIEW-CHAPTER-1",
          stage_order: 1,
          chapter_order: 1,
          chapter: "进程管理章节刷题",
          question_count: 20,
          pathType: "final_review"
        }
      }),
      template: `
        <button
          data-resume
          @click="$emit('startTest', course, stage, 'chapter_practice', 1, 20)"
        >
          resume
        </button>
      `
    };
    const router = createRouter({
      history: createMemoryHistory(),
      routes: [
        { path: "/learn/history", component: launcher },
        { path: "/learn/practice/:stageId", name: "practice", component: { template: "<div>practice</div>" } }
      ]
    });
    await router.push("/learn/history?courseId=course-1");
    await router.isReady();
    const wrapper = mount(StudentWorkspace, {
      props: { accessToken: "review-token" },
      global: {
        plugins: [router],
        stubs: { StageTestPanel: true }
      }
    });

    await wrapper.get("[data-resume]").trigger("click");
    await flushPromises();

    expect(router.currentRoute.value.query).toMatchObject({
      courseId: "course-1",
      mode: "chapter_practice",
      chapterOrder: "1",
      questionCount: "20",
      pathType: "final_review"
    });
  });

  it.each([
    ["learning home", "/learn"],
    ["another learning path", "/learn/final?courseId=course-1"]
  ])("leaves the practice route when navigating to %s", async (_label, destination) => {
    const launcher = {
      emits: ["startTest"],
      data: () => ({
        course: { course_id: "course-1" },
        stage: {
          source_id: "STG-01-1",
          stage_order: 1,
          chapter: "进程管理"
        }
      }),
      template: '<button data-launch @click="$emit(\'startTest\', course, stage)">start</button>'
    };
    const router = createRouter({
      history: createMemoryHistory(),
      routes: [
        { path: "/learn/stages/:stageId", component: launcher },
        { path: "/learn/practice/:stageId", name: "practice", component: { template: "<div>practice</div>" } },
        { path: "/learn", component: { template: "<div>home</div>" } },
        { path: "/learn/final", component: { template: "<div>final</div>" } }
      ]
    });
    await router.push("/learn/stages/STG-01-1?courseId=course-1");
    await router.isReady();
    const wrapper = mount(StudentWorkspace, {
      props: { accessToken: "review-token" },
      global: {
        plugins: [router],
        stubs: { StageTestPanel: true }
      }
    });

    await wrapper.get("[data-launch]").trigger("click");
    await flushPromises();
    expect(router.currentRoute.value.name).toBe("practice");

    await router.push(destination);
    await flushPromises();

    expect(router.currentRoute.value.path).toBe(destination.split("?")[0]);
  });
});
