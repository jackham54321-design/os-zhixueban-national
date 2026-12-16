<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from "vue";
import { agentSolveProblem } from "../courseAgentApi";
import type { AgentPage } from "../courseAgentContext";
import type { StudyToolResult } from "../studyTools";
import { expected, parseAnswers, reviews, saveReview, scopeFor, topics, variant, type Skill } from "../workLesson";
import StudyToolTrace from "./StudyToolTrace.vue";

const props=defineProps<{token:string;page:AgentPage;owner:string;skill:Skill;due?:number}>();
const emit=defineEmits<{back:[]}>();
const scope=scopeFor(props.owner,props.page);
const seed=Math.floor(Math.random()*10000);
const retried=ref(false);
const task=computed(()=>variant(props.skill,seed+(retried.value?5:0),!!props.due));
const raw=ref(task.value.fields.map(()=>"")),result=ref<StudyToolResult>(),busy=ref(false);
const error=ref(""), notice=ref(""), correct=ref<string[]>([]), kept=ref(false);
const answer=computed(()=>parseAnswers(props.skill,raw.value));
const diff=computed(()=>correct.value.findIndex((v,i)=>answer.value?.[i]!==v));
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
  retried.value=true;result.value=undefined;correct.value=[];raw.value=task.value.fields.map(()=>"");
}
const request=new AbortController();
onBeforeUnmount(()=>request.abort());
function remember(yes:boolean){
  const due=yes?Date.now()+86400000:0;
  if(!saveReview(scope,props.skill,due)){notice.value="未能在此浏览器保存更改。";return}
  kept.value=yes;
  notice.value=yes?"已约好，24 小时后在这条学习路线的助教里见。":"已取消本机提醒。";
}
async function submit(){
  if(!answer.value||busy.value||result.value)return;
  busy.value=true; error.value="";
  try{
    const r=await agentSolveProblem(props.token,props.page,task.value.problem,request.signal);
    if(request.signal.aborted)return;
    if(r.kind!==task.value.problem.kind)throw Error();
    correct.value=expected(r);
    result.value=r;
    const current=reviews(scope,Date.now()).find(t=>t.skill===props.skill);
    if(props.due&&current?.due===props.due&&!saveReview(scope,props.skill,0))
      notice.value="请稍后在作业中取消本机提醒。";
    else if(current&&current.due!==props.due)kept.value=true;
  }catch{error.value="没能核算。请检查课程和网络状态，作答还在。"}
  finally{busy.value=false}
}
</script>
<template>
<section class="transfer" aria-label="无提示新题">
  <small>{{retried?'再练一次':due?'隔日回想':'换一道题'}} · {{topics[skill]}}</small>
  <h3>现在，自己算一次</h3>
  <p class="question">{{task.prompt}}</p>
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
  <p v-if="error" role="alert">{{error}}</p>
  <section v-if="result" class="feedback" :class="{again:diff>=0}" role="status">
    <strong>{{diff<0?(retried?'复练答对了':'这道新题答对了'):'先核对'+task.fields[diff]}}</strong>
    <p v-if="diff>=0">你写的是 {{answer?.[diff]}}，程序算出 {{correct[diff]}}。
      {{feedback}}</p>
    <button v-if="diff>=0&&!retried" @click="retry">换一组条件，再试一次</button>
    <p v-else-if="diff>=0">先回看推演，今天不再加题。</p>
    <details data-ui-transient :open="diff>=0"><summary>核算过程</summary><StudyToolTrace :result="result"/></details>
  </section>
  <template v-if="result&&scope">
    <template v-if="!due||diff>=0||kept||retried">
      <small>仅本机记住练习主题与到期时间，不存照片、答案或分数。</small>
      <button @click="remember(!kept)">{{kept?'取消这项提醒':diff<0?'明天换题再问我':'明天让我再试一次'}}</button>
    </template>
    <p v-else-if="!notice">这轮先到这里，不再提醒。</p>
    <p v-if="notice" role="status">{{notice}}</p>
  </template>
  <button :disabled="busy" @click="emit('back')">{{due?'返回作业':'回看原题'}}</button>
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
</style>
