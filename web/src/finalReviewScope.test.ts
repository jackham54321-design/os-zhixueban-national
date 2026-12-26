import { describe, expect, it } from "vitest";
import { correctedFinalSource, finalScopeReviewPending, networkFinalProblemSlugs } from "./finalReviewScope";
import scope from "./data/finalReviewScope.json";

describe("final-review source correction boundary", () => {
  it("only quarantines the current local final-review binding", () => {
    expect(finalScopeReviewPending(scope.course_id, scope.content_version_id)).toBe(true);
    expect(finalScopeReviewPending("another-course", scope.content_version_id)).toBe(false);
    expect(finalScopeReviewPending(scope.course_id, "another-version")).toBe(false);
    expect(networkFinalProblemSlugs.size).toBe(7);
    expect(networkFinalProblemSlugs.has("banker")).toBe(false);
    expect(networkFinalProblemSlugs.has("index-capacity")).toBe(true);
  });
  it("distinguishes original filename identity from school provenance", () => {
    const filename = scope.items[0].filename;
    expect(correctedFinalSource(filename)).toContain("非本校真题");
    expect(correctedFinalSource(filename)).toContain(filename);
    expect(correctedFinalSource("L6-Proc-Deadlock.pptx")).toBe("L6-Proc-Deadlock.pptx");
    const mixed = `老师课件.pptx 第3页；${filename} 关联第1题；Markdown实际行10—13`;
    expect(correctedFinalSource(mixed)).toBe(`老师课件.pptx 第3页；网络参考卷（非本校真题）｜${filename} 关联第1题；Markdown实际行10—13`);
    expect(correctedFinalSource(correctedFinalSource(mixed))).toBe(correctedFinalSource(mixed));
  });
});
