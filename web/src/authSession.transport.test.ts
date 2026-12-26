import { afterEach, describe, expect, it, vi } from "vitest";
import { bindAuthenticatedSession, clearAuthenticatedSession, onSessionExpired } from "./authSession";
import { loadAccountSession, loadKnowledgePointAsset, loadLearningRecord, loadQuestionAsset, loginAccount, postLogout, storePilotToken } from "./api";

const failure = (status = 401) => new Response(JSON.stringify({ detail: { code: "invalid_access_token" } }), {
  status, headers: { "Content-Type": "application/json" }
});
let unsubscribe = () => {};
afterEach(() => { unsubscribe(); clearAuthenticatedSession(); storePilotToken(""); vi.unstubAllGlobals(); });

describe("current-session unauthorized transport", () => {
  it.each([
    ["JSON", () => loadLearningRecord("current", "course-1")],
    ["empty", () => postLogout("current")],
    ["lesson image", () => loadKnowledgePointAsset("current", "/api/v1/learning/knowledge-points/KP-1/assets/A-1")],
    ["question image", () => loadQuestionAsset("current", "session-1", "attempt-1", "Q-1", "A-1", "primary")]
  ] as const)("notifies once when an authenticated %s request receives 401", async (_kind, request) => {
    bindAuthenticatedSession("current", "owner-a");
    const expired = vi.fn(); unsubscribe = onSessionExpired(expired);
    const network = vi.fn<typeof fetch>().mockResolvedValue(failure()); vi.stubGlobal("fetch", network);
    await expect(request()).rejects.toMatchObject({ status: 401 });
    await expect(request()).rejects.toMatchObject({ status: 401 });
    expect(expired).toHaveBeenCalledOnce();
    expect(network).toHaveBeenCalledOnce();
  });

  it("ignores an old request's delayed 401 after another session was verified", async () => {
    bindAuthenticatedSession("old", "owner-a");
    const expired = vi.fn(); unsubscribe = onSessionExpired(expired);
    let resolve!: (response: Response) => void;
    vi.stubGlobal("fetch", vi.fn(() => new Promise<Response>(done => { resolve = done; })));
    const pending = loadLearningRecord("old", "course-1");
    bindAuthenticatedSession("new", "owner-b");
    resolve(failure());
    await expect(pending).rejects.toMatchObject({ status: 401 });
    expect(expired).not.toHaveBeenCalled();
  });

  it("merges concurrent 401 responses into a single notification", async () => {
    bindAuthenticatedSession("current", "owner-a");
    const expired = vi.fn(); unsubscribe = onSessionExpired(expired);
    vi.stubGlobal("fetch", vi.fn(async () => failure()));
    await Promise.allSettled([loadLearningRecord("current", "a"), loadLearningRecord("current", "b"), loadLearningRecord("current", "c")]);
    expect(expired).toHaveBeenCalledOnce();
  });

  it.each([403, 503])("keeps the session on status %s", async status => {
    bindAuthenticatedSession("current", "owner-a");
    const expired = vi.fn(); unsubscribe = onSessionExpired(expired);
    vi.stubGlobal("fetch", vi.fn(async () => failure(status)));
    await expect(loadLearningRecord("current", "course-1")).rejects.toMatchObject({ status });
    expect(expired).not.toHaveBeenCalled();
  });

  it("does not treat login failures or a candidate token as the active session", async () => {
    bindAuthenticatedSession("current", "owner-a");
    const expired = vi.fn(); unsubscribe = onSessionExpired(expired);
    vi.stubGlobal("fetch", vi.fn(async () => failure()));
    await expect(loginAccount({ email: "fake@example.invalid", password: "LocalOnly1!" })).rejects.toMatchObject({ status: 401 });
    await expect(loadAccountSession("unverified-candidate")).rejects.toMatchObject({ status: 401 });
    expect(expired).not.toHaveBeenCalled();
  });

  it("preserves cached practice text only during expiry, and clears it on explicit logout", () => {
    sessionStorage.setItem("os-agent:practice-draft:local", "synthetic draft");
    storePilotToken("", { preserveDrafts: true });
    expect(sessionStorage.getItem("os-agent:practice-draft:local")).toBe("synthetic draft");
    storePilotToken("");
    expect(sessionStorage.getItem("os-agent:practice-draft:local")).toBeNull();
  });
});
