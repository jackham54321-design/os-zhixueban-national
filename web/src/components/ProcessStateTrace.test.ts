import { mount } from "@vue/test-utils";
import { describe, expect, it } from "vitest";
import ProcessStateTrace from "./ProcessStateTrace.vue";

describe("ProcessStateTrace", () => {
  it("requires dispatch after IO completion even when the CPU is free", async () => {
    const wrapper = mount(ProcessStateTrace);
    const buttons = wrapper.findAll(".process-events button");
    expect(wrapper.get("[aria-current=step]").text()).toContain("就绪");
    await buttons[0]!.trigger("click");
    expect(wrapper.get("[aria-current=step]").text()).toContain("运行");
    await buttons[1]!.trigger("click");
    expect(wrapper.get("[aria-current=step]").text()).toContain("阻塞");
    await buttons[2]!.trigger("click");
    expect(wrapper.get("[aria-current=step]").text()).toContain("就绪");
    expect((wrapper.get("input").element as HTMLInputElement).checked).toBe(true);
    await buttons[0]!.trigger("click");
    await buttons[3]!.trigger("click");
    expect(wrapper.get("[aria-current=step]").text()).toContain("就绪");
    await wrapper.get("input").setValue(false);
    expect(buttons[0]!.attributes("disabled")).toBeDefined();
    wrapper.unmount();
  });
});
