<script setup lang="ts">
import WorkPath from "./WorkPath.vue";
import { computed,defineAsyncComponent,nextTick,ref } from "vue";
import { challenge,compare,fields,parseWork,rules,simulate,traceTitles, type Run,type TraceSheet,type TraceSkill } from "../workTraces";
import {practiceSeed,reviews,saveReview,scopeFor,type Review} from "../workLesson";
import { useMotionMode } from "../motionStudio";
import type { AgentPage } from "../courseAgentContext";
import {boundaryDraft,type BoundaryResult} from "../scheduleBoundary";
import CpuRace from "./CpuRace.vue";
import {adaptation,evidenceLine,focusFor,nextMove,traceFeedback,transfer,verifyTransfer} from "../traceCoach";
import ReviewChoice from "./ReviewChoice.vue";

const props=defineProps<{sheet?:TraceSheet;review?:Review;page:AgentPage;owner:string;preview?:string;selfEntry?:boolean;canAsk?:boolean}>();
const emit=defineEmits<{back:[];ask:[text:string]}>();
const scope=scopeFor(props.owner,props.page);
const seed=practiceSeed(props.review);
const original=props.sheet;
let saved:TraceSheet|undefined;
const sheet=ref<TraceSheet>(original?{kind:original.kind,fields:{...original.fields}}:challenge(props.review!.skill as TraceSkill,seed,true));
const fresh=ref(!original),retried=ref(false),error=ref(""),board=ref<HTMLElement>();
const checked=ref<{run:Run;work:string[];mismatch:number;compatible:string|null}>();
const pos=ref(0),revealed=ref(false),guess=ref(""),retry=ref(""),show3D=ref(false),failed=ref(false);
const model=defineAsyncComponent(()=>import("./DiskScene3D.vue"));
const motion=useMotionMode();
const step=computed(()=>checked.value?.run.steps[pos.value]);
const at=computed(()=>checked.value?.mismatch??-1);
const example=ref<BoundaryResult>();
const earlier=ref("");
const prediction=ref<boolean>();
const checkAnswer=ref<string>();
const probe=computed(()=>fresh.value&&checked.value&&at.value<0?verifyTransfer(checked.value.run):undefined);
const needsHelp=computed(()=>!!probe.value&&checkAnswer.value!==probe.value.expected);
const branch=computed(()=>needsHelp.value?"rebuild":focusFor(at.value,checked.value?.compatible??null,prediction.value));
const timing=computed(()=>checked.value&&traceFeedback(checked.value.run,at.value,checked.value.compatible,checked.value.work[at.value]));
const prompt=computed(()=>sheet.value.kind==="sync"?"这一步后 S 是多少？":sheet.value.kind==="cpu"?"这一段由谁运行？":"下一站是哪条磁道？");
const labels=computed(()=>fields[sheet.value.kind]);
const missing=(v?:string)=>!v?.trim()||/[?？]/.test(v);
const gaps=computed(()=>Object.entries(labels.value).filter(([k])=>missing(sheet.value.fields[k])).map(([,label])=>label.split(/[（·]/)[0]));
function focus(){
  void nextTick(()=>{board.value?.focus({preventScroll:true});board.value?.scrollIntoView({block:"start"})});
}
function check(){
  if(checked.value||(props.preview&&!fresh.value&&gaps.value.length))return;
  try{
    const f=sheet.value.fields;
    const run=simulate(sheet.value.kind,f);
    const work=parseWork(sheet.value.kind,f.work);
    const diff=compare(run,work);
    checked.value={run,work,...diff};
    pos.value=diff.mismatch<0?0:Math.min(diff.mismatch,run.steps.length-1);
    revealed.value=diff.mismatch===-1||diff.mismatch>=run.steps.length||fresh.value;
    error.value="";
    if(!probe.value)completeLocalReview();
    focus();
  }catch(e){error.value=e instanceof Error?e.message:"请核对输入。"}
}
function completeLocalReview(){
    if(props.review&&!props.review.key&&reviews(scope,Date.now()).some(t=>t.skill===props.review!.skill&&t.due===props.review!.due)){
      if(!saveReview(scope,props.review.skill,0))error.value="请稍后取消本机提醒。";
    }
}
function answerProbe(item:string){
  if(checkAnswer.value)return;
  checkAnswer.value=item;
  completeLocalReview();
}
function reveal(attempt:boolean){
  if(attempt){
    try{
      const answer=parseWork(sheet.value.kind,guess.value);
      if(answer.length!==1)throw Error("只填当前这一步。");
      prediction.value=answer[0]===step.value?.answer;
      retry.value=adaptation(checked.value!.run.skill,prediction.value);
    }catch(e){error.value=(e as Error).message;return}
  }
  error.value="";revealed.value=true;
}
function reset(){
  example.value=undefined;prediction.value=undefined;checkAnswer.value=undefined;
  checked.value=undefined;guess.value=retry.value=error.value="";show3D.value=false;focus();
}
function change(){
  earlier.value=checked.value!.compatible??"";
  const skill=checked.value!.run.skill;
  if(!fresh.value)saved=sheet.value;
  retried.value=fresh.value;fresh.value=true;
  let i=seed+(retried.value?7:0);
  const previous=sheet.value.fields;
  do{sheet.value=transfer(skill,i++,branch.value,!!props.review)}
  while(Object.keys(previous).every(k=>k==="work"||previous[k]===sheet.value.fields[k]));
  reset();
}
const question=computed(()=>{
  const skill=checked.value?.run.skill;
  const idea=sheet.value.kind==="cpu"?"新进程到达时，怎样判断是否要抢占":sheet.value.kind==="sync"?"信号量的负值和等待队列如何对应":"怎样在磁头方向与寻道距离之间选择";
  const evidence=probe.value&&checkAnswer.value
    ? retried.value?"我已经重练过一次，请帮我检查判断依据。":needsHelp.value?"我能排对顺序，但换个条件又判断错了。":"我排对了顺序，也通过了条件变化题。"
    : checked.value?.compatible?"我的顺序符合 "+checked.value.compatible+"，可能把规则混了。"
    : at.value>=0?"我在第 "+(at.value+1)+" 步出现分歧。":"";
  return "我在学 "+skill+"。"+evidence+(example.value?boundaryDraft[example.value]:"")+idea+"？请换个简单例子，先让我预测一步，等我回答。";
});
const maxTrack=computed(()=>Math.max(99,...(checked.value?.run.steps.flatMap(s=>[s.from??0,s.to??0])??[])));
</script>
<template>
<section class="lesson" tabindex="-1" ref="board" :aria-label="traceTitles[sheet.kind]+'逐步诊断'">
  <WorkPath :stage="fresh?(probe?3:2):checked?1:0"/>
  <small>{{fresh?(retried?'再练一次':review?'间隔复练':'无提示新题'):preview?'核对图中作业':'可编辑的示例'}} · {{traceTitles[sheet.kind]}}</small>
  <form v-if="!checked" @submit.prevent="check">
    <h3>{{fresh?'合上提示，自己算一遍':selfEntry?'照着原图填入题设和作答':preview?'先核对识别结果':'改成你的题，或试试这份错解'}}</h3>
    <img v-if="preview&&!fresh" :src="preview" alt="本次作业图"/>
    <p v-if="!fresh">{{rules[sheet.kind]}}</p>
    <p v-if="preview&&!fresh&&gaps.length" role="status">请补全{{gaps.join("、")}}</p>
    <label v-for="(text,key) in labels" :key="key">{{text}}
      <strong v-if="fresh&&key!=='work'">{{sheet.fields[key]}}</strong>
      <textarea v-else :aria-invalid="!!preview&&!fresh&&missing(sheet.fields[key])" v-model="sheet.fields[key]" :aria-label="text" :rows="['jobs','events','work','requests'].includes(key)?2:1"
        :maxlength="512" autocapitalize="characters" autocomplete="off" @input="error=''"/>
    </label>
    <small>只在本页推演，不计成绩。各项用空格分开。</small>
    <button class="go" :disabled="!!preview&&!fresh&&gaps.length>0">{{fresh?'核对这次作答':'确认数据，逐步核对'}}</button>
  </form>
  <template v-else-if="step">
    <div class="notice" :class="{correct:at<0}" role="status">
      <b>{{at<0?(sheet.kind==='sync'?'每一步的信号量值都吻合':'填写的顺序全部吻合'):at===checked.run.steps.length?'末尾多写了一步':'第 '+(at+1)+' 步首次不同'}}</b>
      <p v-if="at<0&&sheet.kind==='cpu'">本次只核对运行顺序。请对照下方起止时刻检查甘特图。</p>
      <p v-if="at>=0">你写的是 {{checked.work[at]??'空白'}}。{{checked.compatible?'这份顺序也符合 '+checked.compatible+'，可以对照两种规则。':''}}</p>
    </div>
      <p v-if="timing">{{timing}}</p>
    <div v-if="probe" class="stage">
      <b>顺序对了。条件一变呢？</b>
      <p>{{probe.question}}</p>
      <div v-if="!checkAnswer" class="bar">
        <button v-for="item in probe.options" :key="item" type="button" @click="answerProbe(item)">{{item}}</button>
      </div>
      <p v-else role="status">{{needsHelp?'这次应选 '+probe.expected+'。':'这一步也对了。'}}{{probe.reason}}</p>
      <p v-if="checkAnswer&&!retried">{{evidenceLine(earlier,!needsHelp,!!review)}}</p>
      <p v-else-if="checkAnswer">这次是重练。明天再试一次，检查能否独立完成。</p>
    </div>
    <div v-if="!probe||checkAnswer" class="stage">
      <div class="bar"><b>{{checked.run.skill}} · {{step.title}}</b><small>{{pos+1}} / {{checked.run.steps.length}}</small></div>
      <p v-if="!revealed||!checked.run.jobs">{{step.before}}</p>
      <CpuRace @attempt="example=$event" v-if="checked.run.jobs&&step.start!=null" :jobs="checked.run.jobs" :time="step.start" :preemptive="checked.run.skill==='SRTF'" :reveal="revealed"/>
      <p v-if="!revealed">{{nextMove(checked.run.skill,branch)}}</p>
      <form v-if="!revealed" @submit.prevent="reveal(true)">
        <label>{{prompt}}<input v-model="guess" maxlength="8" autocomplete="off"/></label>
        <div class="bar"><button class="go">再判断一次</button><button type="button" @click="reveal(false)">直接看推演</button></div>
      </form>
      <template v-else>
        <b v-if="retry&&pos===at">{{retry}}</b>
        <details v-if="sheet.kind==='cpu'" class="timeline" data-ui-transient>
          <summary>原题记录与各段起止时刻</summary>
          <p>{{step.after}}。{{step.reason}}</p>
          <span>本题 · 每格是一段运行时间</span>
          <div class="strip"><button v-for="(s,i) in checked.run.steps" :key="i" :aria-pressed="i===pos" @click="pos=i">{{s.answer}}<small>{{s.start}}–{{s.end}}</small></button></div>
          <template v-if="checked.run.alternate">
            <span>换成 {{checked.run.alternate.label}}</span>
            <div class="strip other"><span v-for="(s,i) in checked.run.alternate.steps" :key="i">{{s.answer}}<small>{{s.start}}–{{s.end}}</small></span></div>
          </template>
        </details>
        <div v-else-if="sheet.kind==='sync'" class="queue">
          <b>S = {{step.value}}</b><p>等待队列 · 队首先被唤醒</p>
          <div class="strip"><span v-for="name in step.queue" :key="name">{{name}}</span><span v-if="!step.queue?.length">空</span></div>
        </div>
        <div v-else>
          <div class="seek"><b>{{step.from}}</b><span>→</span><b>{{step.to}}</b></div>
          <button v-if="!failed" :aria-expanded="show3D" @click="show3D=!show3D">{{show3D?'收起三维磁盘':'在三维磁盘上看这一步'}}</button>
          <component :is="model" v-if="!failed&&show3D" :motion="motion==='immersive'" :key="pos"
            :state="{mode:'seek',surfaces:4,tracksPerSurface:maxTrack+1,sectorsPerTrack:12,selectedSurface:0,selectedTrack:step.to!,selectedSector:2,rotationRadians:0,phase:'idle',exploded:false,seekFromTrack:step.from}" @unavailable="failed=true"/>
          <small v-if="failed">三维暂不可用，仍可逐步查看磁道。</small>
        </div>
        <p v-if="!checked.run.jobs" aria-live="polite"><b>{{step.after}}</b><br/>{{step.reason}}</p>
        <div class="bar"><button :disabled="!pos" @click="pos--">上一步</button><button :disabled="pos===checked.run.steps.length-1" @click="pos++">下一步</button></div>
        <details data-ui-transient><summary>原题完整顺序与结果</summary>
          <p>{{checked.run.steps.map(s=>s.answer).join(' → ')}} · {{checked.run.metric}}</p>
          <p v-if="checked.run.alternate">{{checked.run.alternate.label}} · {{checked.run.alternate.steps.map(s=>s.answer).join(' → ')}}</p>
        </details>
      </template>
    </div>
    <button v-if="!fresh||((at>=0||(checkAnswer&&needsHelp))&&!retried)" class="go" @click="change">{{fresh?'换一组条件，再试一次':'合上提示，换一道题自己算 →'}}</button>
    <p v-else-if="at>=0">今天先停在这里，回看第一次不同的那一步。</p>
    <ReviewChoice v-if="fresh&&(!probe||checkAnswer)" :scope="scope" :skill="checked.run.skill" :review="review" :correct="at<0&&!needsHelp" :retried="retried"/>
    <button v-if="!fresh" @click="reset">回到原表，自己改一次</button>
    <button v-if="canAsk&&(!probe||checkAnswer)" @click="emit('ask',question)">请助教换个例子 · 先看草稿</button>
  </template>
  <p v-if="error" role="alert">{{error}}</p>
  <button v-if="review" @click="emit('back')">返回作业</button>
  <button v-else-if="fresh&&saved" @click="sheet=saved;fresh=retried=false;reset()">回看原题</button>
