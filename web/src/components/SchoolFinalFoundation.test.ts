import { afterEach, describe, expect, it, vi } from 'vitest';
import { mountWithRouter } from '../test/mountWithRouter';
import original from '../data/schoolFinal.json';
import foundation from '../data/schoolFinalFoundation.json';
import { schoolFinal } from '../schoolFinal';
import { schoolQuestionReviewTopic, schoolQuestionReviewHash } from '../schoolFinalPractice';
import SchoolFinalPractice from './SchoolFinalPractice.vue';
import SchoolFinalEssential from './SchoolFinalEssential.vue';

describe('foundation wrong-answer to exact explanation loop',()=>{
  afterEach(()=>vi.unstubAllGlobals());
  it('preserves all original questions/options/answers/sources and maps every one to actual teaching',()=>{
    for(const q of schoolFinal.bank){
      const {feedback,steps,...unchanged}=q;
      expect(unchanged).toEqual(original.bank.find(item=>item.id===q.id));
      expect(Object.keys(feedback!).sort()).toEqual(['A','B','C','D']);
      expect(new Set(Object.values(feedback!)).size).toBe(4);
      expect(steps).toHaveLength(3);
      const topic=schoolQuestionReviewTopic(q.id)!;
      expect(topic).toBeDefined();
      const hash=schoolQuestionReviewHash(topic,q.id);
      expect(topic.blocks.some(block=>`#teaching-block-${block.source_id}`===hash)).toBe(true);
    }
    expect(schoolQuestionReviewTopic('not-a-school-question')).toBeUndefined();
  });
  it('gives the selected feedback and specific review for all 96 choices, with no formal attempt writes',async()=>{
    const fetch=vi.fn();vi.stubGlobal('fetch',fetch);
    const w=await mountWithRouter(SchoolFinalPractice,`/learn/final/practice?courseId=${schoolFinal.course_id}`);
    for(const chapter of [...new Set(schoolFinal.bank.map(q=>q.chapter))]){
      await w.get('select').setValue(chapter);
      for(const question of schoolFinal.bank.filter(q=>q.chapter===chapter)){
        const row=w.get(`[data-school-question="${question.id}"]`);
        expect(row.find('[data-question-review]').exists()).toBe(false);
        expect(row.text()).not.toContain(question.sources[1]!.locator);
        for(const choice of ['A','B','C','D']){
          await row.get(`input[value="${choice}"]`).setValue();
          expect(row.find('[role="status"]').exists()).toBe(false);
          await row.get('button').trigger('click');
          expect(row.get('[role="status"]').text()).toContain(question.feedback![choice]);
          expect(row.findAll('ol li').map(li=>li.text())).toEqual(question.steps);
          const topic=schoolQuestionReviewTopic(question.id)!;
          expect(row.get('[data-question-review]').attributes('href')).toBe(`/learn/final/essentials/${topic.id}?courseId=${schoolFinal.course_id}${schoolQuestionReviewHash(topic,question.id)}`);
        }
      }
    }
    expect(w.text()).toContain('本轮已核对 24 / 24');
    expect(fetch).not.toHaveBeenCalled();w.unmount();
  });
  it('opens a source-backed supplemental exact anchor in the needed reading layer',async()=>{
    const repair=foundation.questions.find(q=>q.id==='TEACHER-14')!;
    const w=await mountWithRouter(SchoolFinalEssential,`/learn/final/essentials/${repair.review_topic}?courseId=${schoolFinal.course_id}#teaching-block-${repair.review_source_id}`);
    expect(w.get('[data-guided-reading]').attributes('open')).toBeDefined();
    expect(w.get(`#teaching-block-${repair.review_source_id}`).text()).toContain('逻辑地址0—999');
    expect(w.get(`#teaching-block-${repair.review_source_id}`).text()).toContain('先拿逻辑地址');
    w.unmount();
  });
  it('keeps the file original fill-in questions neutral and reference-free before explicit self-check',async()=>{
    const fetch=vi.fn();vi.stubGlobal('fetch',fetch);
    const w=await mountWithRouter(SchoolFinalPractice,`/learn/final/practice?courseId=${schoolFinal.course_id}&topic=file-basics&mode=independent`);
    expect(w.findAll('[data-school-question]')).toHaveLength(1);
    expect(w.findAll('input[type="radio"]')).toHaveLength(0);
    expect(w.get('button').attributes('disabled')).toBeDefined();
    expect(w.find('[data-written-reference]').exists()).toBe(false);
    await w.get('textarea').setValue('先独立写出两题答案');await w.get('button').trigger('click');
    expect(w.get('[role="status"]').text()).toContain('对照要点，自查作答');
    expect(w.get('[data-written-reference]').text()).toContain('文件物理地址');
    expect(w.get('[data-written-reference]').text()).toContain('空闲物理块');
    expect(w.get('[role="status"]').classes()).not.toContain('is-correct');
    await w.get('textarea').setValue('修改自己的回答');expect(w.find('[role="status"]').exists()).toBe(false);
    expect(fetch).not.toHaveBeenCalled();w.unmount();
  });
});
