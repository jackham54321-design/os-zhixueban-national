import { flushPromises, mount } from "@vue/test-utils";
import { afterEach, describe, expect, it, vi } from "vitest";
import { createMemoryHistory } from "vue-router";
import { launchAgentMode, launchLessonHelp } from "../courseAgentContext";
import { studioEnabled } from "../motionStudio";
import { createAppRouter } from "../router";
import { courseFixture, knowledgePointFixture, okJson, positionFixture } from "../test/fixtures";
import AgentHomeHub from "./AgentHomeHub.vue";
import KnowledgePointView from "./KnowledgePointView.vue";
import LearningHome from "./LearningHome.vue";
import PublicLearningHome from "./PublicLearningHome.vue";

const props = { accessToken: "test", refreshKey: 0 };
async function routerAt(path: string) {
  const router = createAppRouter(createMemoryHistory());
  await router.push(path);
  await router.isReady();
  return router;
}

afterEach(() => vi.unstubAllGlobals());

describe("agent-first entry points", () => {
  it("keeps a single public title, a real sample and the playable scheduling section", async () => {
    const router = await routerAt("/welcome");
    const wrapper = mount(PublicLearningHome, { global: { plugins: [router] } });
    if (studioEnabled) {
      await vi.dynamicImportSettled();
      expect(wrapper.find(".story canvas").exists()).toBe(true);
    }
    const hero = wrapper.get("[data-agent-public-hero]");
    expect(wrapper.element.firstElementChild).toBe(hero.element);
    expect(wrapper.findAll("h1")).toHaveLength(1);
    expect(hero.get("h1#public-title").text()).toBe("不只告诉你答案，更能找到你从哪一步开始错。");
    expect(hero.get(".agent-hero-primary").attributes("href")).toBe("/learn");
    expect(hero.get(".agent-hero-secondary").attributes("href")).toBe("#scheduling");
    expect(hero.get("img").attributes()).toMatchObject({
      alt: "脱敏手写分页地址转换样例", src: "/samples/agent-paging-sample.png", loading: "eager"
    });
    expect(hero.get("figcaption").text()).toBe("脱敏手写样例 · 核验流程示例");
    const stages = hero.findAll("li");
    expect(stages).toHaveLength(4);
    expect(stages[1].text()).toContain("9219 B");
    expect(stages[2].text()).toContain("逻辑地址 4612 B、2 KB 页，页号 2、页内偏移 516 B、页框 5 → 10756 B");
    expect(wrapper.find("#scheduling .cpu-case").exists()).toBe(true);
    wrapper.unmount();
  });

  it("renders no hub without the provider", () => {
    const wrapper = mount(AgentHomeHub, { props: { courseId: "course-1" } });
    expect(wrapper.find("[data-agent-home-hub]").exists()).toBe(false);
    expect(wrapper.text()).toBe("");
    wrapper.unmount();
  });

  it("hides the hub when the selected course has no beginner path", async () => {
    vi.stubGlobal("fetch", async (input: RequestInfo) => {
      const url = String(input);
      if (url.includes("/review-schedules")) return okJson({ items: [] });
      if (url.includes("/recheck-assignments")) return okJson([]);
      return okJson([courseFixture, { ...courseFixture, course_id: "chosen", learning_access_mode: "public", available_paths: ["exam_408"] }]);
    });
    const router = await routerAt("/learn?courseId=chosen");
    const wrapper = mount(LearningHome, { props, global: { plugins: [router], provide: { [launchAgentMode]: vi.fn() } } });
    await flushPromises();
    expect(wrapper.findComponent(AgentHomeHub).exists()).toBe(false);
    wrapper.unmount();
  });

  it.each(["public", "review_qa", "teacher_review_online", "content_under_review"])(
    "selects the active course and respects %s access even without a next action", async mode => {
      const launch = vi.fn().mockResolvedValueOnce(false).mockResolvedValue(true);
      vi.stubGlobal("fetch", async (input: RequestInfo) => {
        const url = String(input);
        if (url.includes("/review-schedules")) return okJson({ items: [] });
        if (url.includes("/recheck-assignments")) return okJson([]);
        return okJson([courseFixture, { ...courseFixture, course_id: "chosen", learning_access_mode: mode }]);
      });
      const router = await routerAt("/learn?courseId=chosen");
      const wrapper = mount(LearningHome, { props, global: { plugins: [router], provide: { [launchAgentMode]: launch } } });
      await flushPromises();
      const visible = mode === "public" || mode === "review_qa";
      expect(wrapper.find("[data-agent-home-hub]").exists()).toBe(visible);
      if (visible) {
        const hub = wrapper.get("[data-agent-home-hub]");
        const buttons = hub.findAll("[data-agent-hub-mode]");
        expect(buttons).toHaveLength(5);
        await buttons[0].trigger("click");
        await flushPromises();
        expect(hub.get("[role=status]").text()).toContain("稍后再试");
        for (const button of buttons.slice(1)) {
          await button.trigger("click");
          await flushPromises();
        }
        expect(launch.mock.calls).toEqual([
          ["chosen", "picture", { scan: true }], ["chosen", "tools"], ["chosen", "coach"],
          ["chosen", "chat"], ["chosen", "memory"]
        ]);
        expect(hub.find("[role=status]").exists()).toBe(false);
      }
      wrapper.unmount();
    });

  it.each(["bound", "unbound", "teacher", "no provider"])("scopes lesson shortcuts to a %s lesson", async state => {
    const help = vi.fn().mockResolvedValueOnce(true).mockResolvedValue(false);
    const launch = vi.fn().mockResolvedValueOnce(true).mockResolvedValueOnce(true).mockResolvedValue(false);
    const point = { ...knowledgePointFixture, course_path_binding_id: state === "unbound" ? null : "binding",
      access_mode: state === "teacher" ? "teacher_review_online" : "public" };
    vi.stubGlobal("fetch", async (_url: RequestInfo, init?: RequestInit) =>
      okJson(init?.method === "PUT" ? positionFixture : point));
    const router = await routerAt("/learn/points/KP-01-001?courseId=course-1&stageId=STG-01-1");
    const wrapper = mount(KnowledgePointView, { props, global: { plugins: [router],
      provide: state === "no provider" ? {} : { [launchAgentMode]: launch, [launchLessonHelp]: help }
    } });
    await flushPromises();
    expect(wrapper.find("[data-lesson-agent-bar]").exists()).toBe(state === "bound");
    if (state === "bound") {
      const bar = wrapper.get("[data-lesson-agent-bar]");
      const [chat, picture, tools] = bar.findAll("button");
      await chat.trigger("click");
      await flushPromises();
      expect(help).toHaveBeenCalledWith(expect.objectContaining({ course_id: "course-1",
        course_path_binding_id: "binding", knowledge_point_source_id: point.source_id }),
        "关于「进程的定义」这节课，请先用一个简短例子帮我理清最核心的概念和最容易混淆的条件，先不要直接给题目答案。");
      expect(launch).not.toHaveBeenCalled();
      for (const button of [chat, picture, tools]) {
        await button.trigger("click");
        await flushPromises();
      }
      expect(launch.mock.calls).toEqual([
        ["course-1", "chat"], ["course-1", "picture", { scan: true }], ["course-1", "tools"]
      ]);
      expect(bar.get("[role=status]").text()).toContain("稍后再试");
    }
    wrapper.unmount();
  });
});
