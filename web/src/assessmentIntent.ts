// A same-browser recovery receipt. The server remains authoritative for attempts.
// Never store tokens, questions, answers, or conversation contents here.
export interface AssessmentScope {
  userId: string;
  courseId: string;
  versionId: string;
  stageId: string;
  pathType: "beginner" | "final_review" | "exam_408";
  mode: "stage" | "final_review" | "chapter_practice";
  chapterOrder?: number;
  questionCount?: number;
  bindingId?: string | null;
}

export interface AssessmentIntent {
  version: 1;
  scope: AssessmentScope;
  requestId: string;
  state: "pending" | "resolved" | "finished" | "cancelled";
  parentAttemptId: string | null;
  sessionId: string | null;
  attemptId: string | null;
  terminalCode?: string;
}

export class AssessmentIntentError extends Error {
  constructor(readonly reason: "unavailable" | "invalid" | "mismatch" | "changed") {
    super(`assessment_intent_${reason}`);
  }
}

const prefix = "os-agent:assessment-intent:v1:";
export const ASSESSMENT_INTENT_EVENT = "os-agent:assessment-intent-changed";

function keyFor(scope: AssessmentScope): string {
  return prefix + [scope.userId, scope.courseId, scope.versionId, scope.pathType, scope.stageId]
    .map(encodeURIComponent).join(":");
}

function keyPrefixFor(userId: string): string {
  return prefix + encodeURIComponent(userId) + ":";
}

function storage(): Storage {
  try { return window.localStorage; } catch { throw new AssessmentIntentError("unavailable"); }
}

function readRaw(key: string): string | null {
  try { return storage().getItem(key); } catch { throw new AssessmentIntentError("unavailable"); }
}

function parse(raw: string | null, key: string): AssessmentIntent | null {
  if (raw === null) return null;
  try {
    const value = JSON.parse(raw) as AssessmentIntent;
    if (value.version !== 1 || !value.scope || keyFor(value.scope) !== key ||
        !["pending", "resolved", "finished", "cancelled"].includes(value.state) ||
        typeof value.requestId !== "string" || !value.requestId ||
        !(value.parentAttemptId === null || typeof value.parentAttemptId === "string") ||
        !(value.sessionId === null || typeof value.sessionId === "string") ||
        !(value.attemptId === null || typeof value.attemptId === "string") ||
        ((value.state === "resolved" || value.state === "finished") && (!value.sessionId || !value.attemptId)) ||
        (value.state === "cancelled" && (!value.sessionId || value.attemptId !== null ||
          typeof value.terminalCode !== "string"))) throw new Error();
    return value;
  } catch { throw new AssessmentIntentError("invalid"); }
}

function write(key: string, intent: AssessmentIntent): void {
  try {
    const raw = JSON.stringify(intent);
    storage().setItem(key, raw);
    if (storage().getItem(key) !== raw) throw new Error();
  } catch { throw new AssessmentIntentError("unavailable"); }
  window.dispatchEvent(new Event(ASSESSMENT_INTENT_EVENT));
}

async function locked<T>(key: string, action: () => Promise<T> | T): Promise<T> {
  if (!navigator.locks?.request) throw new AssessmentIntentError("unavailable");
  return await navigator.locks.request(key, action);
}

function sameParameters(a: AssessmentScope, b: AssessmentScope): boolean {
  return a.mode === b.mode && a.chapterOrder === b.chapterOrder &&
    a.questionCount === b.questionCount && (a.bindingId ?? null) === (b.bindingId ?? null);
}

/** Capture this before any async work so a delayed tab cannot invent a new round. */
export function assessmentSnapshot(scope: AssessmentScope): string | null {
  const key = keyFor(scope);
  const raw = readRaw(key);
  parse(raw, key);
  return raw;
}

