import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { defineComponent } from 'vue';
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils';
import { ApiError, loadSchoolProgress, saveSchoolProgress, type SchoolPracticeProgress, type SchoolPracticeScope, type SchoolPracticeSnapshot } from './api';
import { useSchoolFinalProgress } from './useSchoolFinalProgress';

vi.mock('./api',async original=>({...await original<typeof import('./api')>(),loadSchoolProgress:vi.fn(),saveSchoolProgress:vi.fn()}));
const digest='a'.repeat(64);
const scope:SchoolPracticeScope={course_id:'course',topic_id:'bridge',practice_mode:'independent'};
const draft=(answer='独立过程',checked=false):SchoolPracticeSnapshot=>({selection:null,question_ids:['bridge'],responses:{bridge:{answer,checked}}});
const clone=<T>(value:T):T=>JSON.parse(JSON.stringify(value));
let wrappers:VueWrapper[]=[];
let saved:Record<string,SchoolPracticeProgress>={};
let writes:SchoolPracticeProgress[]=[];
function owner(token:string){return token==='token-b'?'student-b':'student-a';}
function result(s:SchoolPracticeScope,token='token-a'):SchoolPracticeProgress {
  return clone(saved[owner(token)]??{...s,user_id:owner(token),bank_sha256:digest,revision:0,saved_at:null,snapshot:null,formal_grading:false});
}
function put(command:Parameters<typeof saveSchoolProgress>[0],token='token-a'){
  const existing=result(command,token);
  if(existing.revision!==command.expected_revision)throw new ApiError(409,'school_final_progress_conflict',{});
  const next:SchoolPracticeProgress={course_id:command.course_id,topic_id:command.topic_id,practice_mode:command.practice_mode,
    user_id:owner(token),bank_sha256:digest,revision:command.expected_revision+1,saved_at:'2026-10-23T00:00:00Z',snapshot:clone(command.snapshot),formal_grading:false};
  saved[owner(token)]=next;writes.push(clone(next));return clone(next);
}
function host(){
  let progress!:ReturnType<typeof useSchoolFinalProgress>;
  wrappers.push(mount(defineComponent({setup(){progress=useSchoolFinalProgress();return()=>null;}})));
  return progress;
}
beforeEach(()=>{
  localStorage.clear();sessionStorage.clear();saved={};writes=[];
  vi.mocked(loadSchoolProgress).mockImplementation(async(s,t)=>result(s,t));
  vi.mocked(saveSchoolProgress).mockImplementation(async(c,t)=>put(c,t));
});
afterEach(async()=>{for(const w of wrappers)w.unmount();wrappers=[];await flushPromises();vi.restoreAllMocks();vi.clearAllMocks();});

