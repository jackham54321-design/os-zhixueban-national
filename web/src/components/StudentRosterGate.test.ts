import { flushPromises, mount } from "@vue/test-utils";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as api from "../api";
import StudentRosterGate from "./StudentRosterGate.vue";

vi.mock("../api", async (original) => {
  const actual = await original<typeof import("../api")>();
  return { ...actual, bindStudentRoster: vi.fn() };
});

describe("StudentRosterGate", () => {
  beforeEach(() => vi.clearAllMocks());

  it("requires both details and emits only after the binding succeeds", async () => {
    vi.mocked(api.bindStudentRoster).mockResolvedValue();
    const wrapper = mount(StudentRosterGate, {
      props: { accessToken: "synthetic-token", required: true, bound: false },
      slots: { default: "学习页面" }
    });
    expect(wrapper.text()).not.toContain("学习页面");
    await wrapper.get("form").trigger("submit");
    expect(api.bindStudentRoster).not.toHaveBeenCalled();
    await wrapper.get("#roster-name").setValue("示例甲");
    await wrapper.get("#roster-number").setValue("TEST0001");
    await wrapper.get("form").trigger("submit");
    await flushPromises();
    expect(api.bindStudentRoster).toHaveBeenCalledWith("synthetic-token", "TEST0001", "示例甲");
    expect(wrapper.emitted("bound")).toHaveLength(1);
  });

  it("keeps the form open on mismatch and renders the page once bound", async () => {
    vi.mocked(api.bindStudentRoster).mockRejectedValue(new api.ApiError(400, "student_roster_not_matched", {}));
    const wrapper = mount(StudentRosterGate, {
      props: { accessToken: "synthetic-token", required: true, bound: false },
      slots: { default: "学习页面" }
    });
    await wrapper.get("#roster-name").setValue("示例乙");
    await wrapper.get("#roster-number").setValue("TEST0001");
    await wrapper.get("form").trigger("submit");
    await flushPromises();
    expect(wrapper.text()).toContain("当前课程名册暂未匹配");
    expect(wrapper.emitted("bound")).toBeUndefined();
    await wrapper.setProps({ bound: true });
    expect(wrapper.text()).toContain("学习页面");
  });
});
