<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from "vue";
import { ApiError, coachResponse } from "../api";
import { isProblem, readCoach, readRefs, type Problem, type Decision, type Trace, type Compare, type Challenge } from "../coach";
import type { AgentPage } from "../courseAgentContext";
import { useMotionMode } from "../motionStudio";
import { readUiPreference,writeUiPreference } from "../uiPreferences";
import SequenceScan from "./SequenceScan.vue";
import CoachFault from "./CoachFault.vue";

const props=defineProps<{token:string;page:AgentPage;owner:string;askEnabled:boolean;seed?:Problem}>();
const emit=defineEmits<{ask:[problem:Problem, question:string];navigate:[]}>();
const mode=useMotionMode();
const sequence=ref(props.seed?.references.join(" ")??"1 2 3 1 4");
const frames=ref(props.seed?.frame_count??3),algorithm=ref<Problem["algorithm"]>(props.seed?.algorithm??"FIFO");
const task=computed<Problem>(()=>({kind:"replacement",frame_count:frames.value,algorithm:algorithm.value,references:readRefs(sequence.value)}));
const refs=computed(()=>task.value.references);
const options=computed(()=>[...new Set(refs.value.slice(0,-1))]);
const guess=ref<Challenge["prediction"]>(), transfer=ref(false), busy=ref(false), error=ref("");
const trace=ref<Trace>(),compare=ref<Compare>(),decision=ref<Decision>(),index=ref(0);
const panel=ref<HTMLElement>(), report=ref<HTMLElement>();
const current=computed(()=>trace.value?.rows[index.value]);
const alternate=computed(()=>compare.value?.rows[index.value]);
const note=ref("");
const reminder=ref("");
function remind(){
  const key="coach-retest:"+props.page.course_id+":"+props.page.content_version_id;
  const at=Date.now()+86400000;
  writeUiPreference(props.owner,key+":rule",["FIFO","LRU","OPT"].indexOf(algorithm.value));
  writeUiPreference(props.owner,key,at);
  reminder.value=readUiPreference(props.owner,key)===at?"已安排。24 小时后在本机学习首页提醒一次。":"未能保存，请检查本机存储。";
  window.dispatchEvent(new Event("os-coach-change"));
}
let controller:AbortController|undefined;
function reset(){
  controller?.abort();controller=undefined;busy.value=false;
  trace.value=compare.value=decision.value=undefined;guess.value=undefined;error.value="";
  index.value=0;transfer.value=false;reminder.value="";
}
watch([sequence,frames,algorithm],reset,{flush:"sync"});
onBeforeUnmount(reset);
function cancel(){
  controller?.abort();controller=undefined;busy.value=false;
  trace.value=compare.value=decision.value=undefined;error.value="已停止，条件和预测已保留。";
}
function name(n:Challenge["prediction"]){
  return n==="hit"?"命中":n==="empty"?"装入空框":n==="unsure"?"还不确定":"换出 "+n;
}
function step(row:Trace["rows"][number]){
  return name(row.hit?"hit":row.evicted??"empty");
}
async function run(){
  if(!isProblem(task.value)||guess.value===undefined||busy.value||props.page.formal_assessment)return;
  const input=task.value;
  const active=new AbortController();
  controller=active;busy.value=true;error.value="";
  trace.value=compare.value=decision.value=undefined;
  const timeout=window.setTimeout(()=>active.abort(),15000);
  try{
    const stream=await coachResponse(props.token,props.page,{problem:input,prediction:guess.value,transfer:transfer.value},active.signal);
    let final:Decision|undefined;
    await readCoach(stream,input,event=>{
      if(controller!==active)return;
      if(event.event==="trace"){trace.value=event;index.value=input.references.length-1}
      if(event.event==="compare"){compare.value=event;index.value=event.split??input.references.length-1}
      if(event.event==="decision")final=event;
    });
    if(active.signal.aborted||controller!==active||!final)throw Error();
    decision.value=final;
    await nextTick();
    report.value?.focus({preventScroll:true});
    report.value?.scrollIntoView?.({block:"nearest",behavior:mode.value==="immersive"?"smooth":"auto"});
  }catch(e){
    if(controller!==active)return;
    trace.value=compare.value=decision.value=undefined;
    error.value=e instanceof ApiError&&[401,403].includes(e.status)?"当前课程或测评状态不允许推演，请返回课程。":"没有收到完整结果。条件与预测还在，可重新核对。";
  }finally{
    window.clearTimeout(timeout);
    if(controller===active){controller=undefined;busy.value=false}
  }
}
function next(){
  const p=decision.value?.next;if(!p)return;
  reset();sequence.value=p.references.join(" ");frames.value=p.frame_count;algorithm.value=p.algorithm;
  transfer.value=true;note.value="";
  if(panel.value)panel.value.scrollTop=0;
}
function ask(){
  const d=decision.value;
  if(!d||!props.askEnabled||guess.value===undefined)return;
  emit("ask",task.value,`我预测最后一步${name(guess.value)}。请结合“${d.rule}”核对我的依据，${note.value.trim()||"先问我一个能区分两条规则的问题"}。`);
}
const lesson=computed(()=>{const id=decision.value?.concept;return {path:"/learn/points/"+id,query:{courseId:props.page.course_id,stageId:id==="KP-05-024"?"STG-05-1":"STG-05-2"}}});
</script>

