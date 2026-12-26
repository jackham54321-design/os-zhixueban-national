import scope from "./data/finalReviewScope.json";

const configured = import.meta.env.VITE_SCHOOL_FINAL_COURSE_ID ?? "";
const canonicalUuid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
export const schoolFinalProductionCourse = canonicalUuid.test(configured) ? configured : "";
export const schoolFinalRoutesEnabled = import.meta.env.DEV ||
  (import.meta.env.VITE_SCHOOL_FINAL_ENABLED === "true" && !!schoolFinalProductionCourse);
export const schoolFinalBoundCourse = import.meta.env.DEV ? scope.course_id : schoolFinalProductionCourse;
export function releasedSchoolFinalCourse(courseId: unknown): boolean {
  return schoolFinalRoutesEnabled && !!schoolFinalBoundCourse && courseId === schoolFinalBoundCourse;
}
