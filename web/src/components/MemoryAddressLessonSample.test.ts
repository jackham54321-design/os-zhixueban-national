import { mount } from "@vue/test-utils";
import { createMemoryHistory, createRouter } from "vue-router";
import { describe, expect, it } from "vitest";

import MemoryAddressLessonSample from "./MemoryAddressLessonSample.vue";

async function mountSample() {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: "/learn/408", name: "exam-408", component: { template: "<p>408</p>" } },
      { path: "/learn/408/memory-sample", name: "memory-module-sample", component: MemoryAddressLessonSample }
    ]
  });
  await router.push("/learn/408/memory-sample?courseId=course-1");
  await router.isReady();
  return mount(MemoryAddressLessonSample, { global: { plugins: [router] } });
}

describe("MemoryAddressLessonSample", () => {
  it("keeps original self-check answers hidden until submission", async () => {
    const wrapper = await mountSample();
    expect(wrapper.text()).toContain("待教学审核");
    expect(wrapper.text()).not.toContain("正确选项是");
    const questions = wrapper.findAll(".memory-sample-question");
    expect(questions).toHaveLength(2);
    expect(questions[0].get("button").attributes("disabled")).toBeDefined();
    await questions[0].get('input[value="A"]').setValue();
    await questions[0].get("button").trigger("click");
    expect(questions[0].text()).toContain("4096 + 980 = 5076");
    expect(questions[0].text()).toContain("答对了");
    expect(questions[1].text()).not.toContain("正确选项是");
    await questions[0].get("button").trigger("click");
    expect(questions[0].text()).not.toContain("正确选项是");
    wrapper.unmount();
  });
});
