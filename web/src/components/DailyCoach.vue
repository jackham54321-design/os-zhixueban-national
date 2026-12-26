<script setup lang="ts">
import {computed,inject,onBeforeUnmount,ref,watch} from "vue";
import {loadLearningRecord,type LearningRecord,type LearningNextAction} from "../api";
import {useUiOwner,readUiPreference,writeUiPreference} from "../uiPreferences";
import {buildPlan,goals} from "../studyPlan";
import {lessonAgenda} from "../courseAgentContext";
const agenda=inject(lessonAgenda,null);
import {launchCoach,type Problem} from "../coach";

const props=defineProps<{token:string;course:string;version:string;first:LearningNextAction;due:boolean}>();
const owner=useUiOwner(), launch=inject(launchCoach,null);
const minutes=ref(10),record=ref<LearningRecord>(),expanded=ref(false),working=ref(false),message=ref("");
const key="coach-dismiss:"+props.course;
const prefKey="coach-pace:"+props.course;
const goal=ref(1),remember=ref(false);
const retestKey="coach-retest:"+props.course+":"+props.version;
const retest=ref(0),dueNow=ref(false);
const muted=ref(false);
function sync(){
  const at=readUiPreference(owner.value,retestKey);
  retest.value=typeof at==="number"&&at>Date.now()-7*86400000 ? at : 0;
  dueNow.value=retest.value>0&&Date.now()>=retest.value;
  muted.value=[key,"tutor-pause:"+props.course].some(k=>{const until=readUiPreference(owner.value,k);return typeof until==="number" && until>Date.now()});
}
sync();
function stopRetest(){writeUiPreference(owner.value,retestKey,0);sync()}
const tick=window.setInterval(sync,60000);
window.addEventListener("os-coach-change",sync);
window.addEventListener("storage",sync);
window.addEventListener("focus",sync);
let seq=0;
function setPreference(enabled:boolean){
  const value=enabled?minutes.value*10+goal.value:0;
  writeUiPreference(owner.value,prefKey,value);
  remember.value=readUiPreference(owner.value,prefKey)===value && enabled;
  if(readUiPreference(owner.value,prefKey)!==value)message.value="偏好未保存，浏览器存储不可用。";
}
watch([minutes,goal],()=>{if(remember.value)setPreference(true)});
function resumePlan(){
  const value=readUiPreference(owner.value,prefKey);
  if(typeof value!=="number" || !Number.isInteger(value)||![5,10,20].includes(Math.floor(value/10))||value%10>=goals.length)return;
  goal.value=value%10;minutes.value=Math.floor(value/10);remember.value=true;
  if(!muted.value)void plan(minutes.value);
}
resumePlan();
onBeforeUnmount(()=>{
  window.clearInterval(tick);
  seq++;window.removeEventListener("os-coach-change",sync);
  window.removeEventListener("storage",sync);window.removeEventListener("focus",sync);
});
watch(()=>props.token,()=>{seq++;record.value=undefined;expanded.value=working.value=false;message.value="";sync()});
function mute(hours:number){
  if(hours===-1){setPreference(false);stopRetest()}
  writeUiPreference(owner.value,key,hours===-1?Number.MAX_SAFE_INTEGER:hours?Date.now()+hours*3600000:0);
  if(!hours)writeUiPreference(owner.value,"tutor-pause:"+props.course,0);
  sync();expanded.value=false;
  window.dispatchEvent(new Event("os-coach-change"));
  if(muted.value!==!!hours)message.value="无法保存偏好，请检查浏览器存储。";
}
async function plan(t:number){
  minutes.value=t;expanded.value=true;message.value="";
  if(record.value||working.value)return;
  const current=++seq;
  working.value=true;
  try{
    const r=await loadLearningRecord(props.token,props.course);
    if(seq!==current)return;
    if(r.course_id!==props.course||r.content_version_id!==props.version)throw Error();
    record.value=r;
  }catch{if(current===seq)message.value="暂时无法匹配本课档案，请刷新路线或重试。"}
  finally{if(current===seq)working.value=false}
}
async function startLab(){
  if(!dueNow.value || props.first.kind==="resume")return;
  message.value="";
  const rule=readUiPreference(owner.value,retestKey+":rule");
  const seed:Problem={
    kind:"replacement",algorithm:rule===1?"LRU":rule===2?"OPT":"FIFO",
    frame_count:3,references:[7,2,5,7,4,2,9]
  };
  if(!await launch?.(props.course,seed))message.value="陪练暂不可用，请确认课程、登录或测评状态。";
  else if(dueNow.value)stopRetest();
}
const schedule=computed(()=>props.first.kind==="resume"?null:agenda?.(props.course,props.version));
const blocks=computed(()=>{
  if(!record.value)return [];
  const original=buildPlan(record.value,props.first,minutes.value,props.due,goal.value);
  const list=schedule.value?.tasks??[];
  if(!list.length || goal.value===0)return original;
  const first=props.due||props.first.kind==="review"?original.slice(0,1):[];
  const selected=[...first,...list].filter((a,i,arr)=>arr.findIndex(b=>b.url===a.url)===i).slice(0,minutes.value===5?1:minutes.value===10?2:3);
  return selected.map((t,i)=>({...t,minutes:Math.floor(minutes.value/selected.length)+(i<minutes.value%selected.length?1:0)}));
});
</script>
<template>
  <section class="today" :class="{quiet: !muted && !expanded && !dueNow && !schedule?.tasks[0]?.due}" aria-label="私人助教">
    <template v-if="!muted">
      <div class="today-bar"><strong><i aria-hidden="true">✦</i> 今天能学多久？</strong>
        <div class="times"><button v-for="t in [5,10,20]" :key="t" :aria-pressed="expanded&&minutes===t" @click="plan(t)">{{t}} 分钟</button></div>
      </div>
      <div v-if="!expanded && schedule?.tasks[0]?.due && !due" class="itinerary">
        <RouterLink :to="schedule.tasks[0].url"><b>到期</b><span><strong>{{schedule.tasks[0].title}}</strong><small>合上讲义，独立回想一次</small></span><b aria-hidden="true">→</b></RouterLink>
      </div>
      <div v-if="expanded" class="itinerary" aria-live="polite">
        <p v-if="working">正在核对本课的作答和复习记录…</p>
        <template v-else-if="record">
          <div class="plan-goal">
            <label>这次想怎么学
              <select v-model="goal"><option v-for="(label,i) in goals" :key="i" :value="i">{{label}}</option></select>
            </label>
            <label><input type="checkbox" :checked="remember" @change="setPreference(($event.target as HTMLInputElement).checked)"/> 在本机记住，下次自动安排</label>
          </div>
          <RouterLink v-for="b in blocks" :key="b.url" :to="b.url">
            <b>{{b.minutes}} 分</b><span><strong>{{b.title}}</strong><small>{{b.reason}}</small></span><b aria-hidden="true">→</b>
          </RouterLink>
          <p v-if="!blocks.length">还没有足够的记录，请先选一节课。</p>
          <p v-else-if="first.kind==='resume'">有未完成的练习，先接着上次做。</p>
          <p v-else-if="due || first.kind==='review'">到期任务优先，余下时间按你的目标安排。</p>
          <p v-else>只读取本课记录，不会替你提交作答。</p>
        </template>
      </div>
      <div class="foot">
        <button v-if="launch && first.kind !== 'resume' && dueNow" class="lab-link" @click="startLab">到复测时间了 · 独立再试一次 →</button>
        <button v-if="retest" @click="stopRetest">取消复测提醒</button>
        <button v-if="expanded" @click="expanded=false">收起</button>
        <button @click="mute(24)">明天再说</button>
        <button @click="mute(-1)">关闭建议</button>
      </div>
    </template>
    <button v-else @click="mute(0)">恢复学习建议</button>
    <p v-if="message" role="status">{{message}}</p>
  </section>
