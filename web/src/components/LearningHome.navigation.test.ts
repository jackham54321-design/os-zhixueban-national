import { flushPromises } from "@vue/test-utils";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { LearningOverview } from "../api";
import { courseFixture, okJson } from "../test/fixtures";
import { mountWithRouter } from "../test/mountWithRouter";
import StudentWorkspace from "./StudentWorkspace.vue";
import LearningHome from "./LearningHome.vue";
import { learningDemos } from "../learningDemos";

function homeFetch(result: LearningOverview[] | Promise<Response> | Error) {
  const fetchMock = vi.fn<typeof fetch>().mockImplementation(async (input) => {
    const url = String(input);
    if (url.includes("/learning/overview")) {
      if (result instanceof Error) throw result;
      return Array.isArray(result) ? okJson(result) : result;
    }
    if (url.includes("/learning/review-schedules")) return okJson({ items: [] });
    if (url.includes("/learning/history")) return okJson({ course_id: "course-1", attempts: [], versions: [] });
    return okJson([]);
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

afterEach(() => vi.unstubAllGlobals());

describe("home course context across workspace navigation", () => {
  it("binds all service links after the sole course loads and opens its history", async () => {
    let resolve!: (response: Response) => void;
    const fetchMock = homeFetch(new Promise<Response>(r => { resolve = r; }));
    const wrapper = await mountWithRouter(StudentWorkspace, "/learn?keep=yes#top");
    expect(wrapper.find("a[href='/learn/history']").exists()).toBe(false);
    resolve(okJson([courseFixture]));
    await flushPromises();
    expect(wrapper.vm.$route.query).toEqual({ keep: "yes", courseId: "course-1" });
    expect(wrapper.vm.$route.hash).toBe("#top");
    for (const path of ["record", "mistakes", "history"]) {
      expect(wrapper.find(`.fusion-service-nav a[href='/learn/${path}?courseId=course-1']`).exists()).toBe(true);
    }
    await wrapper.get(".fusion-service-nav a[href='/learn/history?courseId=course-1']").trigger("click");
    await vi.dynamicImportSettled();
    await flushPromises();
    expect(wrapper.text()).not.toContain("缺少课程信息");
    expect(fetchMock.mock.calls.some(([input]) => String(input).includes("/learning/history?course_id=course-1"))).toBe(true);
    await wrapper.get(".fusion-service-nav a[href='/learn?courseId=course-1']").trigger("click");
    await flushPromises();
    expect(wrapper.vm.$route.name).toBe("learning-home");
    expect(wrapper.vm.$route.query.courseId).toBe("course-1");
    wrapper.unmount();
  });

  it("preserves an explicitly selected course rather than replacing it with the sole overview result", async () => {
    homeFetch([courseFixture]);
    const wrapper = await mountWithRouter(StudentWorkspace, "/learn?courseId=selected&keep=yes");
    await flushPromises();
    expect(wrapper.vm.$route.query).toEqual({ courseId: "selected", keep: "yes" });
    expect(wrapper.find(".fusion-service-nav a[href='/learn/history?courseId=selected']").exists()).toBe(true);
    wrapper.unmount();
  });

  it.each(["multiple", "empty", "failed"])("does not create ambiguous service links when overview is %s", async kind => {
    homeFetch(kind === "multiple" ? [courseFixture, { ...courseFixture, course_id: "course-2" }] : kind === "empty" ? [] : new Error("offline"));
    const wrapper = await mountWithRouter(StudentWorkspace, "/learn");
    await flushPromises();
    expect(wrapper.vm.$route.query.courseId).toBeUndefined();
    expect(wrapper.findAll(".fusion-service-nav a")).toHaveLength(1);
    expect(wrapper.text()).toContain("先在首页选择课程");
    wrapper.unmount();
  });

  it("does not redirect when a delayed overview finishes after leaving home", async () => {
    let resolve!: (response: Response) => void;
    homeFetch(new Promise<Response>(r => { resolve = r; }));
    const wrapper = await mountWithRouter(StudentWorkspace, "/learn");
    await wrapper.vm.$router.push("/learn/history?courseId=chosen");
    resolve(okJson([courseFixture]));
    await flushPromises();
    expect(wrapper.vm.$route.fullPath).toBe("/learn/history?courseId=chosen");
    wrapper.unmount();
  });

  it("does not replace a course selected while the initial overview is pending", async () => {
    let resolve!: (response: Response) => void;
    homeFetch(new Promise<Response>(r => { resolve = r; }));
    const wrapper = await mountWithRouter(StudentWorkspace, "/learn");
    await wrapper.vm.$router.replace("/learn?courseId=chosen");
    resolve(okJson([courseFixture]));
    await flushPromises();
    expect(wrapper.vm.$route.query.courseId).toBe("chosen");
    wrapper.unmount();
  });

  it.each(["refresh", "account"])("ignores the earlier response after %s changes", async kind => {
    const resolve: Array<(response: Response) => void> = [];
    vi.stubGlobal("fetch", vi.fn<typeof fetch>().mockImplementation(input => {
      if (String(input).includes("/learning/overview")) {
        return new Promise<Response>(r => { resolve.push(r); });
      }
      return Promise.resolve(okJson(String(input).includes("review-schedules") ? { items: [] } : []));
    }));
    const wrapper = await mountWithRouter(LearningHome, "/learn");
    await wrapper.setProps(kind === "refresh" ? { refreshKey: 1 } : { accessToken: "new-account-token" });
    resolve[1](okJson([{ ...courseFixture, course_id: "new-course", course_title: "新课程" }]));
    await flushPromises();
    resolve[0](okJson([{ ...courseFixture, course_title: "旧请求课程" }]));
    await flushPromises();
    expect(wrapper.vm.$route.query.courseId).toBe("new-course");
    expect(wrapper.text()).toContain("新课程");
    expect(wrapper.text()).not.toContain("旧请求课程");
    wrapper.unmount();
  });

  it.each(learningDemos)("resumes $slug only in a uniquely identified course and preserves an explicit different course", async demo => {
    const course = { ...courseFixture, stages: [{ ...courseFixture.stages[0], source_id: demo.stage }] };
    homeFetch([course]);
    const wrapper = await mountWithRouter(LearningHome, `/learn?demo=${demo.slug}`);
    await flushPromises();
    await vi.dynamicImportSettled();
    expect(wrapper.vm.$route.params.pointId).toBe(demo.point);
    expect(wrapper.vm.$route.query).toEqual({ courseId: "course-1", stageId: demo.stage });
    wrapper.unmount();
    homeFetch([course, { ...course, course_id: "course-2" }]);
    const ambiguous = await mountWithRouter(LearningHome, `/learn?demo=${demo.slug}`);
    await flushPromises();
    expect(ambiguous.vm.$route.name).toBe("learning-home");
    expect(ambiguous.vm.$route.query.courseId).toBeUndefined();
    ambiguous.unmount();
    homeFetch([course]);
    const selected = await mountWithRouter(LearningHome, `/learn?demo=${demo.slug}&courseId=other`);
    await flushPromises();
    expect(selected.vm.$route.name).toBe("learning-home");
    expect(selected.vm.$route.query.courseId).toBe("other");
    selected.unmount();
  });
});
