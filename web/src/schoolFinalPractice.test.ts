import { describe, expect, it } from "vitest";
import { schoolFinal } from "./schoolFinal";
import { relatedSchoolQuestionIds, relatedSchoolQuestions, schoolTopicPracticeRoute, schoolQuestionReviewHash } from "./schoolFinalPractice";

describe("school lesson to matching original exercises", () => {
  it("covers every current topic without inventing unrelated fallback exercises", () => {
    expect(Object.keys(relatedSchoolQuestionIds).sort()).toEqual(schoolFinal.topics.map(t => t.id).sort());
    for (const topic of schoolFinal.topics) {
      const questions = relatedSchoolQuestions(topic.id);
      expect(questions.map(q => q.id)).toEqual(relatedSchoolQuestionIds[topic.id]);
      const link = schoolTopicPracticeRoute(topic, schoolFinal.course_id);
      if (questions.length || topic.id === "deadlock-handling") {
        expect(link.query.topic).toBe(topic.id);
      } else {
        expect(link.path).toBe(`/learn/final/essentials/${topic.id}`);
        expect(link.hash).toBe("#school-answer");
      }
      for (const q of questions) {
        if (q.response_kind === "written") {
          expect(q.options).toEqual([]);
          if (q.id === "TEACHER-DEADLOCK-FILL-02" || q.id === "TEACHER-MEMORY-JUDGE-11") {
            expect(q.sources.map(s => s.path)).toEqual(topic.sources.map(s => s.path));
            expect(q.sources).toHaveLength(3);
            expect(q.sources.slice(0, 2).every(s => s.path.includes("/习题/"))).toBe(true);
          } else if (q.id === "TEACHER-SCOPE-25" || q.id === "TEACHER-SCOPE-30") {
            const ppt = q.id === "TEACHER-SCOPE-25" ? "L4-Proc-IPC_2.pptx" : "L5-Proc-Scheduling.pptx";
            expect(q.sources.map(s => s.path)).toEqual(topic.sources.filter(s =>
              s.source === "操作系统简答题范围（重点资料）.docx" || s.source === ppt
            ).map(s => s.path));
            expect(q.sources).toHaveLength(2);
          } else {
            expect(q.sources.map(s => s.path)).toEqual(topic.sources.filter(s =>
              s.source === "操作系统简答题范围（重点资料）.docx" || s.source === "L7-Memo-Basics.pptx"
            ).map(s => s.path));
            expect(q.sources).toHaveLength(2);
          }
          expect(q.answer).toContain("参考要点");
        } else {
          expect(q.sources.every(s => s.path.includes("/习题/"))).toBe(true);
        }
        const hash = schoolQuestionReviewHash(topic, q.id);
        expect(topic.blocks.some(b => hash === `#teaching-block-${b.source_id}`)).toBe(true);
      }
    }
  });
  it("uses the paired original recovery question only for this independent sample", () => {
    const questions = relatedSchoolQuestions("deadlock-handling", true);
    expect(questions).toHaveLength(1);
    expect(questions[0]?.options).toEqual(["挂起进程", "剥夺资源", "提高进程优先级", "降低进程优先级"]);
    expect(questions[0]?.answer).toBe("B");
    expect(questions[0]?.sources.every(s => s.locator.includes("第7题"))).toBe(true);
    expect(relatedSchoolQuestions("untrusted-topic")).toEqual([]);
    expect(relatedSchoolQuestions("untrusted-topic", true)).toEqual([]);
  });
});
