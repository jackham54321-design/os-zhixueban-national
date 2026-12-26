import { afterEach, describe, expect, it, vi } from 'vitest';
import { mountWithRouter } from '../test/mountWithRouter';
import writing from '../data/schoolFinalWriting.json';
import { schoolFinal } from '../schoolFinal';
import { schoolTopicPracticeRoute } from '../schoolFinalPractice';
import SchoolFinalPractice from './SchoolFinalPractice.vue';

describe('complete school short-answer self-checks',()=>{
  afterEach(()=>vi.unstubAllGlobals());
  it.each(writing.items)('keeps scope paragraph $scope_paragraph complete, neutral and linked to every required explanation',async item=>{
    const fetch=vi.fn();vi.stubGlobal('fetch',fetch);
    const id=item.topic_ids[0]!;
    const topic=schoolFinal.topics.find(t=>t.id===id)!;
    expect(schoolTopicPracticeRoute(topic,schoolFinal.course_id).query.mode).toBe('scope');
    for(const review of item.reviews){
      expect(schoolFinal.topics.find(t=>t.id===review.topic_id)!.blocks.some(b=>b.source_id===review.source_id)).toBe(true);
    }
    const w=await mountWithRouter(SchoolFinalPractice,`/learn/final/practice?courseId=${schoolFinal.course_id}&topic=${id}&mode=scope`);
    expect(w.get('legend').text()).toBe(item.independent.question.trim());
    expect(w.findAll('input[type="radio"]')).toHaveLength(0);
    expect(w.find('[role="status"]').exists()).toBe(false);
    expect(w.find('[data-written-reference]').exists()).toBe(false);
    expect(w.text()).not.toContain(item.independent.sources[1]!.locator);
    await w.get('textarea').setValue(' \n ');expect(w.get('button').attributes('disabled')).toBeDefined();
    await w.get('textarea').setValue('我先自己完整写一遍');await w.get('button').trigger('click');
    expect(w.get('[data-written-reference]').text()).toBe(item.independent.answer);
    expect(w.get('[role="status"]').text()).not.toContain('答对了');
    expect(w.get('[role="status"]').classes()).not.toContain('is-correct');
    expect(w.findAll('ol li').map(li=>li.text())).toEqual(item.independent.steps);
    expect(w.findAll('[data-question-review]').map(link=>link.attributes('href'))).toEqual(item.reviews.map(review=>`/learn/final/essentials/${review.topic_id}?courseId=${schoolFinal.course_id}#teaching-block-${review.source_id}`));
    await w.get('textarea').setValue('修改我的答法');expect(w.find('[role="status"]').exists()).toBe(false);
    expect(fetch).not.toHaveBeenCalled();w.unmount();
  });
  it('clears the old draft and reference when changing topic or exercise mode',async()=>{
    const url=`/learn/final/practice?courseId=${schoolFinal.course_id}`;
    const w=await mountWithRouter(SchoolFinalPractice,url+'&topic=deadlock-basics&mode=scope');
    await w.get('textarea').setValue('四项条件与四种处理办法');await w.get('button').trigger('click');
    expect(w.findAll('[data-question-review]')).toHaveLength(3);
    await w.vm.$router.push(url+'&topic=io-control&mode=scope');
    expect((w.get('textarea').element as HTMLTextAreaElement).value).toBe('');
    expect(w.find('[data-written-reference]').exists()).toBe(false);
    await w.vm.$router.push(url+'&topic=io-control&mode=independent');
    expect(w.findAll('input[type="radio"]')).toHaveLength(4);
    expect(w.find('[role="status"]').exists()).toBe(false);w.unmount();
  });
  it('does not use an unrelated scope question as a fallback',async()=>{
    for(const query of ['topic=unknown','topic=file-basics','']){
      const w=await mountWithRouter(SchoolFinalPractice,`/learn/final/practice?courseId=${schoolFinal.course_id}&mode=scope&${query}`);
      expect(w.findAll('[data-school-question]')).toHaveLength(0);w.unmount();
    }
  });
});
