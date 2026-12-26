import { flushPromises, mount } from "@vue/test-utils";
import { afterEach, expect, it, vi } from "vitest";
import { launchCoach } from "../coach";
import { readUiPreference, writeUiPreference } from "../uiPreferences";
import { okJson } from "../test/fixtures";
import DailyCoach from "./DailyCoach.vue";

const retest = "coach-retest:c:v";
function coach() {
  const launch = vi.fn().mockResolvedValue(true);
  const wrapper = mount(DailyCoach, {
    props: { token: "test", course: "c", version: "v", due: false,
      first: { kind: "start_first", title: "开始", reason: "起点", target_url: "/learn/beginner?courseId=c" } },
    global: { provide: { [launchCoach as symbol]: launch }, stubs: { RouterLink: true } }
  });
  return { wrapper, launch };
}
afterEach(() => { localStorage.clear(); vi.unstubAllGlobals(); });
it("blocks unsolicited replacement even through the handler and preserves reminder cancellation", async () => {
  writeUiPreference("anonymous", retest, Date.now() + 60000);
  const { wrapper, launch } = coach();
  expect(wrapper.classes()).toContain("quiet");
  expect(wrapper.find(".lab-link").exists()).toBe(false);
  expect(wrapper.text()).not.toContain("页面置换");
  await (wrapper.vm as unknown as { startLab(): Promise<void> }).startLab();
  expect(launch).not.toHaveBeenCalled();
  await wrapper.get(".foot button").trigger("click");
  expect(readUiPreference("anonymous", retest)).toBe(0);
  wrapper.unmount();
});
it("syncs and launches only a due retest, then clears it", async () => {
  const { wrapper, launch } = coach();
  writeUiPreference("anonymous", retest, Date.now() - 1000);
  writeUiPreference("anonymous", retest + ":rule", 1);
  window.dispatchEvent(new Event("focus"));
  await flushPromises();
  await wrapper.get(".lab-link").trigger("click");
  expect(launch).toHaveBeenCalledWith("c", expect.objectContaining({ algorithm: "LRU" }));
  await flushPromises();
  expect(wrapper.find(".lab-link").exists()).toBe(false);
  wrapper.unmount();
});
it("expands and restores remembered pacing and respects mute/unmute", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => okJson({ course_id: "c", content_version_id: "v",
    weak_points: [], summary: { open_wrong_question_count: 0 } })));
  const { wrapper } = coach();
  await wrapper.get(".times button").trigger("click");
  await flushPromises();
  expect(wrapper.text()).toContain("这次想怎么学");
  await wrapper.get("input").setValue(true);
  wrapper.unmount();
  const { wrapper: restored } = coach();
  await flushPromises();
  expect(restored.get(".times button").attributes("aria-pressed")).toBe("true");
  await restored.get(".foot button:last-child").trigger("click");
  expect(restored.text()).toContain("恢复学习建议");
  expect(readUiPreference("anonymous", "coach-dismiss:c")).toBe(Number.MAX_SAFE_INTEGER);
  await restored.get("button").trigger("click");
  expect(restored.text()).toContain("今天能学多久");
  expect(readUiPreference("anonymous", "coach-dismiss:c")).toBe(0);
  restored.unmount();
});