describe('account-scoped final practice saving',()=>{
  it('warns before closing with unsynced work, but not for a fresh selection or an acknowledged save',async()=>{
    const warned=()=>{
      const event=new Event('beforeunload',{cancelable:true});
      window.dispatchEvent(event);
      return event.defaultPrevented;
    };
    const a=host();await a.open(scope,digest,'token-a');
    a.update({...draft(),responses:{}});
    expect(warned()).toBe(false);
    a.update(draft('作答暂未保存'));
    expect(warned()).toBe(true);
    vi.mocked(saveSchoolProgress).mockRejectedValueOnce(new ApiError(503,'unavailable',{}));
    expect(await a.flush()).toBe(false);
    expect(warned()).toBe(true);
    expect(await a.flush()).toBe(true);
    expect(warned()).toBe(false);
    a.update(draft('再次修改'));
    wrappers.pop()!.unmount();
    expect(warned()).toBe(false);
  });
  it('restores text and checked state for the same account after a new login token',async()=>{
    const a=host();await a.open(scope,digest,'token-a');a.update(draft('完整过程',true));expect(await a.flush()).toBe(true);
    const b=host();const restored=await b.open(scope,digest,'new-token-for-same-user');
    expect(restored?.snapshot?.responses.bridge).toEqual({answer:'完整过程',checked:true});
    expect(b.status.value).toBe('saved');expect(writes).toHaveLength(1);
  });
  it('recovers a draft on immediate refresh before the debounce sends it',async()=>{
    const a=host();await a.open(scope,digest,'token-a');a.update(draft('尚未发出的字'));
    const b=host();expect((await b.open(scope,digest,'token-a'))?.snapshot?.responses.bridge.answer).toBe('尚未发出的字');
    expect(await b.flush()).toBe(true);expect(saved['student-a'].snapshot?.responses.bridge.answer).toBe('尚未发出的字');
  });
  it('recovers newer typing after the server saved but its response was lost',async()=>{
    vi.mocked(saveSchoolProgress).mockImplementationOnce(async(c,t)=>{put(c,t);throw new ApiError(0,'network',{});});
    const a=host();await a.open(scope,digest,'token-a');a.update(draft('第一段'));expect(await a.flush()).toBe(false);
    a.update(draft('第一段加第二段'));
    const b=host();expect((await b.open(scope,digest,'new-token'))?.snapshot?.responses.bridge.answer).toBe('第一段加第二段');
    expect(await b.flush()).toBe(true);expect(saved['student-a'].revision).toBe(2);
    expect(saved['student-a'].snapshot?.responses.bridge.answer).toBe('第一段加第二段');
  });
  it('keeps unsynchronized account A text out of account B and ignores a late A save',async()=>{
    let finish!:(r:SchoolPracticeProgress)=>void;
    vi.mocked(saveSchoolProgress).mockImplementationOnce(()=>new Promise(resolve=>{finish=resolve;}));
    const a=host();await a.open(scope,digest,'token-a');a.update(draft('A的未同步内容'));const sending=a.flush();
    expect((await a.open(scope,digest,'token-b'))?.snapshot).toBeNull();
    a.update(draft('B自己的内容'));expect(await a.flush()).toBe(true);
    saved['student-a']={...scope,user_id:'student-a',bank_sha256:digest,revision:1,saved_at:null,snapshot:draft('A的未同步内容'),formal_grading:false};
    finish(saved['student-a']);
    await sending;expect(saved['student-b'].snapshot?.responses.bridge.answer).toBe('B自己的内容');
    expect(a.status.value).toBe('saved');
    const later=host();expect((await later.open(scope,digest,'token-a'))?.snapshot?.responses.bridge.answer).toBe('A的未同步内容');
  });
  it('never restores another bank version outbox',async()=>{
    const a=host();await a.open(scope,digest,'token-a');a.update(draft('旧版作答'));
    vi.mocked(loadSchoolProgress).mockResolvedValueOnce({...result(scope),bank_sha256:'b'.repeat(64)});
    const b=host();expect((await b.open(scope,'b'.repeat(64),'token-a'))?.snapshot).toBeNull();
  });
  it('keeps newer typing when an older retry is acknowledged after changing accounts',async()=>{
    vi.mocked(saveSchoolProgress).mockRejectedValueOnce(new ApiError(0,'network',{}));
    const a=host();await a.open(scope,digest,'token-a');a.update(draft('较早的A'));
    expect(await a.flush()).toBe(false);a.update(draft('A之后新增的B'));
    let finish!:()=>void;
    vi.mocked(saveSchoolProgress).mockImplementationOnce((c,t)=>new Promise(resolve=>{finish=()=>resolve(put(c,t));}));
    const retry=a.flush();await a.open(scope,digest,'token-b');finish();await retry;
    expect(saved['student-a'].snapshot?.responses.bridge.answer).toBe('较早的A');
    expect((await a.open(scope,digest,'new-login-a'))?.snapshot?.responses.bridge.answer).toBe('A之后新增的B');
    expect(await a.flush()).toBe(true);
    expect(saved['student-a'].snapshot?.responses.bridge.answer).toBe('A之后新增的B');
  });
  it('does not overwrite another tab until the user explicitly chooses this version',async()=>{
    const a=host();await a.open(scope,digest,'token-a');a.update(draft('本页作答'));
    saved['student-a']={...result(scope),revision:1,snapshot:draft('另一页作答')};
    expect(await a.flush()).toBe(false);expect(a.status.value).toBe('conflict');
    expect(saved['student-a'].snapshot?.responses.bridge.answer).toBe('另一页作答');
    expect(await a.saveCurrentVersion()).toBe(true);expect(saved['student-a'].revision).toBe(2);
    expect(saved['student-a'].snapshot?.responses.bridge.answer).toBe('本页作答');
  });
  it('serializes typing that arrives while the preceding save is in flight',async()=>{
    let finish!:()=>void;
    vi.mocked(saveSchoolProgress).mockImplementationOnce((c,t)=>new Promise(resolve=>{finish=()=>resolve(put(c,t));}));
    const a=host();await a.open(scope,digest,'token-a');a.update(draft('第一段'));const sending=a.flush();
    a.update(draft('第一段和新增内容',true));finish();expect(await sending).toBe(true);
    expect(writes.map(w=>w.revision)).toEqual([1,2]);expect(writes[1].snapshot?.responses.bridge.checked).toBe(true);
    expect(writes[1].snapshot?.responses.bridge.answer).toBe('第一段和新增内容');
  });
  it('ignores an old load response after an account change',async()=>{
    let finish!:(r:SchoolPracticeProgress)=>void;
    vi.mocked(loadSchoolProgress).mockImplementationOnce(()=>new Promise(resolve=>{finish=resolve;}));
    const a=host();const old=a.open(scope,digest,'token-a');await a.open(scope,digest,'token-b');
    finish({...result(scope),snapshot:draft('A旧内容')});expect(await old).toBeNull();
    a.update(draft('B新内容'));await a.flush();expect(saved['student-b'].snapshot?.responses.bridge.answer).toBe('B新内容');
  });
  it('keeps different tab outboxes separate for the same account and scope',async()=>{
    sessionStorage.setItem('os-agent:school-final-writer','tab-a');
    const a=host();await a.open(scope,digest,'token-a');a.update(draft('页A'));
    sessionStorage.setItem('os-agent:school-final-writer','tab-b');
    const b=host();expect((await b.open(scope,digest,'token-a'))?.snapshot).toBeNull();b.update(draft('页B'));
    sessionStorage.setItem('os-agent:school-final-writer','tab-a');
    const reloaded=host();expect((await reloaded.open(scope,digest,'token-a'))?.snapshot?.responses.bridge.answer).toBe('页A');
    expect(Object.keys(localStorage).filter(k=>k.startsWith('os-agent:school-final-pending:'))).toHaveLength(2);
  });
  it('warns instead of promising refresh recovery if browser storage and saving both fail',async()=>{
    vi.spyOn(Storage.prototype,'setItem').mockImplementation(()=>{throw new Error('unavailable');});
    vi.mocked(saveSchoolProgress).mockRejectedValueOnce(new ApiError(0,'network',{}));
    const a=host();await a.open(scope,digest,'token-a');a.update(draft('暂不可丢失'));
    expect(await a.flush()).toBe(false);expect(a.message.value).toContain('保持页面打开');
    expect(a.message.value).not.toContain('已保留在本机');
  });
});
