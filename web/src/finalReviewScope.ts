import scope from "./data/finalReviewScope.json";
import { schoolFinalProductionCourse } from "./schoolFinalRelease";

export const networkFinalProblemSlugs = new Set(scope.network_problem_slugs);
export function finalScopeReviewPending(courseId: string, version?: string): boolean {
  // Scope approval must not reactivate the old mislabeled diagnostic pool.
  if (!import.meta.env.DEV && schoolFinalProductionCourse === courseId) return true;
  return import.meta.env.DEV && scope.reconstruction_status === "school_path_rebuilding"
    && courseId === scope.course_id && (!version || version === scope.content_version_id);
}
export function correctedFinalSource(source: string): string {
  // A combined reference may also contain genuine teacher sources. Label only
  // the network-paper segment, preserving the identity of the other originals.
  return source.split("；").map(part =>
    (part.includes("2022_年上海海洋") || part.includes("2023年上海海洋")) && !part.includes("网络参考卷（非本校真题）")
      ? `网络参考卷（非本校真题）｜${part.replaceAll("校卷", "整理卷").replaceAll("本校期末真题", "网络参考题")}`
      : part
  ).join("；");
}
