import { inject, onBeforeUnmount, ref } from 'vue';
import { matchedRouteKey, onBeforeRouteLeave, onBeforeRouteUpdate } from 'vue-router';
import { registerAppLeaveGuard } from './appLeaveGuard';
import { ApiError, loadSchoolProgress, saveSchoolProgress, type SchoolPracticeProgress,
  type SchoolPracticeScope, type SchoolPracticeSnapshot } from './api';

type Pending = { revision: number; snapshot: SchoolPracticeSnapshot;
  inflight?: { revision: number; snapshot: SchoolPracticeSnapshot } };
function ordered(value:unknown):unknown {
  return Array.isArray(value) ? value.map(ordered) : value && typeof value==='object'
    ? Object.fromEntries(Object.entries(value).sort(([a],[b])=>a.localeCompare(b)).map(([k,v])=>[k,ordered(v)])) : value;
}
const same = (a: unknown, b: unknown) => JSON.stringify(ordered(a)) === JSON.stringify(ordered(b));
const copy = <T>(value:T):T => JSON.parse(JSON.stringify(value)) as T;
function writerIdentity(){
  try{
    const existing=sessionStorage.getItem('os-agent:school-final-writer');
    if(existing)return existing;
    const id=crypto.randomUUID();sessionStorage.setItem('os-agent:school-final-writer',id);return id;
  }catch{return crypto.randomUUID();}
}
function normalized(snapshot:SchoolPracticeSnapshot):SchoolPracticeSnapshot {
  return copy({...snapshot,selection:snapshot.selection ? {
    chapter_order:null,topic_ids:[],exclude_ids:[],...snapshot.selection,
  }:null});
}

