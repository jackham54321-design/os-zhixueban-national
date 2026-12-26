import { describe, expect, it } from "vitest";

import { stageFixture } from "../test/fixtures";
import { stageEvaluationState, stageProgressState } from "./stageTest";

describe("stage terminal state mapping", () => {
  it("keeps an unfinished attempt resumable even with no retest budget", () => {
    expect(stageProgressState({
      ...stageFixture, attempts_used: 1, latest_passed: null, retests_remaining: 0
    })).toBe("in_progress");
  });
  it("maps stage overview facts without recalculating the retry budget", () => {
    expect(
      stageProgressState({
        ...stageFixture,
        attempts_used: 0,
        latest_passed: null,
        retests_remaining: 2
      })
    ).toBe("not_attempted");
    expect(
      stageProgressState({
        ...stageFixture,
        attempts_used: 1,
        latest_passed: false,
        retests_remaining: 2
      })
    ).toBe("retryable");
    expect(
      stageProgressState({
        ...stageFixture,
        attempts_used: 3,
        latest_passed: false,
        retests_remaining: 0
      })
    ).toBe("exhausted");
    expect(
      stageProgressState({
        ...stageFixture,
        attempts_used: 1,
        latest_passed: true,
        retests_remaining: 0
      })
    ).toBe("passed");
  });

  it("maps completed evaluation facts into the same three result states", () => {
    const failedEvaluation = {
      score: 0,
      core_score: 0,
      passed: false,
      weak_knowledge_point_source_ids: ["KP-01-001"],
      weakness_evidence: [],
      evaluation_version: "stage-evaluation-v1"
    };

    expect(
      stageEvaluationState({
        ...failedEvaluation,
        retests_remaining: 1
      })
    ).toBe("retryable");
    expect(
      stageEvaluationState({
        ...failedEvaluation,
        retests_remaining: 0
      })
    ).toBe("exhausted");
    expect(
      stageEvaluationState({
        ...failedEvaluation,
        passed: true,
        retests_remaining: 0
      })
    ).toBe("passed");
  });
});
