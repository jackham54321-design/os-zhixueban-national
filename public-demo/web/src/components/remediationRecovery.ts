export interface RemediationRecoveryHint {
  version: 1;
  pathType?: "final_review" | "exam_408";
  course: {
    courseId: string;
    courseTitle: string;
    contentVersionId: string;
  };
  stage: {
    sourceId: string;
    stageOrder: number;
    chapter: string;
    objective: string;
  };
  sessionId: string;
  stageAttemptId: string;
}

export const REMEDIATION_RECOVERY_KEY =
  "os-agent:remediation-recovery:v1";

function browserStorage(): Storage | null {
  try {
    return globalThis.sessionStorage ?? null;
  } catch {
    return null;
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isNonEmptyString(value: unknown): value is string {
  return typeof value === "string" && value.trim().length > 0;
}

function parseRecoveryHint(value: unknown): RemediationRecoveryHint | null {
  if (!isRecord(value) || value.version !== 1) return null;
  if (!isRecord(value.course) || !isRecord(value.stage)) return null;
  if (
    !isNonEmptyString(value.course.courseId) ||
    !isNonEmptyString(value.course.courseTitle) ||
    !isNonEmptyString(value.course.contentVersionId) ||
    !isNonEmptyString(value.stage.sourceId) ||
    !Number.isInteger(value.stage.stageOrder) ||
    Number(value.stage.stageOrder) <= 0 ||
    !isNonEmptyString(value.stage.chapter) ||
    !isNonEmptyString(value.stage.objective) ||
    !isNonEmptyString(value.sessionId) ||
    !isNonEmptyString(value.stageAttemptId)
  ) {
    return null;
  }

  const pathType =
    value.pathType === "final_review" || value.pathType === "exam_408"
      ? value.pathType
      : undefined;
  return {
    version: 1,
    ...(pathType ? { pathType } : {}),
    course: {
      courseId: value.course.courseId,
      courseTitle: value.course.courseTitle,
      contentVersionId: value.course.contentVersionId
    },
    stage: {
      sourceId: value.stage.sourceId,
      stageOrder: Number(value.stage.stageOrder),
      chapter: value.stage.chapter,
      objective: value.stage.objective
    },
    sessionId: value.sessionId,
    stageAttemptId: value.stageAttemptId
  };
}

export function saveRemediationRecoveryHint(
  hint: RemediationRecoveryHint
): void {
  try {
    browserStorage()?.setItem(
      REMEDIATION_RECOVERY_KEY,
      JSON.stringify(hint)
    );
  } catch {
    // Recovery is optional; the backend remains the source of truth.
  }
}

export function loadRemediationRecoveryHint(): RemediationRecoveryHint | null {
  try {
    const raw = browserStorage()?.getItem(REMEDIATION_RECOVERY_KEY);
    if (!raw) return null;
    return parseRecoveryHint(JSON.parse(raw) as unknown);
  } catch {
    return null;
  }
}

export function clearRemediationRecoveryHint(): void {
  try {
    browserStorage()?.removeItem(REMEDIATION_RECOVERY_KEY);
  } catch {
    // Recovery is optional; the backend remains the source of truth.
  }
}
