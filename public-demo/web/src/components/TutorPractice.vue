<script setup lang="ts">
import {computed, onBeforeUnmount,ref,watch} from "vue";
import {practiceAnswer,type PracticeReply,type TutorPractice} from "../courseAgentApi";
import type {AgentPage} from "../courseAgentContext";
const props=defineProps<{plan:TutorPractice;page:AgentPage;token:string}>();
const emit=defineEmits<{advance:[plan:TutorPractice];pause:[];ask:[draft:string]}>();
const reply=ref<PracticeReply>(), pending=ref(false), warn=ref(""), expanded=ref(false);
const previousQuestion=ref("");
let alive=true;
onBeforeUnmount(()=>{alive=false});
watch(()=>props.plan.key,key=>{
  if(reply.value?.next.key!==key)reply.value=undefined;
  warn.value="";
});
const stage=computed(()=>({
  diagnose:"先判断",transfer:props.plan.level==="stretch"?"进阶挑战":"换个情境",waiting:"隔日回想",recall:"隔日回想",
  retry:"再次练习",done:"本轮结束",relearn:"回到关键条件"
})[props.plan.phase]);
const date=computed(()=>new Date((props.plan.due??0)*1000).toLocaleString("zh-CN",{month:"long",day:"numeric",hour:"2-digit",minute:"2-digit"}));
async function answer(choice:number){
  const id=props.plan.key;
  if(!id||pending.value||warn.value)return;
  pending.value=true;
  try{
    const response=await practiceAnswer(props.token,props.page,id,choice===2?null:choice);
    if(!alive||props.plan.key!==id)return;
    previousQuestion.value=props.plan.question??"";
    reply.value=response;
    emit("advance",response.next);
  }catch{
    if(alive && props.plan.key===id)warn.value="暂时无法确认进度，请重新打开助教查看。";
  }finally{pending.value=false}
}
</script>
<template>
<section class="practice" aria-label="私人练习">
  <button class="top" type="button" :aria-expanded="expanded" @click="expanded=!expanded">
    <span>{{plan.concept}} · {{stage}}</span><span>{{expanded?"收起":plan.phase==="diagnose"?"试一题":"查看"}}</span>
  </button>
  <div v-if="expanded" class="inner">
    <div class="track" aria-hidden="true"><span v-for="n in 3" :key="n" :class="{past:plan.step>=n}"/></div>
    <div v-if="reply" role="status" class="result">
      <div v-if="previousQuestion"><small>上一题 · {{previousQuestion}}</small></div>
      <strong>{{reply.matched?"判断正确":"一起核对"}} · {{reply.answer}}</strong>
      <p>{{reply.why}}</p>
      <div v-if="reply.contrast" class="pair" aria-label="对照理解">
        <p v-for="line in reply.contrast" :key="line">{{line}}</p>
      </div>
      <details v-if="reply.trace.length"><summary>查看逐步推演</summary><ol><li v-for="(line,i) in reply.trace" :key="i">{{line}}</li></ol></details>
    </div>
    <p v-if="plan.guidance">{{plan.guidance}}</p>
    <p v-if="plan.phase==='waiting'">{{date}} 后，打开这条学习路线的助教就能继续。</p>
    <p v-else-if="plan.phase==='done'">{{plan.step===3?"隔天这题答对了。":"这次基础练习答对了，还需要用新题检验。"}}本轮不再提醒。</p>
    <p v-else-if="plan.phase==='relearn'">先停一下，回到讲义找出改变结论的条件，再尝试课内练习。</p>
    <template v-else>
      <p>{{plan.question}}{{plan.step && !plan.question?.endsWith("？")?"？":""}}</p>
      <small>作答会将对错和进度存入「我的记忆」，供下次复习，可随时遗忘。不计成绩。</small>
      <div class="choices">
        <button v-for="(label,i) in [...(plan.choices??[]),'没把握']" :key="label" type="button" :disabled="pending||!!warn" @click="answer(i)">{{label}}</button>
      </div>
    </template>
    <p v-if="warn" role="alert">{{warn}}</p>
    <button v-if="reply && !reply.matched || plan.phase==='relearn'" type="button" @click="emit('ask','请用反例帮我弄清「'+plan.concept+'」的适用条件，先不要给下一题的答案。')">请助教换个例子</button>
    <button type="button" class="pause" @click="emit('pause')">暂停建议 24 小时</button>
  </div>
</section>
</template>
<style scoped>
.practice{background:#faf9ff;border:1px solid #ded9fa;border-radius:16px;margin:0 0 14px;line-height:1.65;overflow-wrap:anywhere;color:#25243b}
.practice button{background:white;border:1px solid #dcd7ed;border-radius:12px;padding:8px 12px;min-height:44px;white-space:normal;color:#342d85}
.practice button:hover{background:#f0ecff}
.practice .top{display:flex;justify-content:space-between;width:100%;align-items:center;padding:12px 15px;background:none;border:0;font-weight:650;gap:10px;text-align:left}
.top span:last-child{flex:none;color:#413bcc}
.inner{padding:0 14px 10px}.track{display:flex;gap:5px}.track span{height:5px;flex:1;background:#e4e0f4;border-radius:6px}.track .past{background:#6050da}
.result{margin:12px 0;padding:12px;border-radius:12px;background:#eff9d6}.result p{margin:5px 0}
.pair{display:grid;gap:6px;margin-top:10px}.pair p{margin:0;padding:7px 10px;border-radius:8px;background:white;border-inline-start:4px solid #7259e8}.pair p+p{border-color:#ee8247}
small{display:block;font-size:12px;color:#605f71}
.choices{display:flex;flex-wrap:wrap;gap:6px;margin:12px 0 6px}.choices button{flex:auto}
.practice .pause{background:none;border:0;color:#625c77;font-size:12px}
</style>
