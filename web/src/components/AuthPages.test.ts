import { ApiError } from "../api";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { flushPromises, mount } from "@vue/test-utils";
import * as api from "../api";
import AdminRolePage from "./AdminRolePage.vue";
import LoginPage from "./LoginPage.vue";
import PasswordResetPage from "./PasswordResetPage.vue";
import RegisterPage from "./RegisterPage.vue";

vi.mock("../api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../api")>();
  return {
    ...actual,
    loginAccount: vi.fn(),
    sendPasswordResetCode: vi.fn(),
    confirmPasswordReset: vi.fn(),
    sendVerificationCode: vi.fn(),
    registerAccount: vi.fn(),
    grantRole: vi.fn()
  };
});

const mockedApi = vi.mocked(api, { partial: true });

describe("LoginPage", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("keeps login and password recovery available while hiding registration", async () => {
    const wrapper = mount(LoginPage);
    expect(wrapper.text()).not.toContain("注册学习者账号");
    expect(wrapper.find("#login-email").exists()).toBe(true);
    await wrapper.findAll("button").find(button => button.text().includes("忘记密码"))?.trigger("click");
    expect(wrapper.emitted("open-password-reset")).toHaveLength(1);
  });

  it("emits authenticated with token after successful login", async () => {
    mockedApi.loginAccount = vi.fn().mockResolvedValue({
      user_id: "u1",
      email: "a@b.c",
      access_token: "tos_abc",
      expires_at: "2026-01-01T00:00:00Z"
    });
    const wrapper = mount(LoginPage);
    await wrapper.find("#login-email").setValue("a@b.c");
    await wrapper.find("#login-password").setValue("password123");
    await wrapper.find("form").trigger("submit.prevent");
    await flushPromises();
    const emitted = wrapper.emitted("authenticated");
    expect(emitted).toBeTruthy();
    expect(emitted?.[0][0]).toBe("tos_abc");
    expect(mockedApi.loginAccount).toHaveBeenCalledWith({
      email: "a@b.c",
      password: "password123"
    });
  });

  it("shows error on invalid credentials and does not emit", async () => {
    mockedApi.loginAccount = vi.fn().mockRejectedValue(
      new (await import("../api")).ApiError(401, "invalid_email_or_password", {})
    );
    const wrapper = mount(LoginPage);
    await wrapper.find("#login-email").setValue("a@b.c");
    await wrapper.find("#login-password").setValue("bad");
    await wrapper.find("form").trigger("submit.prevent");
    await flushPromises();
    expect(wrapper.find(".inline-error").exists()).toBe(true);
    expect(wrapper.emitted("authenticated")).toBeUndefined();
  });

  it("explains that login survives a refresh only within the current tab", () => {
    const wrapper = mount(LoginPage);

    expect(wrapper.text()).toContain("当前标签页");
    expect(wrapper.text()).toContain("刷新页面后仍可继续");
    expect(wrapper.text()).not.toContain("只保存在当前页面内存");
  });

  it("turns a stale stored-token error into login guidance", () => {
    const wrapper = mount(LoginPage, {
      props: { errorMessage: "invalid_access_token" }
    });

    expect(wrapper.get("[role='alert']").text()).toBe(
      "登录状态已失效，请重新登录"
    );
    expect(wrapper.text()).not.toContain("invalid_access_token");
  });
});

describe("RegisterPage", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("sends code first, then registers and emits authenticated", async () => {
    mockedApi.sendVerificationCode = vi.fn().mockResolvedValue(undefined);
    mockedApi.registerAccount = vi.fn().mockResolvedValue({
      user_id: "u2",
      email: "n@b.c",
      scope_type: "course",
      scope_id: "c1",
      access_token: "tos_reg",
      expires_at: "2026-01-01T00:00:00Z"
    });
    const wrapper = mount(RegisterPage);
    await wrapper.find("#register-email").setValue("n@b.c");
    expect(wrapper.find("#register-code").exists()).toBe(true);
    await wrapper.find("button.secondary-action").trigger("click");
    await flushPromises();
    expect(mockedApi.sendVerificationCode).toHaveBeenCalledWith("n@b.c");
    await wrapper.find("#register-code").setValue("123456");
    await wrapper.find("#register-password").setValue("Password123!");
    await wrapper.find("#register-password-repeat").setValue("Password123!");
    await wrapper.find("form").trigger("submit.prevent");
    await flushPromises();
    const emitted = wrapper.emitted("authenticated");
    expect(emitted).toBeTruthy();
    expect(emitted?.[0][0]).toBe("tos_reg");
    expect(mockedApi.registerAccount).toHaveBeenCalledWith({
      email: "n@b.c",
      email_code: "123456",
      password: "Password123!",
      course_code: "OS-PILOT"
    });
  });

  it("states the complete password rule before registration", () => {
    const wrapper = mount(RegisterPage);

    expect(wrapper.text()).toContain("至少 8 位");
    expect(wrapper.text()).toContain("大写字母");
    expect(wrapper.text()).toContain("小写字母");
    expect(wrapper.text()).toContain("数字");
    expect(wrapper.text()).toContain("特殊字符");
  });

  it("shows the password field validation reason instead of a raw 422", async () => {
    mockedApi.sendVerificationCode = vi.fn().mockResolvedValue(undefined);
    mockedApi.registerAccount = vi.fn().mockRejectedValue(
      new ApiError(422, "request_validation_error", {
        validation_issues: [
          {
            type: "value_error",
            loc: ["body", "password"],
            msg: "Value error, 密码必须包含特殊字符"
          }
        ]
      })
    );
    const wrapper = mount(RegisterPage);
    await wrapper.find("#register-email").setValue("n@b.c");
    await wrapper.find("button.secondary-action").trigger("click");
    await flushPromises();
    await wrapper.find("#register-code").setValue("123456");
    await wrapper.find("#register-password").setValue("Password1!");
    await wrapper.find("#register-password-repeat").setValue("Password1!");
    await wrapper.find("form").trigger("submit.prevent");
    await flushPromises();

    expect(wrapper.get(".inline-error").text()).toBe(
      "密码必须包含特殊字符"
    );
    expect(wrapper.text()).not.toContain("注册失败：422");
  });
});

