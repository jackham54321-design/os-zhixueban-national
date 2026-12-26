import { flushPromises, mount } from "@vue/test-utils";
import { h } from "vue";
import { createMemoryHistory, createRouter, onBeforeRouteLeave, RouterView } from "vue-router";
import { describe, expect, it, vi } from "vitest";
import FusionMasthead from "./FusionMasthead.vue";

describe("fusion masthead navigation", () => {
  it("keeps router leave protection when a learner clicks the logo with an unsaved draft", async () => {
    const leave = vi.fn(() => false);
    const training = { setup() { onBeforeRouteLeave(leave); return () => h("p", "unsaved training draft"); } };
    const router = createRouter({ history: createMemoryHistory("/os-agent/"), routes: [
      { path: "/learn", component: { template: "<p>home</p>" } },
      { path: "/learn/408/practice", component: training }
    ] });
    await router.push("/learn/408/practice"); await router.isReady();
    const wrapper = mount({ components: { FusionMasthead, RouterView }, template: '<FusionMasthead :has-session="true" /><RouterView />' }, { global: { plugins: [router] } });
    expect(wrapper.get(".fusion-brand").attributes("href")).toBe("/os-agent/learn");
    await wrapper.get(".fusion-brand").trigger("click"); await flushPromises();
    expect(leave).toHaveBeenCalledTimes(1);
    expect(router.currentRoute.value.path).toBe("/learn/408/practice");
    wrapper.unmount();
  });
});
