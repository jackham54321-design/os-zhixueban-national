import { afterEach, describe, expect, it, vi } from "vitest";

import {
  REMEDIATION_RECOVERY_KEY,
  clearRemediationRecoveryHint,
  loadRemediationRecoveryHint,
  saveRemediationRecoveryHint,
  type RemediationRecoveryHint
} from "./remediationRecovery";

const recoveryHint: RemediationRecoveryHint = {
  version: 1,
  course: {
    courseId: "course-1",
    courseTitle: "操作系统",
    contentVersionId: "content-version-1"
  },
  stage: {
    sourceId: "STG-01-1",
    stageOrder: 1,
    chapter: "进程管理",
    objective: "掌握进程管理基础"
  },
  sessionId: "session-1",
  stageAttemptId: "attempt-1"
};

describe("remediationRecovery", () => {
  afterEach(() => {
    vi.restoreAllMocks();
    sessionStorage.clear();
  });

  it("round-trips only the minimum non-sensitive recovery hint", () => {
    saveRemediationRecoveryHint(recoveryHint);

    expect(loadRemediationRecoveryHint()).toEqual(recoveryHint);
    const raw = sessionStorage.getItem(REMEDIATION_RECOVERY_KEY) ?? "";
    expect(raw).not.toContain("accessToken");
    expect(raw).not.toContain("score");
    expect(raw).not.toContain("passed");
    expect(raw).not.toContain("acknowledged");
    expect(raw).not.toContain("mastery");
  });

  it.each([
    ["broken JSON", "{"],
    ["unknown version", JSON.stringify({ ...recoveryHint, version: 2 })],
    [
      "missing pointer",
      JSON.stringify({ ...recoveryHint, stageAttemptId: "" })
    ],
    [
      "invalid stage order",
      JSON.stringify({
        ...recoveryHint,
        stage: { ...recoveryHint.stage, stageOrder: 0 }
      })
    ]
  ])("rejects %s without throwing", (_label, raw) => {
    sessionStorage.setItem(REMEDIATION_RECOVERY_KEY, raw);

    expect(loadRemediationRecoveryHint()).toBeNull();
  });

  it("treats unavailable browser storage as an optional hint", () => {
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new Error("storage unavailable");
    });

    expect(loadRemediationRecoveryHint()).toBeNull();

    vi.restoreAllMocks();
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("storage unavailable");
    });
    expect(() => saveRemediationRecoveryHint(recoveryHint)).not.toThrow();

    vi.restoreAllMocks();
    vi.spyOn(Storage.prototype, "removeItem").mockImplementation(() => {
      throw new Error("storage unavailable");
    });
    expect(() => clearRemediationRecoveryHint()).not.toThrow();
  });

  it("clears a saved recovery hint", () => {
    saveRemediationRecoveryHint(recoveryHint);

    clearRemediationRecoveryHint();

    expect(loadRemediationRecoveryHint()).toBeNull();
  });
});
