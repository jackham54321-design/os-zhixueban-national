<script setup lang="ts">
import {ref} from "vue";
import {checkLesson,scheduleRevisit,type LessonDecision,type LessonProbe} from "../courseAgentApi";
import type {AgentPage} from "../courseAgentContext";

const props=defineProps<{check:LessonProbe;turn:string;token:string;page:AgentPage;disabled:boolean}>();
const emit=defineEmits<{ask:[question:string]}>();
const choice=ref<boolean|null>(), saving=ref(false), scheduled=ref(""), warning=ref("");
const result=ref<LessonDecision>();
async function decide(answer:boolean|null){
  if(props.disabled || saving.value || result.value)return;
  saving.value=true;warning.value="";
  try{
    result.value=await checkLesson(props.token,props.page,props.turn,answer);
    choice.value=answer;
  }catch{warning.value="暂时无法核对，请确认当前课程与测评状态。"}
  finally{saving.value=false}
}
async function remember(){
  if(props.disabled || choice.value===undefined || saving.value || scheduled.value)return;
  saving.value=true;warning.value="";
  try{
    const {due}=await scheduleRevisit(props.token,props.page,props.turn,choice.value);
    scheduled.value=new Date(due*1000).toLocaleDateString("zh-CN",{month:"long",day:"numeric"});
  }catch{warning.value="未能确认提醒，请先查看「我的记忆」。"}
  finally{saving.value=false}
}
</script>
<template>
  <details class="lesson-probe">
    <summary>试着判断 · {{check.concept}}</summary>
    <p>{{check.claim}}</p>
    <p v-if="warning" role="alert">{{warning}}</p>
    <div v-if="!result" class="choices">
      <button type="button" :disabled="disabled || saving" @click="decide(true)">成立</button>
      <button type="button" :disabled="disabled || saving" @click="decide(false)">不成立</button>
      <button type="button" :disabled="disabled || saving" @click="decide(null)">没把握</button>
    </div>
    <div v-else aria-live="polite">
      <strong>{{result.matched?"判断对了":("先看"+result.prior)}} · {{result.correct?"成立":"不成立"}}</strong>
      <p>{{result.reason}}</p>
      <p v-if="result.matched">合上讲义，试着自己举一个结论相反的例子。</p>
      <button v-else type="button" :disabled="disabled" @click="emit('ask','请用一个反例帮我理解「'+check.concept+'」中的'+result.prior+'，让我自己再判断。')">请助教换个例子</button>
      <p v-if="scheduled">已安排 {{scheduled}} 回想。可在「我的记忆」取消。</p>
      <template v-else>
        <p class="note">只记本课复习目标和时间，回到网站时提醒。不会记入成绩。</p>
        <button type="button" :disabled="disabled || saving" @click="remember">{{saving?"正在保存…":result.matched?"记住目标，3 天后提醒":"记住目标，明天提醒"}}</button>
      </template>
    </div>
  </details>
</template>
<style scoped>
.lesson-probe{color:#243322;background:#f7faeb;border:1px solid #d4e5a7;padding:4px 14px 6px;border-radius:14px;margin:14px 0;line-height:1.65;overflow-wrap:anywhere}
.lesson-probe summary{cursor:pointer;font-weight:700;padding:10px 0;color:#304516}
.lesson-probe p{margin:6px 0 12px}
.lesson-probe button{background:white;padding:7px 12px;border:1px solid #bfceae;border-radius:12px;min-height:42px;margin-bottom:6px;color:#304516;font:inherit}
.lesson-probe .choices{display:flex;gap:8px;flex-wrap:wrap}
.lesson-probe .note{font-size:13px;color:#516044}
</style>