<template>
  <section ref="panel" class="coach" aria-label="页面置换陪练" :class="{vivid:mode==='immersive'}">
    <header>
      <div><small>{{transfer?'独立复核':'页面置换 · 预测实验'}}</small>
        <h3>{{transfer?'换一串，自己判断':'这次，该换出谁？'}}</h3></div>
      <svg viewBox="0 0 82 76" width="76" aria-hidden="true" fill="#c5b4ff" stroke="#202332" stroke-width="2" stroke-linejoin="round">
        <g transform="rotate(-11 41 38)"><rect x="10" y="16" width="52" height="48" rx="9"/><rect x="19" y="9" width="52" height="48" rx="9" fill="#e3fa72"/>
        <path d="M29 22h32m-32 8h19M34 40v3m20-3v3m-15 2q5 6 10 0" fill="none" stroke-linecap="round" stroke-width="3"/></g>
      </svg>
    </header>
    <details v-if="!transfer" class="edit" data-ui-transient>
      <summary>改条件或从图片读题</summary>
      <div class="pair"><label>算法<select v-model="algorithm"><option>FIFO</option><option>LRU</option><option>OPT</option></select></label>
      <label>页框数<select v-model="frames"><option v-for="n in 8" :key="n" :value="n">{{n}}</option></select></label></div>
      <label>访问序列<input v-model="sequence" maxlength="530" autocomplete="off" /></label>
      <SequenceScan @use="sequence=$event"/>
      <label v-if="askEnabled">想追问的地方（可选）<input v-model="note" maxlength="260" placeholder="例如，命中会让队伍重排吗？" /></label>
      <small>只用你确认的数值推演。{{askEnabled?'追问需另行发送。':'当前为程序陪练。'}}</small>
    </details>
    <template v-if="isProblem(task)">
      <small v-if="seed && !transfer">请先核对算法、页框数和访问序列。条件有误可在上方修改。</small>
      <p class="stem"><b>{{algorithm}}</b> · {{frames}} 个空页框，依次访问</p>
      <div class="digits" aria-label="页面访问顺序"><span v-for="(n,i) in refs" :key="i" :class="{last:i===refs.length-1}">{{n}}</span></div>
      <template v-if="!decision">
        <h4>最后访问页 {{refs.at(-1)}} 时会怎样？</h4>
        <div class="picks" role="group" aria-label="预测最后一步">
          <button v-for="n in [...options,'hit' as const,'empty' as const,'unsure' as const]" type="button" :key="n"
            :aria-pressed="guess===n" :disabled="busy" @click="guess=n">{{name(n)}}</button>
        </div>
        <button v-if="!busy" type="button" class="go" :disabled="guess===undefined" @click="run">{{error?'重新核对':'核对我的预测'}} →</button>
        <div v-else role="status">
          <p v-if="trace">{{trace.algorithm}} 已计算 {{trace.rows.length}} 步 · 缺页 {{trace.rows.at(-1)?.faults}} 次</p>
          <p v-if="compare">{{compare.algorithm}} 对照完成 · 缺页 {{compare.rows.at(-1)?.faults}} 次</p>
          {{compare?'核对预测…':trace?'对照另一种算法…':'逐步计算页框…'}} <button type="button" @click="cancel">停止</button>
        </div>
        <p v-if="error" role="alert">{{error}}</p>
        <small>不计分。预测只用于这次推演，不改变学习记录。</small>
      </template>
      <article ref="report" v-if="decision&&trace&&compare&&current&&alternate" tabindex="-1" class="report">
        <h4>{{decision.correct?'预测成立':guess==='unsure'?'一起看最后一步':'最后一步需要再看一下'}}</h4>
        <p v-if="guess!==undefined">你的预测　{{name(guess)}}<br/>{{algorithm==='OPT'?'程序示例':'程序结果'}}　{{name(decision.expected)}}</p>
        <p>{{decision.observation}}</p>
        <div class="frames">
          <p>第 {{index+1}} 次访问 · 页 {{current.reference}}</p>
          <small>访问前　{{index?trace.rows[index-1].frames.map(v=>v??'–').join(' · '):'全部为空'}}（{{algorithm}}）</small>
          <div v-for="(row,i) in [current,alternate]" :key="i" class="row">
            <b>{{i===0?algorithm:compare.algorithm}}</b>
            <div class="cells"><span v-for="(value,j) in row.frames" :key="j" :class="{active:value===row.reference}">{{value??'–'}}</span></div>
            <small>{{step(row)}} · 累计缺页 {{row.faults}} 次</small>
          </div>
          <input v-if="refs.length>1" v-model.number="index" type="range" min="0" :max="refs.length-1" aria-label="查看第几次访问" :aria-valuetext="'第'+(index+1)+'次访问'"/>
          <button v-if="compare.split!==null" @click="index=compare.split">首次分歧 · 第 {{compare.split+1}} 步</button>
          <span v-else>两条轨迹在这组输入下相同。</span>
          <button v-if="index!==refs.length-1" @click="index=refs.length-1">看最后一步</button>
        </div>
        <p><b>{{decision.rule}}</b>　{{decision.hint}}</p>
        <CoachFault v-if="decision.action==='rebuild'"/>
        <RouterLink v-if="decision.action!=='stop'" :to="lesson" @click="emit('navigate')">{{decision.concept==='KP-05-024'?'补一步 · 请求分页与缺页中断':'回课文 · 页面置换手算'}} →</RouterLink>
        <div v-else class="finish">这道新题预测正确。今天先到这里。
          <p v-if="reminder" role="status">{{reminder}}</p>
          <button v-else @click="remind">明天回到学习台时提醒我</button>
        </div>
        <button v-if="decision.next" type="button" class="go" @click="next">换题独立复核 →</button>
        <button v-if="askEnabled" type="button" @click="ask">把条件带到答疑，发送前确认</button>
        <button type="button" @click="reset">重设实验</button>
      </article>
    </template>
    <p v-else role="alert">请填入 1 至 64 个非负整数，用空格分开，每个数不超过 1000000。</p>
  </section>