describe("PasswordResetPage", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("sends an email code then resets without exposing a password", async () => {
    mockedApi.sendPasswordResetCode = vi.fn().mockResolvedValue(undefined);
    mockedApi.confirmPasswordReset = vi.fn().mockResolvedValue(undefined);
    const wrapper = mount(PasswordResetPage);
    await wrapper.find("#password-reset-email").setValue(" teacher@example.com ");
    await wrapper.find("form").trigger("submit.prevent");
    await flushPromises();
    expect(mockedApi.sendPasswordResetCode).toHaveBeenCalledWith("teacher@example.com");
    await wrapper.find("#password-reset-code").setValue("123456");
    await wrapper.find("#password-reset-password").setValue("N3w!Secret9");
    await wrapper.find("#password-reset-repeat").setValue("N3w!Secret9");
    await wrapper.find("form").trigger("submit.prevent");
    await flushPromises();
    expect(mockedApi.confirmPasswordReset).toHaveBeenCalledWith({
      email: "teacher@example.com", email_code: "123456", new_password: "N3w!Secret9"
    });
    expect(wrapper.text()).not.toContain("N3w!Secret9");
  });
});

describe("AdminRolePage", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("calls grantRole with teacher role and writes to history", async () => {
    mockedApi.grantRole = vi.fn().mockResolvedValue({
      user_id: "u3",
      email: "t@b.c",
      role: "teacher",
      scope_type: "course",
      scope_id: "c1"
    });
    const wrapper = mount(AdminRolePage, { props: { accessToken: "tok" } });
    await wrapper.find("#admin-email").setValue("t@b.c");
    await wrapper.find("#admin-scope").setValue("c1");
    await wrapper.find("form").trigger("submit.prevent");
    await flushPromises();
    expect(mockedApi.grantRole).toHaveBeenCalledWith(
      { email: "t@b.c", role: "teacher", scope_type: "course", scope_id: "c1" },
      "tok"
    );
    expect(wrapper.find('[data-test="grant-history"]').exists()).toBe(true);
  });

  it("shows user_not_found error", async () => {
    mockedApi.grantRole = vi.fn().mockRejectedValue(
      new (await import("../api")).ApiError(404, "user_not_found", {})
    );
    const wrapper = mount(AdminRolePage, { props: { accessToken: "tok" } });
    await wrapper.find("#admin-email").setValue("missing@b.c");
    await wrapper.find("#admin-scope").setValue("c1");
    await wrapper.find("form").trigger("submit.prevent");
    await flushPromises();
    expect(wrapper.find(".inline-error").text()).toContain("没有找到");
  });

  it.each([
    ["course_scope_not_found", "课程范围不存在或已停用"],
    ["admin_role_requires_system_scope", "管理员角色只能授予系统作用域"]
  ])("shows a readable message for %s", async (code, message) => {
    mockedApi.grantRole = vi.fn().mockRejectedValue(
      new (await import("../api")).ApiError(400, code, {})
    );
    const wrapper = mount(AdminRolePage, { props: { accessToken: "tok" } });
    await wrapper.find("#admin-email").setValue("target@b.c");
    await wrapper.find("#admin-scope").setValue("course-id");
    await wrapper.find("form").trigger("submit.prevent");
    await flushPromises();

    expect(wrapper.get(".inline-error").text()).toContain(message);
  });

  it("blocks a course-scoped grant until a course id is provided", async () => {
    mockedApi.grantRole = vi.fn();
    const wrapper = mount(AdminRolePage, { props: { accessToken: "tok" } });
    await wrapper.find("#admin-email").setValue("t@b.c");

    await wrapper.find("form").trigger("submit.prevent");
    await flushPromises();

    expect(mockedApi.grantRole).not.toHaveBeenCalled();
    expect(wrapper.get(".inline-error").text()).toContain("课程范围 ID");
  });

  it("keeps admin grants system-scoped", async () => {
    const wrapper = mount(AdminRolePage, { props: { accessToken: "tok" } });

    await wrapper.find("#admin-role").setValue("admin");
    await flushPromises();

    expect((wrapper.get("#admin-scope-type").element as HTMLSelectElement).value)
      .toBe("system");
    expect(wrapper.find("#admin-scope").exists()).toBe(false);
  });
});
