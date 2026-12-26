import { afterEach, describe, expect, it, vi } from "vitest";
import { flushPromises, mount } from "@vue/test-utils";
import DiskLearningView from "./DiskLearningView.vue";
import { DISK_SCENE_CONTROL, DISK_SCENE_STATE } from "../diskSceneBridge";

vi.mock("./DiskScene3D.vue", () => ({ default: {
  props: ["state", "active", "motion"], emits: ["unavailable"],
  template: '<div data-test-scene><span>{{state.surfaces}}</span><button @click="$emit(\'unavailable\')">模拟WebGL不可用</button></div>',
} }));

const structure = { type: DISK_SCENE_STATE, topic: "file-bitmap", visible: false,
  surfaces: 10, tracksPerSurface: 100, sectorsPerTrack: 16, sectorBytes: 512 };
const rotation = { type: DISK_SCENE_STATE, topic: "disk-rotation", visible: false,
  cursor: 0, end: 66, layout: "original", sectorUnder: 1, phase: "read", record: "A" };
const cleanups: (() => void)[] = [];
afterEach(() => { cleanups.splice(0).forEach(clean => clean()); vi.restoreAllMocks(); });
function setup(topic: "file-bitmap" | "disk-rotation" | "disk-seek" = "file-bitmap") {
  const root = document.createElement("section");
  const iframe = document.createElement("iframe"); iframe.className = "supplemental-html-demo";
  root.append(iframe); document.body.append(root);
  const sends = vi.spyOn(iframe.contentWindow!, "postMessage");
  const wrapper = mount(DiskLearningView, { props: { topic, sourceRoot: root } });
  cleanups.push(() => { wrapper.unmount(); root.remove(); });
  const receive = async (data: unknown, source: Window | null = iframe.contentWindow) => {
    window.dispatchEvent(new MessageEvent("message", { source, data })); await flushPromises();
  };
  const open = async () => { await flushPromises(); expect(wrapper.get(".disk-entry").attributes("aria-expanded")).toBe("true"); };
  return { wrapper, iframe, sends, receive, open };
}
describe("optional 3D stays attached to the existing school lesson", () => {
  it("shows the real seek position while retaining the original judgement gate and sender", async () => {
    const { wrapper, receive, open, sends } = setup("disk-seek");
    const seek = { type: DISK_SCENE_STATE, topic: "disk-seek", visible: false,
      algorithm: "FCFS", position: 0, path: [72,98,220,37,122,14,124,65,82], distance: 0 };
    await receive(seek); await open(); sends.mockClear();
    const next = () => wrapper.findAll("button").find(b => b.text() === "服务下一请求 →")!;
    expect(next().attributes("disabled")).toBeDefined();
    await next().trigger("click"); expect(sends).not.toHaveBeenCalled();
    await receive({ ...seek, visible: true });
    await next().trigger("click");
    expect(sends).toHaveBeenLastCalledWith({ type: DISK_SCENE_CONTROL, topic: "disk-seek", action: "next" }, "*");
    await receive({ ...seek, visible: true, position: 1, distance: 26 });
    expect(wrapper.get(".disk-clock").text()).toContain("磁道 98");
    expect(wrapper.get(".disk-leg").text()).toContain("72 → 98");
    await receive({ ...seek, visible: true, position: 8, distance: 710 });
    expect(next().attributes("disabled")).toBeDefined();
  });
  it("opens automatically and mounts only after a valid snapshot", async () => {
    const { wrapper, receive, open } = setup();
    await receive(structure, window);
    expect(wrapper.find("[data-test-scene]").exists()).toBe(false);
    await open(); expect(wrapper.text()).toContain("正在打开");
    await receive(structure);
    expect(wrapper.get("[data-test-scene] span").text()).toBe("10");
    await receive({ ...structure, surfaces: 8 });
    expect(wrapper.get("[data-test-scene] span").text()).toBe("8");
    await wrapper.get(".disk-entry").trigger("click");
    expect(wrapper.find("[data-test-scene]").exists()).toBe(false);
  });
  it("keeps controls disabled for a legacy frame with an unavailable model", async () => {
    const { wrapper, receive, open, sends } = setup("disk-rotation");
    await receive(rotation); await open(); sends.mockClear();
    const next = () => wrapper.findAll("button").find(b => b.text() === "下一毫秒 →")!;
    expect(next().attributes("disabled")).toBeDefined();
    await next().trigger("click"); expect(sends).not.toHaveBeenCalled();
    await receive({ ...rotation, visible: true });
    expect(next().attributes("disabled")).toBeUndefined();
    await next().trigger("click");
    expect(sends).toHaveBeenLastCalledWith({ type: DISK_SCENE_CONTROL, topic: "disk-rotation", action: "next" }, "*");
    await receive({ ...rotation, visible: true, cursor: 1, sectorUnder: 2, phase: "process" });
    expect(wrapper.get(".disk-clock").text()).toContain("1 ms");
    expect(wrapper.get(".disk-clock").text()).toContain("CPU处理A");
  });
  it("leaves the original diagram available when WebGL fails and disposes the renderer on close", async () => {
    const { wrapper, iframe, receive, open } = setup();
    await receive(structure); await open();
    await wrapper.get("[data-test-scene] button").trigger("click");
    expect(wrapper.text()).toContain("可以返回原来的二维图解继续学习");
    expect(wrapper.find("[data-test-scene]").exists()).toBe(false);
    expect(iframe.isConnected).toBe(true);
    await wrapper.get(".disk-entry").trigger("click");
    expect(wrapper.text()).toBe("查看三维视图＋");
  });
});
