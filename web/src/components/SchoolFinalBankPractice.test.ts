import bank from '../../../backend/src/os_agent_system/modules/learning/data/school_final_bank_v1.json';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushPromises } from '@vue/test-utils';
import { mountWithRouter } from '../test/mountWithRouter';
import { ApiError, loadSchoolBank, selectSchoolBank, loadSchoolProgress, saveSchoolProgress, type SchoolBankCatalog, type SchoolBankMode, type SchoolBankQuestion } from '../api';
import SchoolFinalBankPractice from './SchoolFinalBankPractice.vue';

vi.mock('../api', async original => ({...await original<typeof import('../api')>(), loadSchoolBank:vi.fn(), selectSchoolBank:vi.fn(),loadSchoolProgress:vi.fn(),saveSchoolProgress:vi.fn()}));
const kinds:Record<SchoolBankMode,string> = {foundation:'choice',writing:'written',problem:'problem'};
const all = bank.questions as SchoolBankQuestion[];
const count=(qs:SchoolBankQuestion[])=>({foundation:qs.filter(q=>q.kind==='choice').length,writing:qs.filter(q=>q.kind==='written').length,problem:qs.filter(q=>q.kind==='problem').length});
const catalog:SchoolBankCatalog={bank_id:bank.bank_id,bank_sha256:'fixed',algorithm_version:bank.algorithm_version,course_id:bank.course_id,
  question_count:59,counts:count(all),legacy_excluded_count:89,formal_grading:false,
  sources:bank.sources.map((s:{id:string;filename:string;sha256:string})=>({id:s.id,filename:s.filename,sha256:s.sha256})),
  topics:bank.topics.map((t:{id:string;title:string;path:string})=>({...t,counts:count(all.filter(q=>q.topic_ids.includes(t.id)))})),
  chapters:Array.from({length:8},(_,i)=>({chapter_order:i+1,chapter:all.find(q=>q.chapter_order===i+1)!.chapter,counts:count(all.filter(q=>q.chapter_order===i+1))}))};
beforeEach(()=>{
  localStorage.clear();
  vi.mocked(loadSchoolProgress).mockImplementation(async scope=>({...scope,user_id:'student',bank_sha256:catalog.bank_sha256,revision:0,saved_at:null,snapshot:null,formal_grading:false}));
  vi.mocked(saveSchoolProgress).mockImplementation(async command=>({...command,user_id:'student',revision:command.expected_revision+1,saved_at:'2026-10-23T00:00:00Z',formal_grading:false}));
  vi.mocked(loadSchoolBank).mockResolvedValue(catalog);
  vi.mocked(selectSchoolBank).mockImplementation(async payload=>{
    const qs=all.filter(q=>q.kind===kinds[payload.mode] && (!payload.chapter_order||q.chapter_order===payload.chapter_order) && (!payload.topic_ids||q.topic_ids.some(t=>payload.topic_ids!.includes(t))));
    return {bank_id:catalog.bank_id,bank_sha256:catalog.bank_sha256,algorithm_version:catalog.algorithm_version,mode:payload.mode,random_seed:payload.random_seed,available:qs.length,questions:qs.slice(0,payload.question_count),formal_grading:false};
  });
});
afterEach(()=>{vi.clearAllMocks();vi.unstubAllGlobals();});