</template>
<style scoped>
.today{margin:-6px 0 25px;padding:14px 21px 4px;border:1px solid #dfdced;border-radius:17px;background:linear-gradient(112deg,#f0efff,#fff 78%);color:#252638}
.today:has(>button:only-child){background:none;border:0;padding:0}
.today-bar,.times,.foot{display:flex;flex-wrap:wrap;align-items:center;gap:10px}
.today-bar{justify-content:space-between}.today-bar strong{font-size:18px}.today i{display:inline-block;font-style:normal;color:#694dda}
.plan-goal{display:flex;flex-wrap:wrap;gap:0 20px;align-items:center;margin:10px 0 0}
.plan-goal label{display:flex;align-items:center;min-height:44px;font-size:14px;gap:8px;color:#484866}
.plan-goal select{font:inherit;font-size:16px;min-height:44px;border-radius:10px;border:1px solid #dad9e5;background:white;color:inherit;padding:6px}
.plan-goal input{accent-color:#344cca;width:18px;height:18px}
.system-fusion .today button{font:600 14px/1.45 var(--ui-font);box-shadow:none;background:none;color:#51536d;border:0;min-height:44px;padding:6px 3px;margin:0;cursor:pointer}
.system-fusion .times button{background:white;border:1px solid #dcdce9;border-radius:12px;padding:8px 16px}
.system-fusion .times button[aria-pressed=true]{background:#e0f876;border-color:#939f56;color:#232637}
.system-fusion .today .lab-link{margin-right:auto;color:#3049bd}
.foot{gap:4px 12px}.foot button{font-size:13px}
.itinerary a{display:grid;grid-template-columns:auto 1fr auto;gap:14px;padding:14px 0;align-items:baseline;text-decoration:none;color:inherit;border-bottom:1px solid #e2e1ee}
.itinerary b{font-size:14px;color:#364cca}.itinerary small,.today p{display:block;margin:5px 0;font-size:14px;line-height:1.65;color:#5a5d70}
@media(max-width:620px){.today{padding:14px 14px 4px}.times{width:100%;gap:6px}.system-fusion .times button{flex:1;padding-inline:2px}.system-fusion .today .lab-link{width:100%;text-align:left}.foot{row-gap:0}.itinerary a{gap:9px}}
.today.quiet{display:flex;align-items:center;flex-wrap:wrap;gap:2px 14px;margin:0 0 18px;padding:4px 10px;background:transparent;border:0;color:#565870}
.quiet .today-bar{flex:1;justify-content:flex-start;gap:4px 12px}
.quiet .today-bar strong{font-size:14px}.quiet i{display:none}
.system-fusion .quiet button{font-size:13px;min-height:36px;padding:4px 7px}
.quiet .times{width:auto;gap:4px}.quiet .times button{white-space:nowrap}
@media(max-width:620px){.quiet .today-bar{display:contents}.quiet .times{order:1;width:100%}.quiet .foot{margin-left:auto;gap:2px}.today.quiet{padding:0;gap:4px}}
</style>
