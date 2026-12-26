import { describe, expect, it, vi, afterEach } from "vitest";
import { mountWithRouter } from "../test/mountWithRouter";
import { schoolFinal } from "../schoolFinal";
import SchoolFinalPractice from "./SchoolFinalPractice.vue";

describe("teacher-source final practice",()=>{
  afterEach(()=>vi.unstubAllGlobals());
  it("checks an explicit answer, hides stale feedback on change, and never writes academic attempts",async()=>{
    const fetch=vi.fn();vi.stubGlobal("fetch",fetch);
    const w=await mountWithRouter(SchoolFinalPractice,`/learn/final/practice?courseId=${schoolFinal.course_id}`);
    const q=w.get('[data-school-question="TEACHER-01"]');
    expect(q.find('[role="status"]').exists()).toBe(false);
    expect(q.get('button').attributes('disabled')).toBeDefined();
    await q.get('input[value="A"]').setValue();await q.get('button').trigger('click');
    expect(q.get('[role="status"]').text()).toContain('正确答案是D');
    await q.get('input[value="D"]').setValue();
    expect(q.find('[role="status"]').exists()).toBe(false);
    await q.get('button').trigger('click');
    expect(q.get('[role="status"]').text()).toContain('答对了');
    expect(w.text()).toContain('本轮已核对 1 / 24');
    expect(fetch).not.toHaveBeenCalled();w.unmount();
  });
  it("keeps three sourced questions per chapter and all eight chapters reachable",async()=>{
    const w=await mountWithRouter(SchoolFinalPractice,`/learn/final/practice?courseId=${schoolFinal.course_id}`);
    const chapters=[...new Set(schoolFinal.bank.map(q=>q.chapter))];expect(chapters).toHaveLength(8);
    for(const c of chapters){await w.get('select').setValue(c);expect(w.findAll('[data-school-question]')).toHaveLength(3);expect(w.text()).toContain('原题来源');}
    w.unmount();
  });
  it("does not expose this local school pool for a different course",async()=>{
    const w=await mountWithRouter(SchoolFinalPractice,'/learn/final/practice?courseId=other');
    expect(w.findAll('[data-school-question]')).toHaveLength(0);w.unmount();
  });
  it("opens only the lesson's matching original questions instead of defaulting to Introduction",async()=>{
    const w=await mountWithRouter(SchoolFinalPractice,`/learn/final/practice?courseId=${schoolFinal.course_id}&topic=deadlock-handling`);
    expect(w.findAll('[data-school-question]').map(q=>q.attributes('data-school-question'))).toEqual(['TEACHER-10','TEACHER-12']);
    expect(w.find('select').exists()).toBe(false);
    expect(w.get('[data-return-to-topic]').attributes('href')).toContain('/essentials/deadlock-handling');
    const q=w.get('[data-school-question="TEACHER-10"]');
    await q.get('input[value="A"]').setValue();await q.get('button').trigger('click');
    expect(q.get('[data-question-review]').attributes('href')).toContain('#teaching-block-SCHOOL-deadlock-handling-detail-2');
    w.unmount();
  });
  it("keeps independent original Q7 unspoiled, gives choice-specific feedback and clears it on change",async()=>{
    const fetch=vi.fn();vi.stubGlobal('fetch',fetch);
    const w=await mountWithRouter(SchoolFinalPractice,`/learn/final/practice?courseId=${schoolFinal.course_id}&topic=deadlock-handling&mode=independent`);
    expect(w.findAll('[data-school-question]')).toHaveLength(1);
    const q=w.get('[data-school-question="TEACHER-DEADLOCK-07"]');
    expect(q.find('[role="status"]').exists()).toBe(false);
    expect(q.text()).not.toContain('答案B');
    expect(q.text()).not.toContain('识题眼');
    expect(q.find('label.is-correct').exists()).toBe(false);
    await q.get('input[value="A"]').setValue();await q.get('button').trigger('click');
    expect(q.get('[role="status"]').text()).toContain('挂起本身不等于回收资源');
    expect(q.get('[data-question-review]').attributes('href')).toContain('#teaching-block-SCHOOL-deadlock-handling-detail-5');
    expect(q.get('[role="status"]').findAll('ol li')).toHaveLength(3);
    await q.get('input[value="B"]').setValue();
    expect(q.find('[role="status"]').exists()).toBe(false);
    await q.get('button').trigger('click');expect(q.get('[role="status"]').text()).toContain('答对了');
    expect(fetch).not.toHaveBeenCalled();w.unmount();
  });
  it("does not silently substitute generic exercises for an unknown topic or unsupported mode",async()=>{
    for(const suffix of ['topic=unknown','topic=unknown&mode=independent','topic=mailbox-types&mode=unknown','topic=deadlock-handling&mode=unknown']){
      const w=await mountWithRouter(SchoolFinalPractice,`/learn/final/practice?courseId=${schoolFinal.course_id}&${suffix}`);
      expect(w.findAll('[data-school-question]')).toHaveLength(0);w.unmount();
    }
  });
});
