import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  assessmentRoute, assessmentSession, assessmentSnapshot, cancelAssessment, finishAssessment,
  pendingAssessments, reserveAssessment, resolveAssessment, type AssessmentScope
} from "./assessmentIntent";

const scope: AssessmentScope = { userId: "student-a", courseId: "course-a", versionId: "version-a",
  stageId: "stage-a", pathType: "beginner", mode: "stage" };

// A serialized lock with the same ordering guarantees used by the browser API.
function installLocks() {
  const tails = new Map<string, Promise<unknown>>();
  Object.defineProperty(navigator, "locks", { configurable: true, value: {
    request: <T>(key: string, callback: () => T | Promise<T>) => {
      const result = (tails.get(key) ?? Promise.resolve()).then(callback);
      tails.set(key, result.catch(() => undefined));
      return result;
    }
  } });
}

beforeEach(() => { localStorage.clear(); installLocks(); });

describe("assessment recovery receipts", () => {
  it("reuses a pending request and its exact session after a tab is reopened", async () => {
    const first = await reserveAssessment(scope, assessmentSnapshot(scope));
    const withSession = await assessmentSession(first, async () => "session-a");
    const reopened = await reserveAssessment(scope, assessmentSnapshot(scope));
    const create = vi.fn(async () => "other-session");
    expect(await assessmentSession(reopened, create)).toEqual(withSession);
    expect(create).not.toHaveBeenCalled();
    expect(pendingAssessments("student-a")).toEqual([withSession]);
    expect(pendingAssessments("student-b")).toEqual([]);
    expect(assessmentRoute(withSession)).toContain("/learn/practice/stage-a?");
  });

  it("does not turn a previously queued tab into a new round after completion", async () => {
    const chapter: AssessmentScope = { ...scope, mode: "chapter_practice", chapterOrder: 2, questionCount: 5 };
    const slowSnapshot = assessmentSnapshot(chapter);
    let first = await reserveAssessment(chapter, assessmentSnapshot(chapter));
    first = await assessmentSession(first, async () => "session-a");
    first = await resolveAssessment(first, "attempt-a");
    await finishAssessment(first, "attempt-a");
    const delayed = await reserveAssessment(chapter, slowSnapshot, null, true);
    expect(delayed.requestId).toBe(first.requestId);
    const next = await reserveAssessment(chapter, assessmentSnapshot(chapter), null, true);
    expect(next.requestId).not.toBe(first.requestId);
  });

  it("reopens an already finished stage or diagnostic instead of starting a new attempt", async () => {
    for (const item of [scope, { ...scope, stageId: "FINAL-REVIEW", pathType: "final_review" as const,
      mode: "final_review" as const }]) {
      let first = await reserveAssessment(item, assessmentSnapshot(item));
      first = await assessmentSession(first, async () => "session-a");
      first = await resolveAssessment(first, "attempt-a");
      await finishAssessment(first, "attempt-a");
      expect((await reserveAssessment(item, assessmentSnapshot(item))).requestId).toBe(first.requestId);
    }
  });

  it("deduplicates concurrent retests and does not let an old completion replace the new receipt", async () => {
    let first = await reserveAssessment(scope, assessmentSnapshot(scope));
    first = await assessmentSession(first, async () => "session-a");
    first = await resolveAssessment(first, "attempt-a");
    const snap = assessmentSnapshot(scope);
    const [retest, duplicate] = await Promise.all([
      reserveAssessment(scope, snap, "attempt-a"), reserveAssessment(scope, snap, "attempt-a")
    ]);
    expect(duplicate.requestId).toBe(retest.requestId);
    expect(retest.requestId).not.toBe(first.requestId);
    await finishAssessment(first, "attempt-a");
    expect(pendingAssessments("student-a")[0].requestId).toBe(retest.requestId);
    await expect(resolveAssessment(first, "attempt-a")).rejects.toMatchObject({ reason: "changed" });
  });

  it("keeps a fenced cancellation and only creates another request on explicit retry", async () => {
    const beforeClick = assessmentSnapshot(scope);
    let first = await reserveAssessment(scope, beforeClick);
    first = await assessmentSession(first, async () => "session-a");
    first = await cancelAssessment(first, "insufficient_no_repeat_pool");
    expect(pendingAssessments(scope.userId)).toEqual([]);
    expect((await reserveAssessment(scope, beforeClick, null, true)).requestId).toBe(first.requestId);
    expect((await reserveAssessment(scope, assessmentSnapshot(scope))).requestId).toBe(first.requestId);
    expect((await reserveAssessment(scope, assessmentSnapshot(scope), null, true)).requestId).not.toBe(first.requestId);
    await expect(resolveAssessment(first, "stale-attempt")).rejects.toMatchObject({ reason: "changed" });
  });

  it("never lets an old recovery button start a later chapter round", async () => {
    const chapter: AssessmentScope = { ...scope, mode: "chapter_practice", chapterOrder: 2, questionCount: 5 };
    let first = await reserveAssessment(chapter, assessmentSnapshot(chapter));
    first = await assessmentSession(first, async () => "session-a");
    const oldButton = { requestId: first.requestId, retryCancelled: false };
    first = await resolveAssessment(first, "attempt-a");
    await finishAssessment(first, "attempt-a");
    const recovered = await reserveAssessment(chapter, assessmentSnapshot(chapter), null, true, oldButton);
    expect(recovered.requestId).toBe(first.requestId);
    const next = await reserveAssessment(chapter, assessmentSnapshot(chapter), null, true);
    expect(next.requestId).not.toBe(first.requestId);
    await expect(reserveAssessment(chapter, assessmentSnapshot(chapter), null, true, oldButton))
      .rejects.toMatchObject({ reason: "changed" });
  });

  it("requires the cancellation to have been visible before a recovery can retry it", async () => {
    let first = await reserveAssessment(scope, assessmentSnapshot(scope));
    first = await assessmentSession(first, async () => "session-a");
    const pendingButton = { requestId: first.requestId, retryCancelled: false };
    first = await cancelAssessment(first, "insufficient_no_repeat_pool");
    const reopened = await reserveAssessment(scope, assessmentSnapshot(scope), null, false, pendingButton);
    expect(reopened.requestId).toBe(first.requestId);
    expect(reopened.state).toBe("cancelled");
    const newRequest = await reserveAssessment(scope, assessmentSnapshot(scope), null, false,
      { requestId: first.requestId, retryCancelled: true });
    expect(newRequest.requestId).not.toBe(first.requestId);
  });

  it("does not silently change chapter parameters on an unresolved request", async () => {
    const chapter: AssessmentScope = { ...scope, mode: "chapter_practice", chapterOrder: 2, questionCount: 5 };
    await reserveAssessment(chapter, assessmentSnapshot(chapter));
    await expect(reserveAssessment({ ...chapter, questionCount: 10 }, assessmentSnapshot(chapter)))
      .rejects.toMatchObject({ reason: "mismatch" });
  });

  it("fails before creating a request when locks or storage cannot be used", async () => {
    Object.defineProperty(navigator, "locks", { configurable: true, value: undefined });
    await expect(reserveAssessment(scope, assessmentSnapshot(scope))).rejects.toMatchObject({ reason: "unavailable" });
    expect(localStorage.length).toBe(0);
    installLocks();
    const setter = vi.spyOn(Storage.prototype, "setItem").mockImplementationOnce(() => { throw new Error("full"); });
    await expect(reserveAssessment(scope, assessmentSnapshot(scope))).rejects.toMatchObject({ reason: "unavailable" });
    setter.mockRestore();
  });
});
