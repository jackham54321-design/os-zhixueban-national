import type { LearningOverview } from "../api";

export type LearningAccessMode =
  | "public"
  | "teacher_review_online"
  | "review_qa"
  | "content_under_review";

export function learningAccessMode(course: LearningOverview): LearningAccessMode {
  return course.learning_access_mode ??
    (course.access_mode === "preview" ? "teacher_review_online" : "public");
}

export function learningWritesAllowed(course: LearningOverview | null): boolean {
  if (!course) return false;
  return ["public", "review_qa"].includes(learningAccessMode(course));
}
