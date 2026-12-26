import type {
  LearningOverview,
  LearningStageOverview,
  StageEvaluation
} from "../api";

export interface StageTestTarget {
  requestId: number;
  course: LearningOverview;
  stage: LearningStageOverview;
  mode?: "stage" | "final_review" | "chapter_practice";
  chapterOrder?: number;
  questionCount?: number;
  pathType?: "beginner" | "final_review" | "exam_408";
  firstPointSourceId?: string;
  coursePathBindingId?: string | null;
  explicitNewRound?: boolean;
  startSnapshot?: string | null;
}

export type StageTestLaunchStage = LearningStageOverview & {
  pathType?: "beginner" | "final_review" | "exam_408";
  firstPointSourceId?: string;
  coursePathBindingId?: string | null;
};

export type StageProgressState =
  | "not_attempted"
  | "in_progress"
  | "passed"
  | "retryable"
  | "exhausted";

export function stageProgressState(
  stage: Pick<
    LearningStageOverview,
    "attempts_used" | "latest_passed" | "retests_remaining"
  >
): StageProgressState {
  if (stage.latest_passed === true) return "passed";
  if (stage.attempts_used === 0) return "not_attempted";
  if (stage.latest_passed === null) return "in_progress";
  return stage.retests_remaining > 0 ? "retryable" : "exhausted";
}

export function stageEvaluationState(
  evaluation: Pick<StageEvaluation, "passed" | "retests_remaining">
): Exclude<StageProgressState, "not_attempted" | "in_progress"> {
  if (evaluation.passed) return "passed";
  return evaluation.retests_remaining > 0 ? "retryable" : "exhausted";
}
