import { describe, expect, it, vi, afterEach } from "vitest";
import { mountWithRouter } from "../test/mountWithRouter";
import FinalReviewScopeReview from "./FinalReviewScopeReview.vue";
import scope from "../data/finalReviewScope.json";

describe("explicit review of online reference problems", () => {
  afterEach(() => { localStorage.clear(); vi.restoreAllMocks(); vi.unstubAllEnvs(); vi.resetModules(); });
  it("retains adopted decisions for the explicitly bound production course", async () => {
    vi.stubEnv("DEV", false); vi.stubEnv("VITE_SCHOOL_FINAL_ENABLED", "true");
    vi.stubEnv("VITE_SCHOOL_FINAL_COURSE_ID", "8983cfa6-07d5-438c-8eba-b3f2b91a4398");
    vi.resetModules();
    const component = (await import("./FinalReviewScopeReview.vue")).default;
    const wrapper = await mountWithRouter(component, "/learn/final/scope-review?courseId=8983cfa6-07d5-438c-8eba-b3f2b91a4398");
    expect(wrapper.text()).toContain("确认考 6 题"); expect(wrapper.text()).toContain("不考 10 题");
    expect(wrapper.find("[data-adopted-scope]").exists()).toBe(true); wrapper.unmount();
  });
  it("shows the adopted decisions even in a fresh browser for the actual course",async()=>{
    const wrapper=await mountWithRouter(FinalReviewScopeReview,`/learn/final/scope-review?courseId=${scope.course_id}`);
    expect(wrapper.text()).toContain('确认考 6 题');expect(wrapper.text()).toContain('不考 10 题');
    expect(wrapper.find('[data-adopted-scope]').exists()).toBe(true);wrapper.unmount();
  });
  it("starts all 16 questions unapproved and identifies online provenance", async () => {
    const wrapper = await mountWithRouter(FinalReviewScopeReview, "/learn/final/scope-review?courseId=scope-test");
    expect(wrapper.findAll("[data-scope-item]")).toHaveLength(16);
    expect(wrapper.text()).toContain("不是本校真题");
    expect(wrapper.text()).toContain("确认考 0 题");
    expect(wrapper.text()).toContain("待确认 16 题");
    expect(wrapper.findAll("select").every(node => (node.element as HTMLSelectElement).value === "pending")).toBe(true);
    wrapper.unmount();
  });
  it("saves only explicit decisions, restores them and never submits academic attempts", async () => {
    const fetch = vi.fn(); vi.stubGlobal("fetch", fetch);
    const url = "/learn/final/scope-review?courseId=scope-test";
    const wrapper = await mountWithRouter(FinalReviewScopeReview, url);
    await wrapper.get('select[aria-label="N01是否考查"]').setValue("yes");
    await wrapper.get('select[aria-label="N02是否考查"]').setValue("no");
    expect(localStorage.getItem("os-final-source-scope-v1:scope-test")).toBeNull();
    await wrapper.get(".scope-save button").trigger("click");
    expect(wrapper.text()).toContain("审核已保存在此浏览器");
    wrapper.unmount();
    const restored = await mountWithRouter(FinalReviewScopeReview, url);
    expect(restored.text()).toContain("确认考 1 题");
    expect(restored.text()).toContain("不考 1 题");
    expect(restored.text()).toContain("待确认 14 题");
    expect(fetch).not.toHaveBeenCalled();
    restored.unmount(); vi.unstubAllGlobals();
  });
  it("does not pretend storage succeeded when saving fails", async () => {
    const wrapper = await mountWithRouter(FinalReviewScopeReview, "/learn/final/scope-review?courseId=scope-test");
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => { throw new Error("unavailable"); });
    await wrapper.get(".scope-save button").trigger("click");
    expect(wrapper.get('[role="status"]').text()).toContain("未能保存");
    wrapper.unmount();
  });
});
