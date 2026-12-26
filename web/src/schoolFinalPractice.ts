import { schoolFinal, type SchoolQuestion, type SchoolTopic } from "./schoolFinal";
import guided from "./data/deadlockGuided.json";
import guidedBatch from "./data/schoolFinalGuidedR2.json";
import guidedBatch3 from "./data/schoolFinalGuidedR3.json";
import guidedBatch4 from "./data/schoolFinalGuidedR4.json";
import guidedBatch5 from "./data/schoolFinalGuidedR5.json";
import guidedBatch6 from "./data/schoolFinalGuidedR6.json";
import guidedBatch7 from "./data/schoolFinalGuidedR7.json";
import guidedBatch8 from "./data/schoolFinalGuidedR8.json";
import guidedBatch9 from "./data/schoolFinalGuidedR9.json";
import guidedBatch10 from "./data/schoolFinalGuidedR10.json";
import foundation from "./data/schoolFinalFoundation.json";
import writing from "./data/schoolFinalWriting.json";

// Only link matching school questions. Guided topics can supplement the generic
// pool with their own source-backed original; never substitute a whole chapter.
export const relatedSchoolQuestionIds: Record<string, string[]> = {
  "os-functions": ["TEACHER-01", "TEACHER-02"],
  "process-program": ["TEACHER-05"],
  "critical-section": ["TEACHER-07", "TEACHER-08", "TEACHER-09"],
  "deadlock-basics": ["TEACHER-10"],
  "static-allocation": ["TEACHER-DEADLOCK-FILL-02"], "paging-tradeoffs": ["TEACHER-MEMORY-JUDGE-11"],
  "process-states": ["TEACHER-04", "TEACHER-06"],
  "process-thread": ["TEACHER-THREAD-07"], "io-control": ["TEACHER-IO-16"], "os-characteristics": ["TEACHER-INTRO-08"], "concurrent-execution": ["TEACHER-CONCURRENT-12"],
  "buffering-basics": ["TEACHER-20", "TEACHER-21"],
  "paging-segmentation": ["TEACHER-MEMORY-09"], "locality-principle": ["TEACHER-18"],
  "page-fault-interrupt": ["TEACHER-16", "TEACHER-17"],
  "mailbox-types": ["TEACHER-SCOPE-25"], "scheduling-levels": ["TEACHER-SCHEDULING-12"], "linking-modes": ["TEACHER-SCOPE-33"],
  "hrrn-basics": ["TEACHER-11", "TEACHER-SCOPE-30"], "storage-hierarchy": ["TEACHER-SCOPE-32"],
  "partition-algorithms": ["TEACHER-13", "TEACHER-15"],
  "deadlock-handling": ["TEACHER-10", "TEACHER-12"],
  "pcb-basics": ["TEACHER-PCB-18"], "system-call-basics": ["TEACHER-03"],
  "file-basics": ["TEACHER-22", "TEACHER-23", "TEACHER-24"],
};
relatedSchoolQuestionIds['paging-segmentation'].unshift('TEACHER-14');
relatedSchoolQuestionIds['io-control'].unshift('TEACHER-19');
export const deadlockGuided = guided;
export type SchoolPracticeQuestion = SchoolQuestion & {
  // Written teacher scope questions are self-checked; omitted means the existing MC flow.
  response_kind?: string;
  response_limit?: number;
  feedback?: Record<string, string>;
  steps?: string[];
  parts?: string[];
  tables?: { caption: string; headers: string[]; rows: string[][] }[];
  reviews?: { path: string; hash: string }[];
};
type GuidedSchoolTopic = {
  copy: typeof guided.copy;
  independent: SchoolPracticeQuestion;
  review_hash?: string;
};
export function guidedSchoolTopic(topicId: string): GuidedSchoolTopic | undefined {
  if (topicId === 'file-basics') return foundation.guide;
  return topicId === 'deadlock-handling' ? guided : guidedBatch.topics.find(t => t.id === topicId) ?? guidedBatch3.topics.find(t => t.id === topicId) ?? guidedBatch4.topics.find(t => t.id === topicId) ?? guidedBatch5.topics.find(t => t.id === topicId) ?? guidedBatch6.topics.find(t => t.id === topicId) ?? guidedBatch7.topics.find(t => t.id === topicId) ?? guidedBatch8.topics.find(t => t.id === topicId) ?? guidedBatch9.topics.find(t => t.id === topicId) ?? guidedBatch10.topics.find(t => t.id === topicId);
}
export function relatedSchoolQuestions(topicId: string, independent = false): SchoolPracticeQuestion[] {
  if (!schoolFinal.topics.some(t => t.id === topicId)) return [];
  if (independent) {
    const topic = guidedSchoolTopic(topicId);
    return topic ? [topic.independent] : [];
  }
  const ids = relatedSchoolQuestionIds[topicId] ?? [];
  const extra = guidedSchoolTopic(topicId)?.independent;
  return ids.map(id => schoolFinal.bank.find(q => q.id === id) ?? (extra?.id === id ? extra : undefined))
    .filter((q): q is SchoolPracticeQuestion => Boolean(q));
}
type PracticeLink = { path: string; query: { courseId: string; topic?: string; mode?: string }; hash?: string };
export function schoolScopeWriting(topicId: string) {
  return writing.items.find(item => item.topic_ids.includes(topicId));
}
export function schoolTopicPracticeRoute(topic: SchoolTopic, courseId: string): PracticeLink {
  if (schoolScopeWriting(topic.id)) {
    return {path:'/learn/final/practice',query:{courseId,topic:topic.id,mode:'scope'}};
  }
  if (guidedSchoolTopic(topic.id)) {
    return { path: "/learn/final/practice", query: { courseId, topic: topic.id, mode: "independent" } };
  }
  if (relatedSchoolQuestions(topic.id).length) {
    return { path: "/learn/final/practice", query: { courseId, topic: topic.id } };
  }
  return { path: `/learn/final/essentials/${topic.id}`, query: { courseId }, hash: "#school-answer" };
}
export function schoolQuestionReviewHash(topic: SchoolTopic, questionId: string): string {
  const guidedTopic = guidedSchoolTopic(topic.id);
  if (guidedTopic?.independent.id === questionId && guidedTopic.review_hash) return guidedTopic.review_hash;
  const foundationReview = foundation.questions.find(item => item.id === questionId && item.review_topic === topic.id);
  if (foundationReview) return `#teaching-block-${foundationReview.review_source_id}`;
  const deadlockDetail: Record<string, number> = { "TEACHER-10": 2, "TEACHER-12": 3, "TEACHER-DEADLOCK-07": 5 };
  const sourceId = topic.id === "deadlock-handling" && deadlockDetail[questionId]
    ? `SCHOOL-deadlock-handling-detail-${deadlockDetail[questionId]}`
    : topic.blocks.find(b => b.payload && !Array.isArray(b.payload) && b.payload.reading_layer === "detail")?.source_id;
  return sourceId ? `#teaching-block-${sourceId}` : "#school-answer";
}
export function schoolQuestionReviewTopic(questionId: string): SchoolTopic | undefined {
  const review = foundation.questions.find(item => item.id === questionId);
  return review && schoolFinal.topics.find(topic => topic.id === review.review_topic);
}
