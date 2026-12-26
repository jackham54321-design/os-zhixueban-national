vi.mock("../useSchoolFinalProgress", () => import("../test/mockSchoolFinalProgress"));
import { describe, expect, it, vi } from "vitest";
import { mountWithRouter } from "../test/mountWithRouter";
import FinalReviewProblem from "./FinalReviewProblem.vue";

describe("disk scene remains inside normal guided learning", () => {
  it.each(["file-bitmap", "disk-rotation", "disk-seek"])("%s offers an optional view without replacing the original lesson", async slug => {
    const url = `/learn/final/problems/${slug}?courseId=308cfdbc-785b-426a-bd04-e14fb70bface`;
    const wrapper = await mountWithRouter(FinalReviewProblem, url);
    expect(wrapper.find("[data-disk-3d]").exists()).toBe(true);
    expect(wrapper.find("iframe").exists()).toBe(true);
    expect(wrapper.find("canvas").exists()).toBe(false);
    await wrapper.vm.$router.push(url + "&mode=independent");
    await new Promise(resolve => setTimeout(resolve, 0));
    expect(wrapper.find("[data-disk-3d]").exists()).toBe(false);
    expect(wrapper.find("iframe").exists()).toBe(false);
    expect(wrapper.find("[data-original-written]").exists()).toBe(true);
    wrapper.unmount();
  });
});
