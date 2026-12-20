<script setup lang="ts">
import WorkPath from "./WorkPath.vue";
import { computed, nextTick, onBeforeUnmount, ref } from "vue";
import { agentSolveProblem } from "../courseAgentApi";
import type { AgentPage } from "../courseAgentContext";
import type { StudyToolResult } from "../studyTools";
import { expected, parseAnswers, practiceSeed,reviews, saveReview, scopeFor, topics, variant, type ClassicSkill, type Review } from "../workLesson";
import { probeFeedback, transferDraft, transferProbe } from "../transferProbe";
import ReviewChoice from "./ReviewChoice.vue";
import StudyToolTrace from "./StudyToolTrace.vue";

const props=defineProps<{token:string;page:AgentPage;owner:string;skill:ClassicSkill;review?:Review;canAsk?:boolean}>();
const emit=defineEmits<{back:[];ask:[text:string]}>();
const scope=scopeFor(props.owner,props.page);
const seed=practiceSeed(props.review);
const retried=ref(false);
const task=computed(()=>variant(props.skill,seed+(retried.value?5:0),!!props.review));
const raw=ref(task.value.fields.map(()=>"")),result=ref<StudyToolResult>(),busy=ref(false);
const error=ref(""), notice=ref(""), correct=ref<string[]>([]);
const answer=computed(()=>parseAnswers(props.skill,raw.value));
const diff=computed(()=>correct.value.findIndex((v,i)=>answer.value?.[i]!==v));
const probe=computed(()=>result.value&&diff.value<0?transferProbe(task.value.problem,correct.value[0]):undefined);
const guess=ref(""), panel=ref<HTMLElement>(), question=ref<HTMLElement>();
const number=computed(()=>guess.value.normalize("NFKC").trim());
const valid=computed(()=>/^\d{1,9}$/.test(number.value));
const checked=ref<{trace:StudyToolResult;answer:string;reason:string;correct:boolean}>();
const finished=computed(()=>!!result.value&&(!probe.value||!!checked.value));
const feedback=computed(()=>{
  const r=result.value;
  if(!r || diff.value<0)return "";
  if(r.kind==="banker"){
    const seq=correct.value[0], order=answer.value![0];
    const i=Array.from(seq).findIndex((name,j)=>name!==order[j]);
    return "前 "+i+" 步可以保留。第 "+(i+1)+" 步，先比较 "+order[i]+" 的剩余需求和可用量。完成 "+seq[i]+" 后再归还资源。";
  }
  if(r.input.kind==="paging"){
    const f=r.facts;
    return diff.value===0?r.input.address+" ÷ "+f.page_size_bytes+" 的商是 "+f.page+"，余数才是偏移。":
      "页 "+f.page+" 对应页框 "+f.frame+"。起点为 "+f.frame+" × "+f.page_size_bytes+"，再加偏移 "+f.offset+"。";
  }
  if(diff.value===0)return "第一次换页发生在第 "+(r.steps.findIndex(s=>s.values?.evicted!=null)+1)+" 次访问。"+r.assumptions[1];
  const hits=r.steps.flatMap((s,i)=>s.values?.hit?[i+1]:[]);
  return "第 "+hits.join("、")+" 次访问命中。用 "+r.steps.length+" 次访问减去 "+hits.length+" 次命中，再对照总数。";
});
function retry(){
  checked.value=undefined;guess.value="";
  retried.value=true;result.value=undefined;correct.value=[];raw.value=task.value.fields.map(()=>"");
  void nextTick(()=>question.value?.focus());
}
const request=new AbortController();
onBeforeUnmount(()=>request.abort());
function leave(){
  request.abort();
  emit("back");
}
async function submit(){
  if(busy.value||finished.value||!answer.value||(probe.value&&!valid.value))return;
  const problem=probe.value?.problem??task.value.problem;
  busy.value=true; error.value="";
  try{
    const r=await agentSolveProblem(props.token,props.page,problem,request.signal);
    if(request.signal.aborted)return;
    if(r.kind!==problem.kind)throw Error();
    if(probe.value){
      const check=probeFeedback(r);
      checked.value={...check,trace:r,correct:check.answer===String(Number(number.value))};
    }else{
      correct.value=expected(r);
      result.value=r;
    }
    if(finished.value&&props.review&&!props.review.key){
      const current=reviews(scope,Date.now()).find(t=>t.skill===props.skill);
      if(current?.due===props.review.due&&!saveReview(scope,props.skill,0))
        notice.value="请稍后在作业中取消本机提醒。";
    }
    await nextTick();
    panel.value?.focus({preventScroll:true});
    panel.value?.scrollIntoView?.({block:"nearest"});
  }catch{if(!request.signal.aborted)error.value="没能核算。请检查课程和网络状态，作答还在。"}
  finally{busy.value=false}
}
</script>
<template>
<section class="transfer" aria-label="无提示新题">
  <WorkPath :stage="probe?3:2"/>
  <small>{{retried?'再练一次':review?'隔日回想':'换一道题'}} · {{topics[skill]}}</small>
  <h3>现在，自己算一次</h3>
  <p ref="question" tabindex="-1" class="question">{{task.prompt}}</p>
  <form @submit.prevent="submit">
    <label v-for="(field,i) in task.fields" :key="field">{{field}}
      <input v-model="raw[i]" :disabled="busy||!!result" :inputmode="skill==='banker'?'text':'numeric'" autocomplete="off" maxlength="16" />
    </label>
    <template v-if="!result">
      <p v-if="!answer&&raw.every(x=>x.trim())" role="status">{{skill==='banker'?'请将 A、B、C 各填一次。':'请填非负整数。'}}</p>
      <small>不计成绩。只把新题题设交给课程求解器，答案在本页比对。</small>
      <button class="go" :disabled="!answer||busy">{{busy?'核算中…':'核对这次作答'}}</button>
    </template>
  </form>
  <p v-if="error&&!probe" role="alert">{{error}}</p>
  <section v-if="result" ref="panel" tabindex="-1" class="feedback" :class="{again:finished&&!checked?.correct}">
    <strong>{{diff<0?'第一问答对了':'先核对'+task.fields[diff]}}</strong>
    <p v-if="diff>=0" role="status">你写的是 {{answer?.[diff]}}，程序算出 {{correct[diff]}}。
      {{feedback}}</p>
    <template v-if="probe">
      <h3>条件一变呢？</h3>
      <p class="change">{{probe.question}}</p>
      <form v-if="!checked" @submit.prevent="submit">
        <label>{{probe.field}}
          <input v-model="guess" :disabled="busy" inputmode="numeric" maxlength="9" autocomplete="off"/>
        </label>
        <small v-if="guess.trim()&&!valid" role="status">请填非负整数。</small>
        <p v-if="error" role="alert">{{error}}</p>
        <button class="go" :disabled="busy||!valid">{{busy?'核算中…':'核对这一步'}}</button>
      </form>
      <template v-else>
        <p role="status"><b>{{checked.correct?'这一步也对了。':'你写的是 '+number+'，应为 '+checked.answer+'。'}}</b>{{checked.reason}}</p>
        <p v-if="retried">这次是重练。明天再试一次，看看能否独立完成。</p>
        <p v-else>{{checked.correct?'两次判断都对了。隔一段时间再试。':'换了条件后还会出错。对照两次推演，看看哪一步先变了。'}}</p>
      </template>
    </template>
    <template v-if="finished">
      <button v-if="!checked?.correct&&!retried" @click="retry">换一组条件，再试一次</button>
      <p v-else-if="diff>=0">先回看推演，今天不再加题。</p>
      <details data-ui-transient :open="diff>=0"><summary>{{checked?'新题核算过程':'核算过程'}}</summary><StudyToolTrace :result="result"/></details>
      <details v-if="checked" data-ui-transient :open="!checked.correct"><summary>条件变化后的核算过程</summary><StudyToolTrace :result="checked.trace"/></details>
      <button v-if="canAsk" @click="emit('ask',transferDraft(skill,!!checked,!!checked?.correct,retried))">请助教换个例子 · 先看提问草稿</button>
    </template>
  </section>
  <ReviewChoice v-if="finished" :skill="skill" :scope="scope" :review="review" :correct="!!checked?.correct" :retried="retried"/>
  <p v-if="notice" role="status">{{notice}}</p>
  <button @click="leave">{{busy?'取消核算并':''}}{{review?'返回作业':'回看原题'}}</button>
</section>
</template>
<style scoped>
.transfer{color:#242437;line-height:1.65;overflow-wrap:anywhere;padding:14px;background:white;border:1px solid #dedfea;border-radius:16px}
h3,p{margin:5px 0 12px}.question{white-space:pre-line;font-size:16px;font-weight:600;background:#f3f0ff;padding:12px;border-radius:12px}
input,label,small,button{display:block;width:100%;box-sizing:border-box}small{color:#505576;font-size:13px}
label{font-size:14px;margin-bottom:10px}input,button{font:inherit;font-size:16px;border-radius:11px;padding:9px 10px;background:white;color:#25304b;border:1px solid #b6bfda}
button{font-size:14px;font-weight:650;min-height:44px;margin-top:8px;cursor:pointer}
button:disabled{opacity:.6}.go{background:#304acf;color:white;border:none}.feedback{background:#effaca;border-radius:12px;margin:12px 0;padding:12px}
.again{background:#ffebdc}summary{cursor:pointer;padding:8px 0}
.change{white-space:pre-line;font-size:16px;font-variant-numeric:tabular-nums}
.transfer :is(button,input,summary):focus-visible{outline:3px solid #304acf;outline-offset:2px}
</style>
