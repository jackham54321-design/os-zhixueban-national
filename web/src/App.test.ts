import { flushPromises, mount } from "@vue/test-utils";
import { defineComponent, ref } from "vue";
import { beforeEach, describe, expect, it, vi } from "vitest";

import * as api from "./api";
import App from "./App.vue";
import { registerAppLeaveGuard } from "./appLeaveGuard";
import { readReaderCheckpoint, saveReaderCheckpoint } from "./readerCheckpointSession";
import {
  loadRemediationRecoveryHint,
  saveRemediationRecoveryHint
} from "./components/remediationRecovery";

vi.mock("./api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("./api")>();
  return {
    ...actual,
    loadPilotOnboarding: vi.fn(),
    loadAccountSession: vi.fn(),
    loadSystemState: vi.fn(),
    postLogout: vi.fn(),
    withdrawPilotConsent: vi.fn(),
    readStoredPilotToken: vi.fn(),
    storePilotToken: vi.fn()
  };
});

const mockedApi = vi.mocked(api, { partial: true });

vi.mock("./components/FusionMasthead.vue", () => ({ default: { template: "<header />" } }));

describe("App account session", () => {
  it("keeps an unsaved child mounted when account actions are refused", async () => {
    mockedApi.loadAccountSession = vi.fn().mockResolvedValue({ roles: ["student"] });
    mockedApi.loadPilotOnboarding = vi.fn().mockResolvedValue({
      policy: {}, status: { roles: ["student"], current_consent_granted: true }
    });
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    const UnsavedWork = defineComponent({
      setup() {
        const response = ref("");
        registerAppLeaveGuard(() => !response.value || window.confirm("未保存的作答"));
        return { response };
      },
      template: '<textarea v-model="response" data-test="unsaved-response" />'
    });
    const wrapper = mount(App, { global: { stubs: {
      StudentWorkspace: UnsavedWork,
      PilotAccessGate: { template: '<div><slot name="account-controls" /><slot /></div>' },
      ChangePasswordPage: { template: '<div data-test="password-page" />' }
    } } });
    await flushPromises();
    await wrapper.get('[data-test="unsaved-response"]').setValue("尚未保存的解题过程");
    for (const label of ["修改密码", "退出登录"]) {
      await wrapper.findAll("button").find(button => button.text() === label)!.trigger("click");
      await flushPromises();
      expect((wrapper.get('[data-test="unsaved-response"]').element as HTMLTextAreaElement).value)
        .toBe("尚未保存的解题过程");
      expect(wrapper.find('[data-test="password-page"]').exists()).toBe(false);
    }
    expect(mockedApi.postLogout).not.toHaveBeenCalled();
    confirm.mockReturnValue(true);
    await wrapper.findAll("button").find(button => button.text() === "修改密码")!.trigger("click");
    expect(wrapper.find('[data-test="password-page"]').exists()).toBe(true);
    wrapper.unmount();
  });
  it("clears classroom responses after a successful consent withdrawal", async () => {
    vi.spyOn(window, "confirm").mockReturnValue(true);
    mockedApi.loadAccountSession = vi.fn().mockResolvedValue({ roles: ["student"] });
    mockedApi.loadPilotOnboarding = vi.fn().mockResolvedValue({
      policy: { version: "privacy-notice-v2", policy_sha256: "a".repeat(64), document: "学习服务与隐私说明" },
      status: { roles: ["student"], current_consent_granted: true, latest_consent_decision: "granted", deletion_request_status: null }
    });
    mockedApi.withdrawPilotConsent = vi.fn().mockResolvedValue({ consent_decision: "withdrawn", deletion_request_id: "owned-test-request", deletion_request_status: "pending" });
    const wrapper = mount(App, { global: { stubs: { StudentWorkspace: true } } });
    await flushPromises();
    saveReaderCheckpoint("course:version:point", "checkpoint", "question", { selected: "A", reflection: "test reflection", submitted: false });
    wrapper.findComponent({ name: "PilotAccessGate" }).vm.$emit("withdraw");
    await flushPromises();
    expect(mockedApi.withdrawPilotConsent).toHaveBeenCalled();
    expect(readReaderCheckpoint("course:version:point", "checkpoint", "question")).toBeUndefined();
    wrapper.unmount();
  });
  beforeEach(() => {
    vi.clearAllMocks();
    sessionStorage.clear();
    mockedApi.readStoredPilotToken = vi.fn().mockReturnValue("teacher-token");
    mockedApi.loadSystemState = vi.fn().mockResolvedValue({
      live: { status: "ok", version: "test" },
      ready: { status: "ready" },
      capabilities: {
        content: {
          assets_configured: true,
          assets_exist: true,
          workbook_configured: true,
          workbook_exists: true
        },
        runtime: {
          database_kind: "postgresql",
          model_provider: "disabled",
          model_ready: false,
          security_ready: true
        }
      }
    });
    mockedApi.loadPilotOnboarding = vi.fn().mockResolvedValue({
      policy: { policy_id: "policy", policy_version: "1" },
      status: {
        current_consent_granted: true,
        roles: ["teacher"]
      }
    });
    mockedApi.loadAccountSession = vi.fn().mockResolvedValue({
      user_id: "teacher-user",
      email: "teacher@example.com",
      roles: ["teacher"]
    });
    mockedApi.postLogout = vi.fn().mockResolvedValue(undefined);
  });

  it("lets a teacher end the server and browser session", async () => {
    saveRemediationRecoveryHint({
      version: 1,
      course: {
        courseId: "course-a",
        courseTitle: "账号 A 的课程",
        contentVersionId: "version-a"
      },
      stage: {
        sourceId: "stage-a",
        stageOrder: 1,
        chapter: "账号 A 的章节",
        objective: "账号 A 的目标"
      },
      sessionId: "session-a",
      stageAttemptId: "attempt-a"
    });
    const wrapper = mount(App, {
      global: {
        stubs: {
          AdminRolePage: true,
          ChangePasswordPage: true,
          LoginPage: true,
          PilotAccessGate: {
            template: '<div data-test="pilot-gate"><slot name="account-controls" /><slot /></div>'
          },
          RegisterPage: true,
          StudentWorkspace: true,
          TeacherWorkspace: true
        }
      }
    });
    await flushPromises();

    const logout = wrapper
      .findAll("button")
      .find((button) => button.text() === "退出登录");
    expect(logout).toBeDefined();
    expect(logout!.classes()).toContain("account-danger-action");

    await logout!.trigger("click");
    await flushPromises();

    expect(mockedApi.postLogout).toHaveBeenCalledWith("teacher-token");
    expect(mockedApi.storePilotToken).toHaveBeenLastCalledWith("");
    expect(loadRemediationRecoveryHint()).toBeNull();
  });

  it("restores and relogs an admin without pilot endpoints or stale logout notices", async () => {
    mockedApi.readStoredPilotToken = vi.fn().mockReturnValue("admin-token");
    mockedApi.loadAccountSession = vi.fn().mockResolvedValue({
      user_id: "admin-user",
      email: "admin@example.com",
      roles: ["admin"]
    });

    const wrapper = mount(App, {
      global: {
        stubs: {
          AdminRolePage: { template: '<div data-test="admin-console" />' },
          ChangePasswordPage: true,
          LoginPage: true,
          PilotAccessGate: true,
          RegisterPage: true,
          StudentWorkspace: true,
          TeacherWorkspace: true
        }
      }
    });
    await flushPromises();

    expect(mockedApi.loadAccountSession).toHaveBeenCalledWith("admin-token");
    expect(mockedApi.loadPilotOnboarding).not.toHaveBeenCalled();
    expect(mockedApi.storePilotToken).not.toHaveBeenCalledWith("");
    expect(wrapper.find("[data-test='admin-console']").exists()).toBe(true);
    await wrapper.findAll("button").find(button => button.text() === "退出登录")!.trigger("click");
    await flushPromises();
    wrapper.findComponent({ name: "LoginPage" }).vm.$emit("authenticated", "new-admin-token", {
      roles: ["admin"], email: "admin@example.com", access_token: "new-admin-token"
    });
    await flushPromises();
    expect(wrapper.find("[data-test='admin-console']").exists()).toBe(true);
    expect(wrapper.text()).toContain("登录成功。");
    expect(wrapper.text()).not.toContain("已退出登录");
    expect(mockedApi.loadPilotOnboarding).not.toHaveBeenCalled();
    wrapper.unmount();
  });

  it("rejects a fresh login that has no student teacher or admin role", async () => {
    mockedApi.readStoredPilotToken = vi.fn().mockReturnValue("");
    saveRemediationRecoveryHint({
      version: 1,
      course: {
        courseId: "course-old",
        courseTitle: "旧账号课程",
        contentVersionId: "version-old"
      },
      stage: {
        sourceId: "stage-old",
        stageOrder: 1,
        chapter: "旧账号章节",
        objective: "旧账号目标"
      },
      sessionId: "session-old",
      stageAttemptId: "attempt-old"
    });
    const wrapper = mount(App, {
      global: {
        stubs: {
          AdminRolePage: true,
          ChangePasswordPage: true,
          LoginPage: {
            template: '<button data-test="unsupported-login" @click="$emit(\'authenticated\', \'preview-token\', { roles: [\'content_previewer\'] })">login</button>'
          },
          PilotAccessGate: true,
          RegisterPage: true,
          StudentWorkspace: true,
          TeacherWorkspace: true
        }
      }
    });
    await flushPromises();

    await wrapper.find("[data-test='unsupported-login']").trigger("click");
    await flushPromises();

    expect(mockedApi.storePilotToken).not.toHaveBeenCalledWith("preview-token");
    expect(mockedApi.storePilotToken).toHaveBeenLastCalledWith("");
    expect(loadRemediationRecoveryHint()).toBeNull();
    expect(wrapper.find("[data-test='unsupported-login']").exists()).toBe(true);
  });

  it("reports an ordinary login as login rather than account creation", async () => {
    mockedApi.readStoredPilotToken = vi.fn().mockReturnValue("");
    const wrapper = mount(App, {
      global: {
        stubs: {
          AdminRolePage: true,
          ChangePasswordPage: true,
          LoginPage: {
            template: `<button data-test="login" @click="$emit('authenticated', 'student-token', {
              user_id: 'student-user',
              email: 'student@example.com',
              access_token: 'student-token',
              expires_at: '2099-01-01T00:00:00Z',
              roles: ['student']
            })">login</button>`
          },
          PilotAccessGate: {
            props: ["successMessage"],
            template: '<div data-test="login-message">{{ successMessage }}</div>'
          },
          RegisterPage: true,
          StudentWorkspace: true,
          TeacherWorkspace: true
        }
      }
    });
    await flushPromises();

    await wrapper.get("[data-test='login']").trigger("click");
    await flushPromises();

    expect(wrapper.get("[data-test='login-message']").text()).toBe("登录成功。");
    expect(wrapper.text()).not.toContain("账号已创建");
  });
});
