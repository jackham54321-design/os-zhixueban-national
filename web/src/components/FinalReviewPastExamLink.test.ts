vi.mock('../useSchoolFinalProgress', () => import('../test/mockSchoolFinalProgress'));
import { describe, expect, it, vi } from "vitest";
import { flushPromises } from "@vue/test-utils";
import { mountWithRouter } from "../test/mountWithRouter";
import FinalReviewProblem from "./FinalReviewProblem.vue";

describe("worked-problem links to 408 questions", () => {
  it("retains the course and links directly to the related question", async () => {
    const wrapper = await mountWithRouter(FinalReviewProblem, "/learn/final/problems/banker?courseId=course-kept");
    const link = wrapper.get("[data-final-408-link]");
    expect(link.text()).toContain("2020 年第 27 题");
    expect(link.attributes("href")).toBe("/learn/points/OS408-SD-KP-07?courseId=course-kept&stageId=OS408-SD-STG-L07&pathType=exam_408#past-exam-OS408-SD-Q-TRUE-2020-27");
    await link.trigger("click");
    await vi.dynamicImportSettled();
    await flushPromises();
    expect(wrapper.vm.$route.name).toBe("knowledge-point");
    expect(wrapper.vm.$route.hash).toBe("#past-exam-OS408-SD-Q-TRUE-2020-27");
    wrapper.unmount();
  });

  it("also supports the fixed pipeline sample and independent practice", async () => {
    const pipeline = await mountWithRouter(FinalReviewProblem, "/learn/final/sample?courseId=c1", { accessToken: "token", fixedSlug: "pipeline" });
    expect(pipeline.get("[data-final-408-link]").attributes("href")).toContain("#past-exam-OS408-SD-Q-TRUE-2025-45");
    pipeline.unmount();
    const independent = await mountWithRouter(FinalReviewProblem, "/learn/final/problems/address-homework?courseId=c1&mode=independent");
    expect(independent.get("[data-final-408-link]").attributes("href")).toContain("#past-exam-OS408-MM-Q-TRUE-2013-46");
    independent.unmount();
  });

  it("does not show a broken link without course context or on retired pages", async () => {
    const missingCourse = await mountWithRouter(FinalReviewProblem, "/learn/final/problems/banker");
    expect(missingCourse.find("[data-final-408-link]").exists()).toBe(false);
    missingCourse.unmount();
    const retired = await mountWithRouter(FinalReviewProblem, "/learn/final/problems/index-capacity?courseId=c1");
    expect(retired.find("[data-final-408-link]").exists()).toBe(false);
    retired.unmount();
  });
});
