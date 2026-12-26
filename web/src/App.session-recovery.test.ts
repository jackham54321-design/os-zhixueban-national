import { flushPromises, mount, type VueWrapper } from "@vue/test-utils";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createMemoryHistory } from "vue-router";
import App from "./App.vue";
import { loadLearningRecord, storePilotToken } from "./api";
import { createAppRouter } from "./router";
import { installCplusFixtures } from "./test/cplusFixtures";

let wrapper: VueWrapper | undefined;
let failProtected = false;
let nextUser = "local-ui-student";
let candidateStatus = 200;
let candidateConsent = true;
let holdAnswer = false;
let rejectHeldAnswer: ((reason: unknown) => void) | undefined;
const oldToken = "local-ui-fixture-student";
const newToken = "local-ui-recovered-session";

beforeEach(() => {
  sessionStorage.clear(); localStorage.clear(); failProtected = false; nextUser = "local-ui-student"; holdAnswer = false; rejectHeldAnswer = undefined; candidateStatus = 200; candidateConsent = true;
  // jsdom does not implement Web Locks; keep the per-key ordering used by browsers.
  const tails = new Map<string, Promise<unknown>>();
  Object.defineProperty(navigator, "locks", { configurable: true, value: {
    request: <T>(key: string, callback: () => T | Promise<T>) => {
      const result = (tails.get(key) ?? Promise.resolve()).then(callback);
      tails.set(key, result.catch(() => undefined));
      return result;
    }
  } });
  vi.stubGlobal("fetch", vi.fn(() => Promise.reject(new Error("Unexpected external request"))));
  installCplusFixtures("student", "normal");
  const fixtureFetch = window.fetch;
  vi.stubGlobal("fetch", vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
    const path = String(input);
    const authorization = new Headers(init?.headers).get("Authorization");
    if (path.endsWith("/api/v1/auth/login")) return Promise.resolve(new Response(JSON.stringify({
      user_id: nextUser, email: "interface@example.invalid", roles: ["student"], access_token: newToken, expires_at: "2099-01-01T00:00:00Z"
    }), { headers: { "Content-Type": "application/json" } }));
    if (path.endsWith("/api/v1/auth/session") && authorization === `Bearer ${newToken}`) return Promise.resolve(new Response(
      JSON.stringify(candidateStatus === 200 ? { user_id: nextUser, email: "interface@example.invalid", roles: ["student"] } : { detail: { code: "candidate_service_failure" } }), { status: candidateStatus, headers: { "Content-Type": "application/json" } }
    ));
    if (path.endsWith("/api/v1/pilot/status") && authorization === `Bearer ${newToken}` && !candidateConsent) return Promise.resolve(new Response(
      JSON.stringify({ roles: ["student"], current_consent_granted: false, latest_consent_decision: "withdrawn", deletion_request_status: null }), { headers: { "Content-Type": "application/json" } }
    ));
    if (failProtected && authorization === `Bearer ${oldToken}` && path.includes("/api/v1/learning/")) return Promise.resolve(new Response(
      JSON.stringify({ detail: { code: "invalid_access_token" } }), { status: 401, headers: { "Content-Type": "application/json" } }
    ));
    if (holdAnswer && path.includes("/sessions/") && path.endsWith("/attempts")) {
      void fixtureFetch(input, init);
      return new Promise<Response>((_resolve, reject) => { rejectHeldAnswer = reject; });
    }
    return fixtureFetch(input, init);
  }));
  storePilotToken(oldToken);
});

afterEach(() => {
  wrapper?.unmount(); wrapper = undefined;
  storePilotToken(""); sessionStorage.clear(); vi.unstubAllGlobals();
});

