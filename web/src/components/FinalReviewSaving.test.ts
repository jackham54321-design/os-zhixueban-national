import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushPromises } from '@vue/test-utils';
import { mountWithRouter } from '../test/mountWithRouter';
import { loadSchoolProgress, saveSchoolProgress, type SchoolPracticeProgress } from '../api';
import FinalReviewProblem from './FinalReviewProblem.vue';
import FinalReviewSample from './FinalReviewSample.vue';

vi.mock('../api',async original=>({...await original<typeof import('../api')>(),loadSchoolProgress:vi.fn(),saveSchoolProgress:vi.fn()}));
const course='308cfdbc-785b-426a-bd04-e14fb70bface',digest='a'.repeat(64);
let stored:Record<string,SchoolPracticeProgress>={};
const key=(scope:{topic_id:string;practice_mode:string})=>scope.topic_id+':'+scope.practice_mode;
beforeEach(()=>{
  localStorage.clear();sessionStorage.clear();stored={};
  vi.mocked(loadSchoolProgress).mockImplementation(async scope=>stored[key(scope)]??({...scope,user_id:'student',bank_sha256:digest,revision:0,saved_at:null,snapshot:null,formal_grading:false}));
  vi.mocked(saveSchoolProgress).mockImplementation(async c=>stored[key(c)]={course_id:c.course_id,topic_id:c.topic_id,practice_mode:c.practice_mode,user_id:'student',bank_sha256:digest,revision:c.expected_revision+1,saved_at:'2026-10-23T00:00:00Z',snapshot:c.snapshot,formal_grading:false});
});
afterEach(()=>vi.clearAllMocks());

describe('original school homework and optional variants save their own self-check work',()=>{
  for(const [slug,mode] of [['bridge','independent'],['pipeline','independent'],['pipeline','variant'],['file-directory','variant'],['file-linked','variant'],['file-bitmap','variant']]){
    it(`${slug}/${mode} resumes text and reference state after a new login`,async()=>{
      const route=`${slug==='pipeline'?'/learn/final/sample':'/learn/final/problems/'+slug}?courseId=${course}&mode=${mode}`;
      const component=slug==='pipeline'?FinalReviewSample:FinalReviewProblem;
      const a=await mountWithRouter(component,route);await flushPromises();
      expect(a.get('textarea').attributes('disabled')).toBeUndefined();
      await a.get('textarea').setValue('先判断条件\n再写完整的独立过程');
      await a.get('[data-original-written] > button').trigger('click');
      await a.get('.school-save-state button').trigger('click');await flushPromises();
      expect(a.get('[data-written-reference]').text().length).toBeGreaterThan(20);
      expect(stored[slug+':'+mode].formal_grading).toBe(false);a.unmount();await flushPromises();
      const b=await mountWithRouter(component,route,{accessToken:'new-token',refreshKey:1});await flushPromises();
      expect((b.get('textarea').element as HTMLTextAreaElement).value).toBe('先判断条件\n再写完整的独立过程');
      expect(b.find('[data-written-reference]').exists()).toBe(true);
      await b.get('textarea').setValue('修改答案，先不核对');await b.get('.school-save-state button').trigger('click');await flushPromises();
      expect(b.find('[data-written-reference]').exists()).toBe(false);b.unmount();await flushPromises();
      const c=await mountWithRouter(component,route);await flushPromises();
      expect(c.find('[data-written-reference]').exists()).toBe(false);
      expect((c.get('textarea').element as HTMLTextAreaElement).value).toBe('修改答案，先不核对');c.unmount();
    });
  }
});