</section>
</template>
<style scoped>
.lesson{padding:15px;margin:12px 0;border:1px solid #dbe0f3;border-radius:18px;background:#f3f6ff;color:#22243a;line-height:1.6;font-size:14px;overflow-wrap:anywhere;outline:none}
.lesson h3{font-size:18px;line-height:1.4;margin:6px 0}.lesson p{margin:7px 0}img{width:100%;border-radius:10px}small{display:block;color:#505974;font-size:13px}
label{display:block;margin:11px 0 5px}textarea,input,strong,button{display:block;box-sizing:border-box;width:100%;background:white;border:1px solid #bfcae3;border-radius:11px;font:16px/1.5 var(--ui-font);padding:8px 10px;color:inherit;margin-top:4px}
strong{font-weight:650}button{cursor:pointer;min-height:44px;font-size:14px;font-weight:650;color:#3047bb;margin-top:8px}
button:disabled{opacity:.45;cursor:default}.go{background:#304bd4;color:white;border-color:transparent}.notice,.stage,.queue{padding:12px;border-radius:13px;margin-top:10px}
.notice{background:#ffe4ce}.correct{background:#e4f6ae}.stage{background:white}.bar,.seek,.strip{display:flex;align-items:center;justify-content:space-between;gap:6px}
.strip{flex-wrap:wrap;margin:6px 0 12px}.strip>*{flex:1 0 59px;text-align:center;background:#e8eeff;padding:5px 3px;border:1px solid transparent;border-radius:10px;font-weight:700;margin:0}.strip button[aria-pressed=true]{background:#dff775;border-color:#819c30;color:#22243a}
.other>*{background:#ffe5ce}.queue{background:#f1edff}.queue .strip span{background:white}.queue b{font-size:20px}
.seek{justify-content:center;gap:20px;background:#efebff;border-radius:14px;padding:12px;font-size:22px}.seek b:last-child{color:#3046ce}
summary{cursor:pointer;color:#3246b5;padding:10px 0}[role=alert]{color:#9e361f}
.lesson .bar>button{flex:1 1 0;width:auto;min-width:0}
.lesson .strip>button,.lesson .strip>span{flex:0 1 auto;min-width:47px;width:auto;padding:6px}
.lesson .strip{justify-content:flex-start}
section :is(textarea,input)[aria-invalid="true"]{background:#fff8de;border-color:#b47714}
</style>