describe("in-use session recovery through the real App and API", () => {
  async function enter(path: string) {
    const router = createAppRouter(createMemoryHistory());
    await router.push(path); await router.isReady();
    wrapper = mount(App, { attachTo: document.body, global: { plugins: [router] } });
    await flushPromises();
    return router;
  }
  async function expire() {
    failProtected = true;
    await loadLearningRecord(oldToken, "course-1").catch(() => undefined);
    await flushPromises();
  }
  async function loginAgain() {
    await wrapper!.get('[data-session-recovery] #login-email').setValue("interface@example.invalid");
    await wrapper!.get('[data-session-recovery] #login-password').setValue("LocalOnly1!");
    await wrapper!.get('[data-session-recovery] form').trigger("submit.prevent");
    await flushPromises();
  }
  it("offers reauthentication instead of network retry after a valid session expires", async () => {
    const router = createAppRouter(createMemoryHistory());
    await router.push("/learn?courseId=course-1"); await router.isReady();
    wrapper = mount(App, { attachTo: document.body, global: { plugins: [router] } });
    await flushPromises();
    expect(wrapper.find(".student-workspace").exists()).toBe(true);
    failProtected = true;
    await router.push("/learn/record?courseId=course-1"); await flushPromises();
    expect(wrapper.find('[data-session-expired]').exists()).toBe(true);
    expect(wrapper.text()).toContain("登录状态已失效");
    expect(wrapper.find('[data-session-recovery]').exists()).toBe(true);
  });

  it("keeps the current practice and answer without creating another attempt after same-user login", async () => {
    await enter("/learn/practice/STG-01-1?courseId=course-1&version=cplus-local-fixture-v1&mode=stage&pathType=beginner");
    await wrapper!.get(".question-card textarea").setValue("自己的未提交答案");
    const practiceWrites = () => vi.mocked(fetch).mock.calls.filter(([path, init]) => String(path).includes("/api/v1/learning/") && !["GET", undefined].includes(init?.method)).length;
    const before = practiceWrites();
    await expire();
    await loginAgain();
    expect(wrapper!.find("[data-session-expired]").exists()).toBe(false);
    expect((wrapper!.get(".question-card textarea").element as HTMLTextAreaElement).value).toBe("自己的未提交答案");
    expect(practiceWrites()).toBe(before);
  });

  it("keeps an unsaved 408 selection when the same user obtains a new token", async () => {
    await enter("/learn/408/practice?courseId=course-1");
    await wrapper!.findAll("button").find(button => button.text() === "开始新练习")!.trigger("click");
    await flushPromises();
    await wrapper!.get('.exam408-training input[type="radio"][value="B"]').setValue();
    await expire();
    await loginAgain();
    expect(wrapper!.find("[data-session-expired]").exists()).toBe(false);
    expect((wrapper!.get('.exam408-training input[type="radio"][value="B"]').element as HTMLInputElement).checked).toBe(true);
    expect(wrapper!.get(".exam408-training").text()).toContain("未保存");
  });

  it("clears the previous user's draft and returns to the learning home on account change", async () => {
    const router = await enter("/learn/practice/STG-01-1?courseId=course-1&version=cplus-local-fixture-v1&mode=stage&pathType=beginner");
    await wrapper!.get(".question-card textarea").setValue("旧账号的私有草稿");
    await expire(); nextUser = "different-user";
    await loginAgain();
    expect(router.currentRoute.value.path).toBe("/learn");
    expect(wrapper!.text()).not.toContain("旧账号的私有草稿");
    expect(Object.keys(sessionStorage).filter(key => key.startsWith("os-agent:practice-draft:"))).toEqual([]);
  });

  it("unmounts the previous account before navigating past a dirty 408 leave guard", async () => {
    const confirmation = vi.spyOn(window, "confirm").mockReturnValue(false);
    try {
      const router = await enter("/learn/408/practice?courseId=course-1");
      await wrapper!.findAll("button").find(button => button.text() === "开始新练习")!.trigger("click");
      await flushPromises();
      await wrapper!.get('.exam408-training input[type="radio"][value="B"]').setValue();
      await expire(); nextUser = "different-user";
      await loginAgain();
      expect(router.currentRoute.value.path).toBe("/learn");
      expect(confirmation).not.toHaveBeenCalled();
      expect(wrapper!.find(".exam408-training").exists()).toBe(false);
    } finally { confirmation.mockRestore(); }
  });

  it("lets the user dismiss login and copy a draft while the workspace stays inactive", async () => {
    await enter("/learn/practice/STG-01-1?courseId=course-1&version=cplus-local-fixture-v1&mode=stage&pathType=beginner");
    await wrapper!.get(".question-card textarea").setValue("暂时需要复制的答案");
    await expire();
    await wrapper!.findAll('[data-session-recovery] button').find(button => button.text().includes("暂不登录"))!.trigger("click");
    expect(wrapper!.find("[data-session-recovery]").exists()).toBe(false);
    expect(wrapper!.get("#system-content").attributes("inert")).toBeDefined();
    const copy = wrapper!.get("[data-session-expired] textarea");
    expect(copy.attributes("readonly")).toBeDefined();
    expect((copy.element as HTMLTextAreaElement).value).toBe("暂时需要复制的答案");
  });

  it("reconciles an in-flight answer using reads and ignores its delayed failure after recovery", async () => {
    await enter("/learn/practice/STG-01-1?courseId=course-1&version=cplus-local-fixture-v1&mode=stage&pathType=beginner");
    const card = wrapper!.findAll(".question-card")[0]!;
    await card.get('input[type="radio"][value="B"]').setValue();
    holdAnswer = true;
    await card.findAll("button").find(button => button.text().includes("提交本题"))!.trigger("click");
    await flushPromises();
    expect(rejectHeldAnswer).toBeTypeOf("function");
    await expire(); await loginAgain();
    const before = wrapper!.get(".attempt-panel").text();
    rejectHeldAnswer!(new TypeError("late network failure"));
    await flushPromises();
    expect(wrapper!.get(".attempt-panel").text()).toBe(before);
    expect(wrapper!.text()).not.toContain("late network failure");
    expect(wrapper!.text()).toContain("已核对保存的作答");
  });

  it.each(["read", "write"])("preserves another live answer during pending recovery when draft storage %s fails", async failure => {
    const originalGet = Storage.prototype.getItem;
    const originalSet = Storage.prototype.setItem;
    const get = vi.spyOn(Storage.prototype, "getItem").mockImplementation(function (this: Storage, key) {
      if (failure === "read" && key.startsWith("os-agent:practice-draft:")) throw new Error("draft storage unavailable");
      return originalGet.call(this, key);
    });
    const set = vi.spyOn(Storage.prototype, "setItem").mockImplementation(function (this: Storage, key, value) {
      if (failure === "write" && key.startsWith("os-agent:practice-draft:")) throw new Error("draft storage unavailable");
      return originalSet.call(this, key, value);
    });
    try {
      await enter("/learn/practice/STG-01-1?courseId=course-1&version=cplus-local-fixture-v1");
      await wrapper!.get(".question-card textarea").setValue("另一题仍在内存中的答案");
      await wrapper!.findAll(".question-card")[1]!.get('.confidence-list input[value="0.8"]').setValue();
      const card = wrapper!.findAll(".question-card")[0]!;
      await card.get('input[type="radio"][value="B"]').setValue();
      holdAnswer = true;
      await card.findAll("button").find(button => button.text().includes("提交本题"))!.trigger("click");
      await flushPromises();
      await expire(); await loginAgain();
      expect((wrapper!.get(".question-card textarea").element as HTMLTextAreaElement).value).toBe("另一题仍在内存中的答案");
      expect((wrapper!.findAll(".question-card")[1]!.get('.confidence-list input[value="0.8"]').element as HTMLInputElement).checked).toBe(true);
      expect(wrapper!.findAll(".question-card")[0]!.text()).toContain("我的答案");
      expect(wrapper!.text()).toContain("已核对保存的作答");
      expect(wrapper!.find("[data-session-expired]").exists()).toBe(false);
    } finally { get.mockRestore(); set.mockRestore(); }
  });

  it.each([401, 503])("keeps the draft frozen when candidate session verification returns %s", async status => {
    await enter("/learn/practice/STG-01-1?courseId=course-1&version=cplus-local-fixture-v1&mode=stage&pathType=beginner");
    await wrapper!.get(".question-card textarea").setValue("验证失败时也要保留");
    await expire(); candidateStatus = status;
    await loginAgain();
    expect(wrapper!.find("[data-session-expired]").exists()).toBe(true);
    expect(wrapper!.get("#system-content").attributes("inert")).toBeDefined();
    expect((wrapper!.get(".question-card textarea").element as HTMLTextAreaElement).value).toBe("验证失败时也要保留");
    expect(wrapper!.get('[data-session-recovery] [role="alert"]').text()).not.toContain("candidate_service_failure");
  });

  it("does not unlock the old workspace when current privacy consent was withdrawn", async () => {
    await enter("/learn/practice/STG-01-1?courseId=course-1&version=cplus-local-fixture-v1&mode=stage&pathType=beginner");
    await wrapper!.get(".question-card textarea").setValue("确认状态发生变化");
    await expire(); candidateConsent = false;
    await loginAgain();
    expect(wrapper!.get('[data-session-recovery] [role="alert"]').text()).toContain("隐私状态已变化");
    expect(wrapper!.get("#system-content").attributes("inert")).toBeDefined();
    expect((wrapper!.get(".question-card textarea").element as HTMLTextAreaElement).value).toBe("确认状态发生变化");
  });
});
