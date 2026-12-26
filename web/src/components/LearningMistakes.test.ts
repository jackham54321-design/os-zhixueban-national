import { flushPromises, mount } from "@vue/test-utils";
import { createMemoryHistory, createRouter } from "vue-router";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { loadWrongBook, type WrongBookItem } from "../api";
import LearningMistakes from "./LearningMistakes.vue";

vi.mock("../api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../api")>();
  return { ...actual, loadWrongBook: vi.fn() };
});

const first: WrongBookItem = {
  entry_id: "wrong-1",
  question_source_id: "Q-1",
  path_type: "beginner",
  chapter: "进程与线程",
  question_type: "选择题",
  knowledge_point_source_ids: ["KP-1"],
  knowledge_point_names: ["进程状态"],
  prompt: "进程等待资源时是什么状态？",
  options: null,
  response: "A",
  standard_answer: "B",
  explanation: "等待资源时不能继续运行，处于阻塞态。",
  error_count: 2,
  status: "active",
  last_error_reason: null,
  content_version_label: "当前版",
  content_version_is_current: true,
  target_url: "/learn/stages/STG-1?courseId=course-1"
};

async function mountAt(path: string) {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: "/learn", component: { template: "<p>home</p>" } },
      { path: "/learn/408", component: { template: "<p>408</p>" } },
      { path: "/learn/mistakes", component: LearningMistakes },
      { path: "/learn/stages/:stageId", component: { template: "<p>stage</p>" } }
    ]
  });
  await router.push(path);
  await router.isReady();
  const wrapper = mount(LearningMistakes, {
    props: { accessToken: "student-token" },
    global: { plugins: [router] }
  });
  await flushPromises();
  return wrapper;
}

describe("LearningMistakes", () => {
  beforeEach(() => {
    vi.mocked(loadWrongBook).mockReset().mockResolvedValue({
      course_id: "course-1",
      items: [first, {
        ...first,
        entry_id: "wrong-2",
        question_source_id: "Q-2",
        path_type: "exam_408",
        chapter: "内存管理",
        prompt: "TLB 未命中就一定缺页吗？",
        content_version_label: "历史版",
        content_version_is_current: false,
        target_url: null
      }]
    });
  });

  it("shows own wrong answers and filters by learning path without linking old content", async () => {
    const wrapper = await mountAt("/learn/mistakes?courseId=course-1");
    expect(loadWrongBook).toHaveBeenCalledWith("student-token", "course-1");
    expect(wrapper.findAll(".mistake-card")).toHaveLength(2);
    expect(wrapper.text()).toContain("等待资源时不能继续运行");
    expect(wrapper.findAll(".mistake-card a")).toHaveLength(1);
    await wrapper.get(".mistake-filters select").setValue("exam_408");
    expect(wrapper.findAll(".mistake-card")).toHaveLength(1);
    expect(wrapper.text()).toContain("TLB 未命中");
    expect(wrapper.text()).toContain("历史版本记录");
  });

  it("does not fetch anything without a course identity", async () => {
    const wrapper = await mountAt("/learn/mistakes");
    expect(loadWrongBook).not.toHaveBeenCalled();
    expect(wrapper.get("[role='alert']").text()).toContain("缺少课程信息");
  });

  it("opens the 408-only view from the course and keeps its return context", async () => {
    const wrapper = await mountAt("/learn/mistakes?courseId=course-1&pathType=exam_408");
    expect(wrapper.findAll(".mistake-card")).toHaveLength(1);
    expect(wrapper.text()).toContain("TLB 未命中");
    expect(wrapper.get("a[href='/learn/408?courseId=course-1']").text()).toBe("返回 408 课程");
  });
});
