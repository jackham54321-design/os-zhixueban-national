vi.mock('../useSchoolFinalProgress',()=>import('../test/mockSchoolFinalProgress'));
import { flushPromises } from "@vue/test-utils";
import { afterEach, describe, expect, it, vi } from "vitest";
import { mountWithRouter } from "../test/mountWithRouter";
import FinalReviewProblem from "./FinalReviewProblem.vue";

vi.mock("../data/finalReviewProblems.json", () => ({ default: { pages: ["legacy-basic", "legacy-next"].map(slug => ({
  slug, title: `题目-${slug}`, category: "计算题", question: { text: `原题-${slug}`, parts: [], tables: [] },
  blocks: [
    { source_id: `${slug}-brief`, block_order: 1, block_type: "paragraph", text: `提要-${slug}`,
      payload: { reading_layer: "brief" }, source_reference: "原文件 · 物理幻灯片1" },
    { source_id: `${slug}-detail`, block_order: 2, block_type: "paragraph", text: `详解-${slug}`,
      payload: { reading_layer: "detail" }, source_reference: "原文件 · 物理幻灯片1" },
    { source_id: `${slug}-check`, block_order: 3, block_type: "example",
      payload: { reading_layer: "shared", kind: "checkpoint", prompt: "检查题", options: ["选项甲", "选项乙"], answer: "A", explanation: "计算解释" } }
  ],
  scoring_points: { items: [{ criterion: "检查", self_check: "写出过程" }] },
  source_notes: [{ source: "原文件", locator: "物理幻灯片1" }]
})) } }));

describe("local final-review worked problems", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("keeps course context and discloses self-check answers without submitting formal attempts", async () => {
    const fetchSpy = vi.fn();
    vi.stubGlobal("fetch", fetchSpy);
    const wrapper = await mountWithRouter(FinalReviewProblem, "/learn/final/problems/legacy-basic?courseId=course-kept");
    await flushPromises();
    expect(wrapper.get('a[href="/learn/final?courseId=course-kept"]').text()).toContain("期末复习");
    expect(wrapper.find('a[href="/learn/final/problems/legacy-next?courseId=course-kept"]').exists()).toBe(true);
    const answer = wrapper.findAll("summary").find(node => node.text() === "查看答案与解释");
    expect(answer).toBeDefined();
    await answer!.trigger("click");
    expect(wrapper.text()).toContain("计算解释");
    expect(fetchSpy).not.toHaveBeenCalled();
    wrapper.unmount();
  });

  it("resets the reading layer when the route selects another problem", async () => {
    const wrapper = await mountWithRouter(FinalReviewProblem, "/learn/final/problems/legacy-basic?courseId=course-kept");
    await wrapper.get('#reading-detail-tab').trigger("click");
    expect(wrapper.get('#reading-detail').text()).toContain("详解-legacy-basic");
    await wrapper.vm.$router.push("/learn/final/problems/legacy-next?courseId=course-kept");
    await flushPromises();
    expect(wrapper.get('#reading-brief-tab').attributes("aria-selected")).toBe("true");
    expect(wrapper.get('#reading-brief').text()).toContain("提要-legacy-next");
    expect(wrapper.text()).not.toContain("原题-legacy-basic");
    wrapper.unmount();
  });

  it("does not fall back to a previous lesson for an unknown problem slug", async () => {
    const wrapper = await mountWithRouter(FinalReviewProblem, "/learn/final/problems/legacy-basic?courseId=course-kept");
    await wrapper.vm.$router.push("/learn/final/problems/unknown?courseId=course-kept");
    await flushPromises();
    expect(wrapper.text()).toContain("未找到这道题");
    expect(wrapper.find('#reading-brief-tab').exists()).toBe(false);
    expect(wrapper.text()).not.toContain("原题-legacy-basic");
    expect(wrapper.find('a[href="/learn/final?courseId=course-kept"]').exists()).toBe(true);
    wrapper.unmount();
  });
});
