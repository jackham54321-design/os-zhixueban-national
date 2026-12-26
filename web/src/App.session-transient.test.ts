import { flushPromises, mount, type VueWrapper } from "@vue/test-utils";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { defineComponent, ref } from "vue";
import { createMemoryHistory } from "vue-router";
import App from "./App.vue";
import { loadLearningRecord, readStoredPilotToken, storePilotToken } from "./api";
import { createAppRouter } from "./router";
import { installCplusFixtures } from "./test/cplusFixtures";
import { readReaderCheckpoint, saveReaderCheckpoint } from "./readerCheckpointSession";

const token = "local-transient-session-fixture";
const draftKey = "os-agent:practice-draft:local-session:local-attempt";
const draft = JSON.stringify({ answer: "仅用于本地回归的未提交草稿" });
type Failure = number | "network";
let failure: Failure = 429;
let target = "/api/v1/auth/session";
let remaining = 1;
let wrapper: VueWrapper | undefined;
let heldResolve: ((value: Response) => void) | undefined;
let holdNext = false;
let consentGranted = true;
let learningAllowed: boolean | undefined;
let fixtureFetch: typeof fetch;

const Student = defineComponent({
  setup() { return { answer: ref("") }; },
  template: '<section data-role="student"><textarea v-model="answer" aria-label="本地未提交作答" /></section>'
});

beforeEach(() => {
  sessionStorage.clear(); localStorage.clear();
  failure = 429; target = "/api/v1/auth/session"; remaining = 1;
  holdNext = false; heldResolve = undefined;
  consentGranted = true;
  learningAllowed = undefined;
  vi.stubEnv("VITE_GLOBAL_COURSE_AGENT", "true");
  vi.stubGlobal("fetch", vi.fn(() => Promise.reject(new Error("Unexpected external request"))));
  installCplusFixtures("student", "normal");
  fixtureFetch = window.fetch;
  vi.stubGlobal("fetch", vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
    if (String(input).endsWith(target)) {
      if (holdNext) {
        holdNext = false;
        return new Promise<Response>(resolve => { heldResolve = resolve; });
      }
      if (remaining-- > 0) return failure === "network"
        ? Promise.reject(new TypeError("local network unavailable"))
        : Promise.resolve(new Response(JSON.stringify({ detail: { code: failure === 401 ? "invalid_access_token" : "temporary_read_failure" } }),
            { status: failure, headers: { "Content-Type": "application/json" } }));
    }
    if (String(input).endsWith('/api/v1/pilot/status') && (!consentGranted || learningAllowed !== undefined)) return Promise.resolve(new Response(
      JSON.stringify({ roles: ['student'], current_consent_granted: consentGranted, learning_access_allowed: learningAllowed,
        latest_consent_decision: consentGranted ? 'granted' : learningAllowed ? null : 'withdrawn', deletion_request_status: null }),
      { headers: { 'Content-Type': 'application/json' } }
    ));
    return fixtureFetch(input, init);
  }));
  storePilotToken(token);
  sessionStorage.setItem(draftKey, draft);
  saveReaderCheckpoint("course:version:point", "checkpoint", "question", { selected: "A", reflection: "本地阅读草稿", submitted: false });
});

afterEach(() => {
  wrapper?.unmount(); wrapper = undefined;
  storePilotToken(""); sessionStorage.clear(); localStorage.clear(); vi.unstubAllGlobals(); vi.unstubAllEnvs();
});

async function enter() {
  const router = createAppRouter(createMemoryHistory());
  const path = "/learn/history?courseId=course-1&version=local-version#original-position";
  await router.push(path); await router.isReady();
  wrapper = mount(App, { attachTo: document.body, global: { plugins: [router], stubs: {
    StudentWorkspace: Student,
    TeacherWorkspace: { template: '<section data-role="teacher" />' },
    AdminRolePage: { template: '<section data-role="admin" />' },
    GlobalCourseAgent: { template: '<section data-role="agent" />' }
  } } });
  await flushPromises();
  return { router, path };
}

function expectDraftsRetained() {
  expect(readStoredPilotToken()).toBe(token);
  expect(sessionStorage.getItem(draftKey)).toBe(draft);
  expect(readReaderCheckpoint("course:version:point", "checkpoint", "question")?.reflection).toBe("本地阅读草稿");
}

function expectNoWorkspace() {
  for (const role of ["student", "teacher", "admin"]) expect(wrapper!.find(`[data-role="${role}"]`).exists()).toBe(false);
}

