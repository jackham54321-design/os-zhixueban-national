import { flushPromises, mount } from "@vue/test-utils";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { createMemoryHistory, createRouter } from "vue-router";
import App from "./App.vue";
import * as api from "./api";
import { registerAppLeaveGuard } from "./appLeaveGuard";
import { beforeRouteReload } from "./routeRecovery";

vi.mock("./api", async original => ({
  ...await original<typeof import("./api")>(),
  loadAccountSession: vi.fn(), loadPilotOnboarding: vi.fn(), loadSystemState: vi.fn(),
  readStoredPilotToken: vi.fn(), storePilotToken: vi.fn(), postLogout: vi.fn()
}));
const mocked = vi.mocked(api);

async function entry(path = "/", leaveGuard?: () => boolean) {
  const router = createRouter({ history: createMemoryHistory(), routes: [
    { path: "/", name: "public-home", component: { template: "<h1>公开首页</h1>" } },
    { path: "/welcome", name: "public-welcome", component: { template: "<h1>展示首页</h1>" } },
    { path: "/try/:slug", name: "public-demo", component: { template: "<h1>分享体验</h1>" } },
    { path: "/learn", name: "learning-home", component: { template: "<h1>学习台</h1>" } },
    { path: "/learn/points/:pointId", name: "knowledge-point", component: { template: "<h1>分享课程</h1>" } }
  ] });
  await router.push(path); await router.isReady();
  const wrapper = mount(App, { global: { plugins: [router], stubs: {
    StudentWorkspace: {
      setup: () => { if (leaveGuard) registerAppLeaveGuard(leaveGuard); },
      template: '<section data-role="student"><RouterView /></section>'
    },
    TeacherWorkspace: { template: '<section data-role="teacher">教师工作台</section>' },
    AdminRolePage: { template: '<section data-role="admin">管理工作台</section>' },
    PilotAccessGate: { template: '<main><slot name="account-controls"/><slot /></main>' }
  } } });
  return { wrapper, router };
}

beforeEach(() => {
  vi.resetAllMocks(); localStorage.clear();
  mocked.readStoredPilotToken.mockReturnValue("local-test-session");
  mocked.loadAccountSession.mockResolvedValue({ user_id: "student-a", email: null, roles: ["student"] });
  mocked.loadPilotOnboarding.mockResolvedValue({ policy: {} as api.PilotPolicy, status: { roles: ["student"], current_consent_granted: true } as api.PilotStatus });
  mocked.loadSystemState.mockResolvedValue({ live: { status: "ok" }, ready: { status: "ready" }, capabilities: {
    content: { workbook_configured: true, workbook_exists: true, assets_configured: true, assets_exist: true },
    runtime: { database_kind: "postgresql", model_ready: false, model_provider: "disabled", security_ready: true }
  } as api.Capabilities });
});

