import { flushPromises } from "@vue/test-utils";
import { afterEach, describe, expect, it, vi } from "vitest";
import { okJson } from "../test/fixtures";
import { mountWithRouter } from "../test/mountWithRouter";
import FusionLearnerNavigation from "./FusionLearnerNavigation.vue";
import { studioEnabled } from "../motionStudio";

const stages = [1, 2].map(order => ({
  source_id: `STG-${order}`, stage_order: order, chapter_order: order,
  chapter: `模块 ${order}`, section_title: `课程 ${order}`, objective: "进程与线程",
  question_count: 0, points: [{ source_id: `POINT-${order}`, name: `知识点 ${order}`,
    target_url: `/learn/points/POINT-${order}?courseId=course-1&stageId=STG-${order}&pathType=exam_408` }]
}));
afterEach(() => vi.unstubAllGlobals());
describe("folded learner catalog", () => {
  it("keeps manual folds, reopens search matches and opens the currently visited lesson", async () => {
    const fetchMock = vi.fn(async () => okJson({ content_version_id: "v1", stages }));
    vi.stubGlobal("fetch", fetchMock);
    const wrapper = await mountWithRouter(FusionLearnerNavigation, "/learn/408?courseId=course-1");
    await flushPromises();
    if (studioEnabled) {
      expect(wrapper.find("input[type=search]").exists()).toBe(false);
      expect(fetchMock).not.toHaveBeenCalled();
      await wrapper.vm.$router.push("/learn/408/practice?courseId=course-1");
      await flushPromises();
    }
    expect(wrapper.findAll(".fusion-chapter").map(node => (node.element as HTMLDetailsElement).open)).toEqual([false, false]);
    await wrapper.get("input[type=search]").setValue("进程");
    await flushPromises();
    const first = wrapper.get(".fusion-chapter");
    expect((first.element as HTMLDetailsElement).open).toBe(true);
    (first.element as HTMLDetailsElement).open = false;
    await first.trigger("toggle");
    await wrapper.get("input[type=search]").setValue("线程");
    await flushPromises();
    expect((wrapper.get(".fusion-chapter").element as HTMLDetailsElement).open).toBe(true);
    await wrapper.get("input[type=search]").setValue("");
    await wrapper.vm.$router.push("/learn/points/POINT-2?courseId=course-1&stageId=STG-2&pathType=exam_408");
    await flushPromises();
    expect(wrapper.findAll(".fusion-chapter").map(node => (node.element as HTMLDetailsElement).open)).toEqual([false, true]);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    if (studioEnabled) {
      await wrapper.vm.$router.push("/learn/408?courseId=course-1&pathType=exam_408");
      await flushPromises();
      expect(wrapper.find(".fusion-curriculum").exists()).toBe(false);
      expect(fetchMock).toHaveBeenCalledTimes(1);
    }
    wrapper.unmount();
  });
});