export function reserveAssessment(
  scope: AssessmentScope, snapshot: string | null, parentAttemptId: string | null = null,
  explicitNewRound = false, resume?: { requestId: string; retryCancelled: boolean }
): Promise<AssessmentIntent> {
  const key = keyFor(scope);
  return locked(key, () => {
    const raw = readRaw(key);
    const current = parse(raw, key);
    let create = current === null;
    if (resume) {
      if (!current || current.requestId !== resume.requestId) throw new AssessmentIntentError("changed");
      create = current.state === "cancelled" && resume.retryCancelled && raw === snapshot;
    } else if (current && parentAttemptId) {
      if (current.parentAttemptId === parentAttemptId) create = false;
      else if (current.state !== "pending" && current.attemptId === parentAttemptId) create = true;
      else throw new AssessmentIntentError("mismatch");
    } else if (current && current.state === "cancelled" && explicitNewRound && raw === snapshot) {
      create = true;
    } else if (current && current.state === "finished" && scope.mode === "chapter_practice" &&
               explicitNewRound && raw === snapshot) {
      create = true;
    }
    if (!create && current) {
      if (!sameParameters(current.scope, scope)) throw new AssessmentIntentError("mismatch");
      return current;
    }
    if (!crypto.randomUUID) throw new AssessmentIntentError("unavailable");
    const next: AssessmentIntent = { version: 1, scope, requestId: crypto.randomUUID(),
      state: "pending", parentAttemptId, sessionId: null, attemptId: null };
    write(key, next);
    return next;
  });
}

export function cancelAssessment(intent: AssessmentIntent, terminalCode: string): Promise<AssessmentIntent> {
  const key = keyFor(intent.scope);
  return locked(key, () => {
    const current = parse(readRaw(key), key);
    if (!current || current.requestId !== intent.requestId || !current.sessionId)
      throw new AssessmentIntentError("changed");
    if (current.state !== "pending") return current;
    const updated: AssessmentIntent = { ...current, state: "cancelled", terminalCode };
    write(key, updated);
    return updated;
  });
}

export function existingAssessment(scope: AssessmentScope): AssessmentIntent | null {
  const key = keyFor(scope);
  return parse(readRaw(key), key);
}

/** Serialize session creation too; a replay must use the original session ID. */
export function assessmentSession(
  intent: AssessmentIntent, createSession: () => Promise<string>
): Promise<AssessmentIntent> {
  const key = keyFor(intent.scope);
  return locked(key, async () => {
    const current = parse(readRaw(key), key);
    if (!current || current.requestId !== intent.requestId) throw new AssessmentIntentError("changed");
    if (current.sessionId) return current;
    const sessionId = await createSession();
    if (!sessionId) throw new AssessmentIntentError("invalid");
    const updated = { ...current, sessionId };
    write(key, updated);
    return updated;
  });
}

export function resolveAssessment(intent: AssessmentIntent, attemptId: string): Promise<AssessmentIntent> {
  const key = keyFor(intent.scope);
  return locked(key, () => {
    const current = parse(readRaw(key), key);
    if (!current || current.requestId !== intent.requestId || !current.sessionId)
      throw new AssessmentIntentError("changed");
    if (current.state === "cancelled") throw new AssessmentIntentError("changed");
    if (!attemptId || (current.attemptId && current.attemptId !== attemptId))
      throw new AssessmentIntentError("mismatch");
    const updated = { ...current, state: current.state === "finished" ? "finished" as const : "resolved" as const, attemptId };
    write(key, updated);
    return updated;
  });
}

export function finishAssessment(intent: AssessmentIntent, attemptId: string): Promise<void> {
  const key = keyFor(intent.scope);
  return locked(key, () => {
    const current = parse(readRaw(key), key);
    if (current?.requestId === intent.requestId && current.state === "resolved" && current.attemptId === attemptId)
      write(key, { ...current, state: "finished" });
  });
}

export function pendingAssessments(userId: string): AssessmentIntent[] {
  const found: AssessmentIntent[] = [];
  try {
    const store = storage();
    const userPrefix = keyPrefixFor(userId);
    for (let index = 0; index < store.length; index++) {
      const key = store.key(index);
      if (!key?.startsWith(userPrefix)) continue;
      const intent = parse(store.getItem(key), key);
      if (intent?.state === "pending") found.push(intent);
    }
  } catch (error) {
    if (error instanceof AssessmentIntentError) throw error;
    throw new AssessmentIntentError("unavailable");
  }
  return found;
}

export function assessmentRoute(intent: AssessmentIntent): string {
  const { scope } = intent;
  const query = new URLSearchParams({ courseId: scope.courseId, version: scope.versionId,
    pathType: scope.pathType, mode: scope.mode });
  if (scope.chapterOrder !== undefined) query.set("chapterOrder", String(scope.chapterOrder));
  if (scope.questionCount !== undefined) query.set("questionCount", String(scope.questionCount));
  return `/learn/practice/${encodeURIComponent(scope.stageId)}?${query}`;
}
