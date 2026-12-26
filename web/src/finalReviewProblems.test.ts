import { describe, expect, it } from "vitest";
import { finalProblemPages, teacherFinalProblems, extraFinalProblems, finalProblemPastExams } from "./finalReviewProblems";
import { networkFinalProblemSlugs } from "./finalReviewScope";
import pastExams from "./content/exam408Review.generated.json";

describe("school final worked-problem catalog", () => {
  it("uses the actual homework without returning rejected online problems to the route", () => {
    expect(teacherFinalProblems.slice(0, 3).map(p => p.slug)).toEqual([
      "cpu-io-timeline", "partition-homework", "address-homework",
    ]);
    expect(new Set(finalProblemPages.map(p => p.slug)).size).toBe(finalProblemPages.length);
    expect(teacherFinalProblems.some(p => networkFinalProblemSlugs.has(p.slug))).toBe(false);
    expect(teacherFinalProblems.some(p => p.slug === "address")).toBe(false);
    expect(extraFinalProblems.map(p => p.slug)).toEqual(["address"]);
    expect([...networkFinalProblemSlugs].every(slug => finalProblemPages.some(p => p.slug === slug))).toBe(true);
  });

  it("keeps each new original, answer, source and sandboxed interactive connected", () => {
    for (const page of teacherFinalProblems.slice(0, 3)) {
      expect(page.question.text.length).toBeGreaterThan(20);
      expect(page.source_notes.some(s => s.source === "操作系统作业及答案.docx" && s.locator.includes("题"))).toBe(true);
      expect(page.source_notes.some(s => s.locator.includes("物理幻灯片"))).toBe(true);
      const payloads = page.blocks.map(b => b.payload && !Array.isArray(b.payload) ? b.payload : {});
      expect(payloads.filter(p => p.kind === "supplemental_html_demo")).toHaveLength(1);
      expect(payloads.filter(p => p.kind === "checkpoint")).toHaveLength(2);
      expect(payloads.some(p => p.reading_layer === "brief")).toBe(true);
      expect(payloads.some(p => p.reading_layer === "detail")).toBe(true);
    }
  });

  it("connects every visible worked problem to a verified 408 question in its own lesson", () => {
    const visibleSlugs = ["pipeline", ...teacherFinalProblems.map(p => p.slug), ...extraFinalProblems.map(p => p.slug)];
    expect(Object.keys(finalProblemPastExams).sort()).toEqual(visibleSlugs.sort());
    for (const target of Object.values(finalProblemPastExams)) {
      const question = pastExams.questions.find(q => q.source_id === target.questionId);
      expect(question, target.questionId).toBeDefined();
      expect(question!.answer_verification_status).toBe("verified");
      expect(question!.point_source_id.split("；")).toContain(target.pointId);
      expect(target.stageId).toBe(target.pointId.replace("-KP-", "-STG-L"));
    }
    expect([...networkFinalProblemSlugs].every(slug => !finalProblemPastExams[slug])).toBe(true);
  });
});