describe("formal home and deep-link session behavior", () => {
  it("only switches among granted workspaces and honors a cancelled navigation first", async () => {
    const roles = ["student", "teacher", "admin"];
    mocked.loadAccountSession.mockResolvedValue({ user_id: "student-a", email: null, roles });
    mocked.loadPilotOnboarding.mockResolvedValue({ policy: {} as api.PilotPolicy, status: {
      roles, current_consent_granted: false, learning_access_allowed: true, latest_consent_decision: null,
      deletion_request_status: null
    } });
    const { wrapper, router } = await entry("/learn/points/KP-03-007?courseId=one");
    await flushPromises();
    const views = wrapper.findAll(".workspace-views button");
    expect(views.map(button => button.text())).toEqual(["学习视角", "教师视角", "系统管理"]);
    expect(wrapper.get("[data-role='admin']").attributes("hidden")).toBeDefined();
    const release = router.beforeEach(() => false);
    await views[1].trigger("click"); await flushPromises();
    expect(router.currentRoute.value.name).toBe("knowledge-point");
    expect(views[0].attributes("aria-pressed")).toBe("true");
    release();
    await views[1].trigger("click"); await flushPromises();
    expect(router.currentRoute.value.fullPath).toBe("/learn?courseId=one");
    expect(views[1].attributes("aria-pressed")).toBe("true");
    expect(wrapper.get(".learner-view").attributes("hidden")).toBeDefined();
    expect(wrapper.get("[data-role='teacher']").attributes("hidden")).toBeUndefined();
    await views[2].trigger("click"); await flushPromises();
    expect(wrapper.get("[data-role='admin']").attributes("hidden")).toBeUndefined();
    await router.push("/learn/points/KP-03-007?courseId=one"); await flushPromises();
    expect(views[0].attributes("aria-pressed")).toBe("true");
    wrapper.unmount();
  });
  it("honors unsaved-answer guards before manual route recovery and removes its listener on unmount", async () => {
    const guard = vi.fn(() => false);
    const { wrapper } = await entry("/learn", guard); await flushPromises();
    expect(window.dispatchEvent(new Event(beforeRouteReload, { cancelable: true }))).toBe(false);
    expect(guard).toHaveBeenCalledOnce();
    expect(mocked.storePilotToken).not.toHaveBeenCalledWith("");
    wrapper.unmount();
    expect(window.dispatchEvent(new Event(beforeRouteReload, { cancelable: true }))).toBe(true);
  });
  it("keeps anonymous visitors on the public home without checking a missing session", async () => {
    mocked.readStoredPilotToken.mockReturnValue("");
    const { wrapper, router } = await entry(); await flushPromises();
    expect(router.currentRoute.value.path).toBe("/");
    expect(mocked.loadAccountSession).not.toHaveBeenCalled(); wrapper.unmount();
  });
  it.each([["student"], ["teacher"], ["admin"], ["student", "teacher", "admin"]])("restores permitted roles without manufacturing a student role: %j", async (...roles) => {
    mocked.loadAccountSession.mockResolvedValue({ user_id: "role-user", email: null, roles });
    mocked.loadPilotOnboarding.mockResolvedValue({ policy: {} as api.PilotPolicy, status: { roles, current_consent_granted: true, latest_consent_decision: "granted", deletion_request_status: null } });
    const { wrapper, router } = await entry(); await flushPromises();
    expect(router.currentRoute.value.path).toBe("/learn");
    for (const role of ["student", "teacher", "admin"]) expect(wrapper.find(`[data-role="${role}"]`).exists()).toBe(roles.includes(role));
    if (roles.length === 1 && roles[0] === "admin") expect(mocked.loadPilotOnboarding).not.toHaveBeenCalled();
    wrapper.unmount();
  });
  it("always allows the explicit showcase and public share to open directly", async () => {
    for (const path of ["/welcome", "/try/process-states?source=share#independent-question"]) {
      const { wrapper, router } = await entry(path); await flushPromises();
      expect(router.currentRoute.value.fullPath).toBe(path);
      expect(mocked.loadAccountSession).not.toHaveBeenCalled(); wrapper.unmount();
    }
  });
  it("clears an expired session but keeps public content available", async () => {
    mocked.loadAccountSession.mockRejectedValue(new api.ApiError(401, "invalid_access_token", {}));
    const { wrapper, router } = await entry(); await flushPromises();
    expect(router.currentRoute.value.path).toBe("/");
    expect(wrapper.text()).toContain("公开首页");
    expect(mocked.storePilotToken).toHaveBeenCalledWith(""); wrapper.unmount();
  });
  it("does not clear credentials or assume a role on a network failure, and offers a retry", async () => {
    mocked.loadAccountSession.mockRejectedValueOnce(new TypeError("network unavailable"));
    const { wrapper, router } = await entry(); await flushPromises();
    expect(router.currentRoute.value.path).toBe("/");
    expect(mocked.storePilotToken).not.toHaveBeenCalledWith("");
    expect(wrapper.get(".home-session-state").text()).toContain("暂时无法确认");
    await wrapper.get(".home-session-state button").trigger("click"); await flushPromises();
    expect(router.currentRoute.value.path).toBe("/learn"); wrapper.unmount();
  });
  it("ignores a delayed root check after navigation to a share", async () => {
    let resolve!: (value: api.AccountSession) => void;
    mocked.loadAccountSession.mockReturnValueOnce(new Promise(done => { resolve = done; }));
    const { wrapper, router } = await entry();
    await router.push("/try/cpu-scheduling?source=shared#independent-question");
    resolve({ user_id: "old-request", email: null, roles: ["student"] }); await flushPromises();
    expect(router.currentRoute.value.fullPath).toBe("/try/cpu-scheduling?source=shared#independent-question");
    expect(mocked.loadPilotOnboarding).not.toHaveBeenCalled(); wrapper.unmount();
  });
  it("preserves course, version, path and hash when a protected link restores its session", async () => {
    const path = "/learn/points/KP-01?courseId=course-a&stageId=stage-a&pathType=exam_408&version=version-a#checkpoint-2";
    const { wrapper, router } = await entry(path); await flushPromises();
    expect(router.currentRoute.value.fullPath).toBe(path);
    expect(wrapper.find('[data-role="student"]').exists()).toBe(true); wrapper.unmount();
  });
  it("rejects a session with no supported role instead of opening a learner workspace", async () => {
    mocked.loadAccountSession.mockResolvedValue({ user_id: "unsupported", email: null, roles: ["content_previewer"] });
    const { wrapper, router } = await entry(); await flushPromises();
    expect(router.currentRoute.value.path).toBe("/");
    expect(wrapper.find('[data-role="student"]').exists()).toBe(false);
    expect(mocked.loadPilotOnboarding).not.toHaveBeenCalled(); wrapper.unmount();
  });
});