</template>

<style scoped>
.coach{flex:1;min-height:0;overflow:auto;padding:14px 18px max(22px,env(safe-area-inset-bottom));line-height:1.6;color:#252638;font-size:15px;overscroll-behavior:contain}
.coach header,.pair{display:flex;align-items:center;justify-content:space-between;gap:10px}
.coach header{background:#f1edff;padding:10px 15px;border-radius:18px}
.coach h3,.coach h4,.coach p{margin:0}
.coach h3{font-size:21px;letter-spacing:-.5px}
.coach h4{font-size:17px;margin:16px 0 8px}
.coach small{color:#575e73;font-size:13px}
.coach header small{color:#6145bc;font-weight:650}
.coach p{margin-block:10px;text-wrap:pretty}
.coach a{display:inline-flex;color:#2c47bd;align-items:center;min-height:44px}
.coach summary{cursor:pointer;color:#304abc;min-height:44px;line-height:44px}
.pair label{flex:1}
.edit{padding:4px 0;border-bottom:1px solid #e7e5de}
.edit input,.edit select{display:block;width:100%;margin:4px 0 10px;min-height:44px;border-radius:11px;background:white;border:1px solid #cbced9;padding:8px 10px;font:inherit;font-size:16px;box-sizing:border-box}
.digits,.picks,.cells{display:flex;gap:7px;flex-wrap:wrap}
.digits span,.cells span{display:grid;place-items:center;min-width:36px;min-height:40px;padding:0 4px;border-radius:10px;background:#eeeef6;font:700 17px/1.4 var(--ui-font)}
.digits .last{background:#dffa70;box-shadow:0 2px #313335}
.coach button{min-height:44px;box-shadow:none;padding:8px 12px;border-radius:12px;border:1px solid #dadce6;background:white;color:#292f45;font:600 14px/1.4 var(--ui-font);cursor:pointer;margin:0}
.coach button[aria-pressed=true]{background:#e5eaff;border-color:#395bea;color:#2744bf}
.coach button.go{width:100%;background:#3350db;color:white;margin:16px 0 10px;border:none;min-height:48px;font-size:16px}
.coach button:disabled{opacity:.46;cursor:default}
.frames{padding:12px 14px;background:#f6f6f0;border-radius:16px}
.frames p{margin:0 0 10px;font-weight:650}
.row{display:grid;grid-template-columns:52px 1fr;align-items:center;gap:4px;margin-top:8px}
.cells span{background:#fff;border:1px solid #dbdce3;min-width:29px;min-height:34px;font-size:15px}
.cells .active{background:#b2f2d7}
.row+.row .active{background:#ffcbaf}
.row small{grid-column:2;margin-bottom:10px}
.frames input{display:block;width:100%;min-height:34px;accent-color:#3d53d7}
.finish{background:#dcf8e7;padding:12px;border-radius:12px}
.report:focus{outline:none}
@media(prefers-reduced-motion:no-preference){.vivid .report{animation:coach-show .24s ease-out}@keyframes coach-show{from{transform:translateY(6px)}}}
</style>
