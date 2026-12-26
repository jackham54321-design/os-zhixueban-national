import { describe, expect, it } from "vitest";
import { schoolFinal, schoolFinalCourse } from "./schoolFinal";
import scope from "./data/finalReviewScope.json";
import { networkFinalProblemSlugs, finalScopeReviewPending } from "./finalReviewScope";

describe("approved school review scope",()=>{
  it("records the actual six retained and ten rejected decisions without reopening the old pool",()=>{
    expect(scope.status).toBe('scope_review_complete');
    expect(scope.items.filter(i=>i.decision==='yes').map(i=>i.id)).toEqual(['N01','N03','N04','N06','N08','N09']);
    expect(scope.items.filter(i=>i.decision==='no')).toHaveLength(10);
    expect(scope.items.filter(i=>i.existing_slug).every(i=>i.decision==='no')).toBe(true);
    expect(finalScopeReviewPending(scope.course_id,scope.content_version_id)).toBe(true);
    expect(schoolFinalCourse('other')).toBe(false);
  });
  it("uses paired school originals for every question and no rejected network problem",()=>{
    expect(schoolFinal.bank).toHaveLength(24);expect(new Set(schoolFinal.bank.map(q=>q.id)).size).toBe(24);
    for(const q of schoolFinal.bank){expect(q.options).toHaveLength(4);expect('ABCD').toContain(q.answer);expect(q.explanation.length).toBeGreaterThan(12);expect(q.sources).toHaveLength(2);expect(q.sources.every(s=>s.path.includes('/习题/'))).toBe(true);expect(q.sources.every(s=>s.locator.includes('选择题第'))).toBe(true);}
    expect(schoolFinal.sources).toHaveLength(17);
    expect(schoolFinal.topics).toHaveLength(25);
    for(const t of schoolFinal.topics){expect(networkFinalProblemSlugs.has(t.id)).toBe(false);expect(t.blocks.some(b=>b.payload && !Array.isArray(b.payload) && b.payload.kind==='supplemental_html_demo')).toBe(true);expect(t.sources.length).toBeGreaterThan(0);}
  });
  it("adds teacher-listed short answers with original exercise and slide locators",()=>{
    expect(schoolFinal.topics.slice(6,9).map(t=>t.id)).toEqual(['process-states','process-thread','io-control']);
    expect(schoolFinal.topics.slice(9,12).map(t=>t.id)).toEqual(['os-characteristics','concurrent-execution','buffering-basics']);
    expect(schoolFinal.topics.slice(12,15).map(t=>t.id)).toEqual(['paging-segmentation','locality-principle','page-fault-interrupt']);
    expect(schoolFinal.topics.slice(15,18).map(t=>t.id)).toEqual(['mailbox-types','scheduling-levels','linking-modes']);
    expect(schoolFinal.topics.slice(18,21).map(t=>t.id)).toEqual(['hrrn-basics','storage-hierarchy','partition-algorithms']);
    expect(schoolFinal.topics.slice(21,24).map(t=>t.id)).toEqual(['deadlock-handling','pcb-basics','system-call-basics']);
    expect(schoolFinal.topics[24]?.id).toBe('file-basics');
    expect(new Set(schoolFinal.topics.map(t=>t.id)).size).toBe(25);
    for(const topic of schoolFinal.topics.slice(6,18)) expect(topic.sources.some(s=>s.path.includes('/习题/'))).toBe(true);
    expect(schoolFinal.topics[18]?.sources.some(s=>s.source.includes('自测题四'))).toBe(true);
    expect(schoolFinal.topics[19]?.sources.some(s=>s.source.includes('自测'))).toBe(false);
    expect(schoolFinal.topics[20]?.sources.some(s=>s.path.includes('/习题/'))).toBe(true);
    for(const topic of schoolFinal.topics.slice(6,22)){
      expect(topic.sources.some(s=>s.source.includes('简答题范围')&&s.locator.includes('段'))).toBe(true);
    }
    for(const topic of schoolFinal.topics.slice(22)) expect(topic.sources.some(s=>s.source.includes('简答题范围'))).toBe(false);
    for(const topic of schoolFinal.topics.slice(21)) expect(topic.sources.some(s=>s.path.includes('/习题/'))).toBe(true);
    for(const topic of schoolFinal.topics.slice(6,24)){
      expect(topic.sources.some(s=>s.locator.includes('物理幻灯片'))).toBe(true);
      expect(topic.answer_points.length).toBeGreaterThanOrEqual(4);
    }
  });
});