describe('local independent school bank connection',()=>{
  it('restores the saved chapter, seed, responses and checked state instead of drawing again',async()=>{
    const qs=all.filter(q=>q.kind==='choice'&&q.chapter_order===5);
    const selection={course_id:bank.course_id,mode:'foundation' as const,question_count:qs.length,random_seed:987,chapter_order:5};
    vi.mocked(loadSchoolProgress).mockResolvedValueOnce({course_id:bank.course_id,topic_id:'',practice_mode:'default',
      user_id:'student',bank_sha256:catalog.bank_sha256,revision:4,saved_at:'2026-10-23T00:00:00Z',formal_grading:false,
      snapshot:{selection,question_ids:qs.map(q=>q.id),responses:{[qs[0].id]:{answer:'A',checked:true}}}});
    const w=await mountWithRouter(SchoolFinalBankPractice,`/learn/final/practice?courseId=${bank.course_id}`);await flushPromises();
    expect(selectSchoolBank).toHaveBeenLastCalledWith(selection,'token');
    expect((w.get('[aria-label="选择练习范围"]').element as HTMLSelectElement).value).toBe('5');
    expect((w.get(`[data-school-question="${qs[0].id}"] input[value=A]`).element as HTMLInputElement).checked).toBe(true);
    expect(w.find(`[data-school-question="${qs[0].id}"] [role=status]`).exists()).toBe(true);
    await w.get(`[data-school-question="${qs[0].id}"] input[value=B]`).setValue();
    expect(w.find(`[data-school-question="${qs[0].id}"] [role=status]`).exists()).toBe(false);
    await w.get('.school-save-state button').trigger('click');await flushPromises();
    expect(saveSchoolProgress).toHaveBeenLastCalledWith(expect.objectContaining({expected_revision:4,
      snapshot:expect.objectContaining({responses:{[qs[0].id]:{answer:'B',checked:false}}})}),'token');
    w.unmount();
  });
  it('uses backend selection and sources, keeps answer hidden until checked, and resets changed answers',async()=>{
    const w=await mountWithRouter(SchoolFinalBankPractice,`/learn/final/practice?courseId=${bank.course_id}`);await flushPromises();
    expect(selectSchoolBank).toHaveBeenCalledWith(expect.objectContaining({mode:'foundation',question_count:8}), 'token');
    const first=all.find(q=>q.id==='SF-CHOICE-01')!;
    const q=w.get(`[data-school-question="${first.id}"]`);
    expect(q.find('[role=status]').exists()).toBe(false);
    expect(q.text()).not.toContain(first.explanation);
    await q.get('input[value=A]').setValue();await q.get('button').trigger('click');
    expect(q.get('[role=status]').text()).toContain(first.options[0].feedback);
    expect(q.get('[data-question-review]').attributes('href')).toContain(first.reviews[0].hash);
    await q.get('input[value=D]').setValue();expect(q.find('[role=status]').exists()).toBe(false);
    expect(q.text()).toContain(catalog.sources.find(s=>s.id===first.sources[0].source_id)!.filename);
    w.unmount();
  });
  it('preserves all 18 teacher scope routes as written self-check instead of scoring them',async()=>{
    const writing=all.filter(q=>q.standardized_type==='简答题');
    for(const question of writing){
      const topic=question.topic_ids[0];
      const w=await mountWithRouter(SchoolFinalBankPractice,`/learn/final/practice?courseId=${bank.course_id}&topic=${topic}&mode=scope`);await flushPromises();
      expect(w.findAll('textarea')).toHaveLength(1);expect(w.findAll('input[type=radio]')).toHaveLength(0);
      expect(w.text()).not.toContain(question.answer);
      await w.get('textarea').setValue('我的完整作答');await w.get('[data-school-question] button').trigger('click');
      expect(w.get('[data-written-reference]').text()).toBe(question.answer);
      expect(w.findAll('[data-question-review]')).toHaveLength(question.reviews.length);
      expect(w.text()).toContain('不计入正式成绩');w.unmount();
    }
  });
  it('renders complete multi-part problems and tables, without revealing answers on input',async()=>{
    const w=await mountWithRouter(SchoolFinalBankPractice,`/learn/final/practice?courseId=${bank.course_id}`);await flushPromises();
    await w.get('[aria-label="选择练习类型"]').setValue('problem');await flushPromises();
    const q=all.find(q=>q.kind==='problem')!;
    expect(w.findAll('textarea')).toHaveLength(1);
    expect(w.findAll('.school-question-parts li')).toHaveLength(q.prompt.parts.length);
    expect(w.findAll('table')).toHaveLength(q.prompt.tables.length);
    for(const part of q.prompt.parts)expect(w.text()).toContain(part);
    for(const table of q.prompt.tables)for(const row of table.rows)for(const cell of row)expect(w.text()).toContain(cell);
    expect(w.find('[data-written-reference]').exists()).toBe(false);w.unmount();
  });
  it('allows a complete multi-algorithm solution longer than the old 2000-character limit',async()=>{
    const reference=all.find(q=>q.original_id==='replacement')!;
    expect(reference.answer.length).toBeGreaterThan(2000);
    const w=await mountWithRouter(SchoolFinalBankPractice,`/learn/final/practice?courseId=${bank.course_id}&topic=replacement&mode=independent`);await flushPromises();
    expect(Number(w.get('textarea').attributes('maxlength'))).toBeGreaterThan(reference.answer.length);
    await w.get('textarea').setValue(reference.answer);
    expect((w.get('textarea').element as HTMLTextAreaElement).value).toBe(reference.answer);
    expect(w.find('[data-written-reference]').exists()).toBe(false);w.unmount();
  });
  it('returns a comprehensive question to its own lecture before revealing the answer',async()=>{
    const w=await mountWithRouter(SchoolFinalBankPractice,`/learn/final/practice?courseId=${bank.course_id}&topic=bridge&mode=independent`);await flushPromises();
    expect(w.get('[data-return-to-topic]').attributes('href')).toBe(`/learn/final/problems/bridge?courseId=${bank.course_id}`);
    expect(w.text()).not.toContain('按章选练，答完马上核对原因');
    expect(w.find('[data-written-reference]').exists()).toBe(false);w.unmount();
  });
  it('fails closed on server errors or a mismatched bank instead of using the old pool',async()=>{
    for(const failure of ['network','version']){
      if(failure==='network')vi.mocked(loadSchoolBank).mockRejectedValueOnce(new ApiError(503,'school_final_bank_unavailable',{}));
      else vi.mocked(selectSchoolBank).mockResolvedValueOnce({bank_id:'foreign',bank_sha256:'wrong',algorithm_version:'legacy',questions:[],available:0,mode:'foundation',random_seed:0,formal_grading:false});
      const w=await mountWithRouter(SchoolFinalBankPractice,`/learn/final/practice?courseId=${bank.course_id}`);await flushPromises();
      expect(w.find('[role=alert]').exists()).toBe(true);expect(w.findAll('[data-school-question]')).toHaveLength(0);w.unmount();
    }
  });
  it('resets chapter on mode changes and disables empty chapters, with an error recovery action',async()=>{
    const w=await mountWithRouter(SchoolFinalBankPractice,`/learn/final/practice?courseId=${bank.course_id}`);await flushPromises();
    await w.get('[aria-label="选择练习范围"]').setValue('2');await flushPromises();
    await w.get('[aria-label="选择练习类型"]').setValue('problem');await flushPromises();
    expect(w.find('[role=alert]').exists()).toBe(false);
    expect((w.get('[aria-label="选择练习范围"]').element as HTMLSelectElement).value).toBe('all');
    expect(w.get('option[value="2"]').attributes('disabled')).toBeDefined();
    vi.mocked(selectSchoolBank).mockRejectedValueOnce(new Error('暂时无法读取'));
    await w.get('.bank-controls button').trigger('click');await flushPromises();
    expect(w.find('[role=alert]').exists()).toBe(true);
    const reset=w.findAll('button').find(b=>b.text()==='回到全部章节基础题')!;
    await reset.trigger('click');await flushPromises();
    expect(w.find('[role=alert]').exists()).toBe(false);
    expect((w.get('[aria-label="选择练习类型"]').element as HTMLSelectElement).value).toBe('foundation');w.unmount();
  });
  it('rejects unknown course, topic and mode without silently substituting a chapter',async()=>{
    for(const query of ['courseId=other',`courseId=${bank.course_id}&topic=unknown`,`courseId=${bank.course_id}&topic=pcb-basics&mode=other`]){
      const w=await mountWithRouter(SchoolFinalBankPractice,`/learn/final/practice?${query}`);await flushPromises();
      expect(w.find('[role=alert]').exists()).toBe(true);expect(w.findAll('[data-school-question]')).toHaveLength(0);w.unmount();
    }
  });
  it('ignores a stale selection response after navigation to a different topic',async()=>{
    let finish!:(value:Awaited<ReturnType<typeof selectSchoolBank>>)=>void;
    vi.mocked(selectSchoolBank).mockReturnValueOnce(new Promise(resolve=>{finish=resolve;}));
    const w=await mountWithRouter(SchoolFinalBankPractice,`/learn/final/practice?courseId=${bank.course_id}`);await flushPromises();
    await w.vm.$router.push(`/learn/final/practice?courseId=${bank.course_id}&topic=pcb-basics&mode=independent`);await flushPromises();
    expect(w.findAll('[data-school-question]')).toHaveLength(1);
    const before=w.get('[data-school-question]').attributes('data-school-question');
    finish({bank_id:catalog.bank_id,bank_sha256:catalog.bank_sha256,algorithm_version:catalog.algorithm_version,mode:'foundation',random_seed:1,available:25,questions:[all[0]],formal_grading:false});await flushPromises();
    expect(w.get('[data-school-question]').attributes('data-school-question')).toBe(before);w.unmount();
  });
});
