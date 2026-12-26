import { mount } from "@vue/test-utils";
import { ref } from "vue";
import { afterEach, describe, expect, it, vi } from "vitest";
import SaveVideoDemo from "./SaveVideoDemo.vue";
import { motionEnabledKey } from "../uiPreferences";

describe("SaveVideoDemo", () => {
  afterEach(() => vi.useRealTimers());
  it("denies writing before hardware and keeps manual steps available with motion off", async () => {
    const motion = ref(false);
    const wrapper = mount(SaveVideoDemo, { global: { provide: { [motionEnabledKey as symbol]: motion } } });
    await wrapper.findAll(".save-destinations button")[1]!.trigger("click");
    expect(wrapper.findAll(".save-controls button")[0]!.attributes("disabled")).toBeDefined();
    await wrapper.findAll(".save-controls button")[2]!.trigger("click");
    expect(wrapper.get(".save-explanation").text()).toContain("存储设备不执行这次写入");
    expect(wrapper.get(".save-actor.active").text()).toContain("操作系统");
    wrapper.unmount();
  });
  it("stops playback at the end and immediately when global motion is disabled", async () => {
    vi.useFakeTimers();
    const motion = ref(true);
    const wrapper = mount(SaveVideoDemo, { global: { provide: { [motionEnabledKey as symbol]: motion } } });
    await wrapper.findAll(".save-controls button")[0]!.trigger("click");
    await vi.advanceTimersByTimeAsync(1600);
    expect(wrapper.get(".save-explanation").text()).toContain("操作系统接到写入请求");
    motion.value = false;
    await wrapper.vm.$nextTick();
    await vi.advanceTimersByTimeAsync(5000);
    expect(wrapper.get(".save-explanation").text()).toContain("操作系统接到写入请求");
    motion.value = true;
    await wrapper.vm.$nextTick();
    await wrapper.findAll(".save-controls button")[0]!.trigger("click");
    await vi.advanceTimersByTimeAsync(5000);
    expect(wrapper.get(".save-explanation").text()).toContain("保存结果回到应用");
    expect(wrapper.findAll(".save-controls button")[0]!.attributes("aria-pressed")).toBe("false");
    wrapper.unmount();
  });
  it("pauses without resetting when its reading panel is hidden", async () => {
    vi.useFakeTimers();
    const wrapper = mount(SaveVideoDemo);
    await wrapper.findAll(".save-controls button")[0]!.trigger("click");
    await vi.advanceTimersByTimeAsync(1600);
    await wrapper.setProps({ active: false });
    await vi.advanceTimersByTimeAsync(5000);
    expect(wrapper.get(".save-explanation").text()).toContain("操作系统接到写入请求");
    expect(wrapper.findAll(".save-controls button")[0]!.attributes("aria-pressed")).toBe("false");
    wrapper.unmount();
  });
});