describe("protected entry transient session failures", () => {
  it.each([[true, false], [false, false], [false, true]])("uses current learning authority over old consent (allowed=%s, oldConsent=%s)", async (allowed, oldConsent) => {
    remaining = 0;
    consentGranted = oldConsent;
    learningAllowed = allowed;
    await enter();
    expect(wrapper!.find('[data-role="student"]').exists()).toBe(allowed);
    expect(wrapper!.find('[data-role="agent"]').exists()).toBe(allowed);
    expect(wrapper!.find('[data-role="teacher"]').exists()).toBe(false);
  });
  it.each([429, 503, "network"] as const)("retains login and drafts after %s, retries without logging in or losing the deep link", async kind => {
    failure = kind;
    const { router, path } = await enter();
    expectDraftsRetained(); expectNoWorkspace();
    expect(wrapper!.find('[data-session-restore-retry]').exists()).toBe(true);
    expect(wrapper!.find('#login-password').exists()).toBe(false);
    await wrapper!.get('[data-session-restore-retry] [data-action="retry-session"]').trigger("click");
    await flushPromises();
    expectDraftsRetained();
    expect(router.currentRoute.value.fullPath).toBe(path);
    expect(wrapper!.find('[data-role="student"]').exists()).toBe(true);
    expect(wrapper!.find('[data-session-restore-retry]').exists()).toBe(false);
    expect(vi.mocked(fetch).mock.calls.every(([, init]) => !init?.method || init.method === "GET")).toBe(true);
  });

  it.each(["/api/v1/pilot/policy", "/api/v1/pilot/status"])("retains drafts when onboarding %s temporarily fails and rechecks the identity on retry", async endpoint => {
    target = endpoint; failure = 503;
    await enter(); expectDraftsRetained(); expectNoWorkspace();
    await wrapper!.get('[data-action="retry-session"]').trigger("click"); await flushPromises();
    expectDraftsRetained();
    expect(wrapper!.find('[data-role="student"]').exists()).toBe(true);
    expect(vi.mocked(fetch).mock.calls.filter(([path]) => String(path).endsWith('/api/v1/auth/session'))).toHaveLength(2);
  });

  it("does not grant a workspace after a403 or repeated transient failure", async () => {
    failure = 403; remaining = 2;
    await enter(); expectDraftsRetained(); expectNoWorkspace();
    await wrapper!.get('[data-action="retry-session"]').trigger("click"); await flushPromises();
    expectDraftsRetained(); expectNoWorkspace();
    expect(wrapper!.find('[data-session-restore-retry]').exists()).toBe(true);
  });

  it("still expires an explicitly rejected credential", async () => {
    failure = 401;
    await enter();
    expect(readStoredPilotToken()).toBe("");
    expectNoWorkspace();
    expect(wrapper!.find('[data-session-restore-retry]').exists()).toBe(false);
    expect(wrapper!.find('#login-password').exists()).toBe(true);
  });

  it("exits the retry state if the credential is explicitly rejected on retry", async () => {
    await enter(); expectDraftsRetained();
    failure = 401; remaining = 1;
    await wrapper!.get('[data-action="retry-session"]').trigger('click'); await flushPromises();
    expect(readStoredPilotToken()).toBe(''); expectNoWorkspace();
    expect(wrapper!.find('[data-session-restore-retry]').exists()).toBe(false);
    expect(wrapper!.find('#login-password').exists()).toBe(true);
  });

  it("keeps consent enforcement after a successful identity retry", async () => {
    await enter(); expectDraftsRetained(); consentGranted = false;
    await wrapper!.get('[data-action="retry-session"]').trigger('click'); await flushPromises();
    expectDraftsRetained(); expectNoWorkspace();
    expect(wrapper!.find('[data-session-restore-retry]').exists()).toBe(false);
    expect(wrapper!.find('form input[type="checkbox"]').exists()).toBe(true);
  });

  it("retains a freshly authenticated credential across reload when onboarding fails", async () => {
    storePilotToken(''); target = '/api/v1/pilot/status'; failure = 503;
    await enter();
    await wrapper!.get('#login-email').setValue('local@example.invalid');
    await wrapper!.get('#login-password').setValue('LocalFixtureOnly1!');
    await wrapper!.get('form').trigger('submit.prevent'); await flushPromises();
    expectNoWorkspace();
    expect(wrapper!.find('[data-session-restore-retry]').exists()).toBe(true);
    expect(readStoredPilotToken()).toBe('local-ui-fixture-student');
    wrapper!.unmount(); wrapper = undefined;
    await enter();
    expect(wrapper!.find('[data-role="student"]').exists()).toBe(true);
    expect(vi.mocked(fetch).mock.calls.filter(([path]) => String(path).endsWith('/api/v1/auth/login'))).toHaveLength(1);
  });

  it("does not send duplicate retries, and ignores a response after unmount", async () => {
    await enter(); holdNext = true;
    await wrapper!.get('[data-action="retry-session"]').trigger("click"); await flushPromises();
    expect(wrapper!.get('[data-action="retry-session"]').attributes('disabled')).toBeDefined();
    const calls = vi.mocked(fetch).mock.calls.filter(([path]) => String(path).endsWith(target)).length;
    await wrapper!.get('[data-action="retry-session"]').trigger("click"); await flushPromises();
    expect(vi.mocked(fetch).mock.calls.filter(([path]) => String(path).endsWith(target))).toHaveLength(calls);
    wrapper!.unmount(); wrapper = undefined;
    storePilotToken("");
    heldResolve!(await fixtureFetch(target)); await flushPromises();
    expect(readStoredPilotToken()).toBe("");
  });

  it("keeps a currently edited answer mounted on an in-use429", async () => {
    remaining = 0; await enter();
    const textarea = wrapper!.get('[data-role="student"] textarea');
    await textarea.setValue("当前尚未提交的答案");
    const element = textarea.element;
    target = "/api/v1/learning/record?course_id=course-1"; remaining = 1;
    await loadLearningRecord(token, 'course-1').catch(() => undefined); await flushPromises();
    expectDraftsRetained();
    expect(wrapper!.get('[data-role="student"] textarea').element).toBe(element);
    expect((element as HTMLTextAreaElement).value).toBe("当前尚未提交的答案");
    expect(wrapper!.find('[data-session-expired]').exists()).toBe(false);
  });
});
