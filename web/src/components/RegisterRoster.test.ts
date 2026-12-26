import { flushPromises, mount } from "@vue/test-utils";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as api from "../api";
import RegisterPage from "./RegisterPage.vue";

vi.mock("../api", async (original) => {
  const actual = await original<typeof import("../api")>();
  return { ...actual, loadRegistrationPolicy: vi.fn(), registerAccount: vi.fn(), sendVerificationCode: vi.fn() };
});

describe("required roster registration", () => {
  beforeEach(() => {
    vi.stubEnv("VITE_TEACHER_FINAL_PROGRESS", "true");
    vi.clearAllMocks();
    vi.mocked(api.loadRegistrationPolicy).mockResolvedValue({ required: true,
      consent_version: "teacher-progress-v1", policy_sha256: "a".repeat(64), document: "演示说明" });
    vi.mocked(api.sendVerificationCode).mockResolvedValue();
    vi.mocked(api.registerAccount).mockResolvedValue({ user_id: "synthetic", email: "demo@example.invalid",
      access_token: "synthetic-token", scope_type: "course", scope_id: "course",
      expires_at: "2099-01-01", roles: ["student"] });
  });
  afterEach(() => vi.unstubAllEnvs());

  it("shows the notice before collecting name and submits all required evidence", async () => {
    const wrapper = mount(RegisterPage);
    await flushPromises();
    expect(wrapper.text()).toContain("演示说明");
    expect(wrapper.find("#register-name").exists()).toBe(false);
    await wrapper.get('input[type="checkbox"]').setValue(true);
    await wrapper.get("#register-name").setValue("示例甲");
    await wrapper.get("#register-student-number").setValue("TEST0001");
    await wrapper.get("#register-email").setValue("demo@example.invalid");
    await wrapper.get('button[type="button"]').trigger("click");
    await flushPromises();
    await wrapper.get("#register-code").setValue("123456");
    await wrapper.get("#register-password").setValue("DemoPass2026!");
    await wrapper.get("#register-password-repeat").setValue("DemoPass2026!");
    await wrapper.get("form").trigger("submit");
    await flushPromises();
    expect(api.registerAccount).toHaveBeenCalledWith(expect.objectContaining({
      full_name: "示例甲", student_number: "TEST0001", accepted: true,
      consent_version: "teacher-progress-v1", policy_sha256: "a".repeat(64)
    }));
    expect(wrapper.emitted("authenticated")).toHaveLength(1);
  });

  it("does not allow registration when the notice is unavailable", async () => {
    vi.mocked(api.loadRegistrationPolicy).mockRejectedValue(new Error("offline"));
    const wrapper = mount(RegisterPage);
    await flushPromises();
    expect(wrapper.text()).toContain("暂时无法读取注册说明");
    expect(wrapper.get('button[type="submit"]').attributes("disabled")).toBeDefined();
  });
});
