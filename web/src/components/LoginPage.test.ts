import { flushPromises, mount } from "@vue/test-utils";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { loginAccount } from "../api";
import LoginPage from "./LoginPage.vue";

vi.mock("../api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../api")>();
  return {
    ...actual,
    loginAccount: vi.fn()
  };
});

describe("LoginPage normal course login", () => {
  beforeEach(() => {
    vi.mocked(loginAccount).mockReset().mockResolvedValue({
      user_id: "local-user", email: "course@example.invalid",
      access_token: "synthetic-token", expires_at: "2026-12-04T00:00:00Z", roles: ["student", "teacher"]
    });
  });

  it("uses the same email login for students and teachers without an access-code panel", async () => {
    const wrapper = mount(LoginPage);
    await wrapper.get("#login-email").setValue("course@example.invalid");
    await wrapper.get("#login-password").setValue("synthetic-password");
    await wrapper.get("form").trigger("submit");
    await flushPromises();

    expect(loginAccount).toHaveBeenCalledWith({ email: "course@example.invalid", password: "synthetic-password" });
    expect(wrapper.emitted("authenticated")?.[0]?.[0]).toBe(
      "synthetic-token"
    );
    expect(wrapper.find(".review-access-panel").exists()).toBe(false);
    expect(wrapper.text()).not.toContain("访问码");
  });
});