/** Server owns account identity; the local outbox is read only after that identity is verified. */
export function useSchoolFinalProgress() {
  const writer=writerIdentity();
  const status = ref<'loading'|'saved'|'saving'|'pending'|'error'|'conflict'>('loading');
  const message = ref('');
  let epoch = 0, timer: ReturnType<typeof setTimeout> | undefined;
  let context: SchoolPracticeScope, token = '', bank = '', key = '', owner = '';
  let pending: Pending | null = null, revision = 0;
  let cacheAvailable=true;
  let running: Promise<boolean> | null = null;
  function readCache(cacheKey:string):Pending|null {
    try {
      const value = JSON.parse(localStorage.getItem(cacheKey) ?? 'null') as Pending | null;
      return value && Number.isInteger(value.revision) && value.revision >= 0 &&
        Array.isArray(value.snapshot?.question_ids) && value.snapshot.responses ? value : null;
    } catch { return null; }
  }
  function cache() { try { if (key && pending) localStorage.setItem(key, JSON.stringify(pending));cacheAvailable=true; }
    catch {cacheAvailable=false;} }
  function removeAcknowledged(cacheKey:string, sent:Pending) {
    try { const stored=readCache(cacheKey); if(stored && same(stored,sent)) localStorage.removeItem(cacheKey); } catch { /* No credentials or unrelated drafts are touched. */ }
  }
  function verify(result:SchoolPracticeProgress, scope:SchoolPracticeScope, digest:string) {
    if(result.formal_grading !== false || result.bank_sha256 !== digest || !result.user_id ||
       result.course_id !== scope.course_id || result.topic_id !== scope.topic_id || result.practice_mode !== scope.practice_mode)
      throw new Error('保存记录与当前账号或题库范围不一致，请重新打开本课。');
  }
  async function open(scope:SchoolPracticeScope, digest:string|undefined, accessToken:string) {
    const current=++epoch;
    clearTimeout(timer); running=null; pending=null; status.value='loading'; message.value='';
    const result=await loadSchoolProgress(scope,accessToken);
    if(current!==epoch)return null;
    verify(result,scope,digest??result.bank_sha256);
    context={...scope};token=accessToken;bank=result.bank_sha256;owner=result.user_id;revision=result.revision;
    key='os-agent:school-final-pending:'+JSON.stringify([owner,scope.course_id,scope.topic_id,scope.practice_mode,bank,writer]);
    const stored=readCache(key);
    let snapshot=result.snapshot;
    if(stored) {
      if(stored.revision===revision) {pending=stored;snapshot=stored.snapshot;}
      else if(stored.inflight && stored.inflight.revision+1===revision && same(stored.inflight.snapshot,result.snapshot)) {
        pending={revision,snapshot:stored.snapshot};snapshot=stored.snapshot;cache();
      } else if(stored.revision+1===revision && same(stored.snapshot,result.snapshot)) removeAcknowledged(key,stored);
      else {pending=stored;snapshot=stored.snapshot;status.value='conflict';message.value='另一页已保存新内容，本页未自动覆盖。可将此页作答保存为最新版本，旧版本仍保留。';}
    }
    if(status.value!=='conflict')status.value=pending?'pending':'saved';
    return {snapshot:copy(snapshot),revision:result.revision,restored:!!snapshot};
  }
  function update(snapshot:SchoolPracticeSnapshot) {
    if(!token || status.value==='loading')return;
    pending={revision,snapshot:normalized(snapshot),...(pending?.inflight?{inflight:pending.inflight}:{})};
    cache();
    if(status.value==='conflict')return;
    status.value='pending';message.value=cacheAvailable?'':'当前浏览器无法保留未同步作答，请先保存，暂勿刷新。';clearTimeout(timer);timer=setTimeout(()=>{void flush();},350);
  }
  async function flush():Promise<boolean> {
    clearTimeout(timer);
    if(running)return running;
    if(status.value==='conflict')return false;
    if(!pending)return true;
    const current=epoch, scope={...context}, accessToken=token, digest=bank, cacheKey=key, user=owner;
    const work=async()=>{
      while(pending && current===epoch) {
        const next=pending.inflight ?? {revision,snapshot:copy(pending.snapshot)};
        pending.inflight=next;cache();const sent=copy(pending);
        status.value='saving';
        try {
          const result=await saveSchoolProgress({...scope,bank_sha256:digest,expected_revision:next.revision,snapshot:next.snapshot},accessToken);
          verify(result,scope,digest);
          if(result.user_id!==user || result.revision!==next.revision+1 || !same(result.snapshot,next.snapshot))throw new Error('保存结果不一致，请重新读取。');
          if(current!==epoch){
            if(same(sent.snapshot,next.snapshot))removeAcknowledged(cacheKey,sent);
            return false;
          }
          revision=result.revision;
          if(same(pending.snapshot,next.snapshot)){pending=null;removeAcknowledged(cacheKey,sent);}
          else {pending={revision,snapshot:pending.snapshot};cache();}
        } catch(error) {
          if(current!==epoch)return false;
          status.value=error instanceof ApiError && error.code==='school_final_progress_conflict'?'conflict':'error';
          message.value=status.value==='conflict'?'另一页已保存新内容，本页未自动覆盖。可将此页作答保存为最新版本，旧版本仍保留。'
            : !cacheAvailable?'暂未保存到账号，请保持页面打开并重试，避免刷新丢失。'
            : error instanceof ApiError && error.status===401?'登录已过期，未同步作答已保留；重新登录后继续保存。':'暂未保存到账号，作答已保留在本机，请重试。';
          return false;
        }
      }
      if(current===epoch){status.value='saved';message.value='';}
      return true;
    };
    running=work();
    try{return await running;}finally{if(current===epoch)running=null;}
  }
  async function saveCurrentVersion(){
    if(!pending || status.value!=='conflict')return flush();
    const current=epoch;
    try{
      const result=await loadSchoolProgress(context,token);
      if(current!==epoch)return false;
      verify(result,context,bank);
      if(result.user_id!==owner)throw new Error('账号发生变化');
      revision=result.revision;pending={revision,snapshot:pending.snapshot};cache();status.value='pending';
      return flush();
    }catch{if(current===epoch){status.value='conflict';message.value='暂时无法核对最新版本，未覆盖任何作答，请稍后重试。';}return false;}
  }
  // An empty generated set is not student work. A tab-local recovery key does not
  // guarantee recovery after closing the tab, even when localStorage is available.
  const hasEdits = () => !!pending && Object.keys(pending.snapshot.responses).length > 0;
  function confirmExit() {
    return !hasEdits() || window.confirm('本页作答尚未同步到账号。离开可能丢失作答，确定离开吗？');
  }
  async function saveBeforeLeaving() {
    if (!hasEdits()) return true;
    if (status.value === 'error' || status.value === 'conflict') return confirmExit();
    // Do not block navigation indefinitely if a mobile connection stalls.
    let timeout: ReturnType<typeof setTimeout> | undefined;
    try {
      await Promise.race([flush(), new Promise<void>(resolve => { timeout=setTimeout(resolve, 1800); })]);
      return confirmExit();
    } finally { clearTimeout(timeout); }
  }
  function warnBeforeUnload(event: BeforeUnloadEvent) {
    if (!hasEdits()) return;
    event.preventDefault();
    event.returnValue = '';
  }
  registerAppLeaveGuard(confirmExit);
  if (inject(matchedRouteKey, null)?.value) {
    onBeforeRouteLeave(saveBeforeLeaving);
    onBeforeRouteUpdate((to, from) => {
      if (to.path !== from.path || ['courseId','topic','mode'].some(k=>to.query[k] !== from.query[k])) {
        return saveBeforeLeaving();
      }
    });
  }
  window.addEventListener('beforeunload',warnBeforeUnload);
  onBeforeUnmount(()=>{
    window.removeEventListener('beforeunload',warnBeforeUnload);
    clearTimeout(timer);
    if (status.value === 'pending') void flush();
  });
  return {status,message,open,update,flush,saveCurrentVersion};
}
