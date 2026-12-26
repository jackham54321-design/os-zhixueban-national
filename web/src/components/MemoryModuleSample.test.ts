import { flushPromises, mount } from "@vue/test-utils";
import { createMemoryHistory, createRouter } from "vue-router";
import { describe, expect, it } from "vitest";

import { memoryUnitCandidates } from "../content/memoryModuleCandidate";
import { memoryTrueExamCandidate } from "../content/memoryTrueExamCandidate";
import MemoryModuleSample from "./MemoryModuleSample.vue";

async function mountAt(unit: number) {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: "/learn/408", name: "exam-408", component: { template: "<p>408</p>" } },
      { path: "/learn/408/memory-sample", name: "memory-module-sample", component: MemoryModuleSample }
    ]
  });
  await router.push(`/learn/408/memory-sample?unit=${unit}&courseId=course-1`);
  await router.isReady();
  const wrapper = mount(MemoryModuleSample, { global: { plugins: [router] } });
  await flushPromises();
  return { wrapper, router };
}

describe("MemoryModuleSample", () => {
  it("contains seven distinct follow-up units and one valid answer per question", () => {
    expect(memoryUnitCandidates.map((unit) => unit.number)).toEqual([2, 3, 4, 5, 6, 7, 8]);
    for (const unit of memoryUnitCandidates) {
      expect(unit.workedSteps.length).toBeGreaterThanOrEqual(3);
      expect(unit.explanation.length).toBeGreaterThanOrEqual(3);
      expect(unit.check.options.filter((option) => option.key === unit.check.answer)).toHaveLength(1);
      expect(unit.check.explanation.length).toBeGreaterThan(20);
    }
    expect([3, 5, 6, 7].map((number) => memoryTrueExamCandidate(number)?.year))
      .toEqual([2023, 2019, 2022, 2025]);
    expect(memoryTrueExamCandidate(4)).toBeNull();
    expect(memoryTrueExamCandidate(7)?.original_explanation.answer_logic)
      .toContain("访问 5、1、4、3、0、2 时分别缺页");
  });

  it("only reveals the selected unit's answer after submission and resets when moving on", async () => {
    const { wrapper, router } = await mountAt(2);
    expect(wrapper.text()).toContain("连续分配与内外部碎片");
    expect(wrapper.text()).not.toContain("正确选项是");
    await wrapper.get('input[value="A"]').setValue();
    await wrapper.get(".memory-unit-check button").trigger("click");
    expect(wrapper.text()).toContain("正确选项是 A");
    await router.push("/learn/408/memory-sample?unit=3&courseId=course-1");
    await flushPromises();
    expect(wrapper.text()).toContain("分页、页表与多级页表");
    expect(wrapper.text()).not.toContain("正确选项是");
    wrapper.unmount();
  });

  it("does not silently display a different unit for an invalid number", async () => {
    const { wrapper } = await mountAt(9);
    expect(wrapper.get("[role='alert']").text()).toContain("不存在");
    wrapper.unmount();
  });

  it("shows the verified 2025 question with the corrected LRU trace only after choosing", async () => {
    const { wrapper } = await mountAt(7);
    const exam = wrapper.get(".past-exam-card");
    expect(exam.text()).toContain("2025 年 · 第 26 题");
    expect(exam.text()).not.toContain("访问 5、1、4、3、0、2 时分别缺页");
    await exam.get('input[value="B"]').setValue();
    await exam.get("[data-action='reveal-past-exam-answer']").trigger("click");
    expect(exam.text()).toContain("访问 5、1、4、3、0、2 时分别缺页");
    wrapper.unmount();
  });
});
