<script setup lang="ts">
import { inject, ref, watch } from "vue";
import type { AgentPage } from "../courseAgentContext";
import { samples, saveReview, scopeFor, topics, isDue,type Review,type ClassicSkill } from "../workLesson";
import { samples as traceExamples,traceTopics,traceTitles,type TraceKind } from "../workTraces";
import {workAccount} from "../workAccount";
import TraceLesson from "./TraceLesson.vue";
import { studyToolNames } from "../studyTools";
import WorkReview from "./WorkReview.vue";
import WorkTransfer from "./WorkTransfer.vue";

const props=defineProps<{token:string;owner:string;page:AgentPage;items:Review[];scan:boolean;now:number;canAsk:boolean;target?:unknown}>();
defineEmits<{photo:[];ask:[text:string]}>();
const choice=ref<keyof typeof samples|TraceKind>("replacement"), active=ref<Review>(), notice=ref("");
const account=inject(workAccount,null),saving=ref(false);
const isTrace=(kind:string):kind is TraceKind=>Object.hasOwn(traceTitles,kind);
watch(()=>props.target,target=>{
  active.value=props.items.find(i=>i.skill===target&&isDue(i,props.now));
  if(typeof target==="string"&&isTrace(target))choice.value=target;
},{immediate:true});
async function cancel(item:Review,upgrade=false){
  if(saving.value)return;
  if(item.key||upgrade){
    const key=item.key??account?.plan.value?.keys[item.skill];
    if(!key||!account)return;
    saving.value=true;
    try{
      await account.change(item.skill,key,upgrade?"start":"cancel");
      notice.value=upgrade?"已加入账号计划，明天复练。":"已取消账号提醒。";
    }catch{notice.value="计划可能已变化，请重新打开助教确认。"}
    finally{saving.value=false}
    return;
  }
  notice.value=saveReview(scopeFor(props.owner,props.page),item.skill,0)?"已取消本机提醒。":"未能取消，请检查浏览器存储。";
}
</script>
<template>
<section class="desk" aria-label="作业诊断">
  <TraceLesson v-if="active&&Object.hasOwn(traceTopics,active.skill)" :review="active" :page="page" :owner="owner" :can-ask="canAsk" @ask="$emit('ask',$event)" @back="active=undefined"/>
  <WorkTransfer :can-ask="canAsk" @ask="$emit('ask',$event)" v-else-if="active" :token="token" :page="page" :owner="owner" :skill="active.skill as ClassicSkill" :review="active" @back="active=undefined"/>
  <template v-else>
    <div v-for="item in items" class="return" :key="item.skill">
      <b>{{topics[item.skill]}} · {{item.key?'账号':'本机'}}</b>
      <button v-if="isDue(item,now)" @click="active=item">隔日回想 · 换题再试</button>
      <small v-else>{{new Date(item.due).toLocaleString('zh-CN',{month:'numeric',day:'numeric',hour:'2-digit',minute:'2-digit'})}} 后可复练</small>
      <button v-if="!item.key&&account?.plan.value?.keys[item.skill]" :disabled="saving" @click="cancel(item,true)">转入账号 · 从明天开始</button>
      <button :disabled="saving" @click="cancel(item)">取消提醒</button>
    </div>
    <p v-if="notice" role="status">{{notice}}</p>
    <header><h3>从哪一步开始不同？</h3>
      <button v-if="scan" class="photo" @click="$emit('photo')">拍照或选图</button>
    </header>
    <div class="kinds" role="group" aria-label="手动核对题型">
      <button v-for="(_,key) in samples" :key="key" :aria-pressed="choice===key" @click="choice=key">{{studyToolNames[key]}}</button>
      <button v-for="(title,key) in traceTitles" :key="key" :aria-pressed="choice===key" @click="choice=key">{{title}}</button>
    </div>
    <TraceLesson v-if="isTrace(choice)" :key="choice" :sheet="{kind:choice,fields:traceExamples[choice]}" :page="page" :owner="owner" :can-ask="canAsk" @ask="$emit('ask',$event)"/>
    <WorkReview v-else :key="choice" :sheet="{kind:choice,fields:samples[choice]}" :token="token" :page="page" :owner="owner" manual
      :can-ask="canAsk" @ask="$emit('ask',$event)"/>
  </template>
</section>
</template>
<style scoped>
.desk{overflow:auto;overscroll-behavior:contain;flex:1;min-height:0;padding:14px 16px max(22px,env(safe-area-inset-bottom));background:#fbfaf4}
header,.kinds,.return{display:flex;align-items:center;gap:6px;justify-content:space-between;flex-wrap:wrap}
.return{padding:10px;background:#eff8cf;border-radius:14px;margin-bottom:10px}
.return b{width:100%}
h3{font-size:18px;margin:8px 0}.kinds{margin-top:10px}.kinds button{flex:auto}
button{border:1px solid #d7dae6;min-height:44px;background:white;color:#34364a;border-radius:12px;padding:8px;font:600 14px/1.5 var(--ui-font);cursor:pointer}
.photo{background:#e0f577;border-color:#c1dd4b}button[aria-pressed=true]{background:#e7eaff;border-color:#6379ec;color:#263ebb}
.kinds{display:grid;grid-template-columns:repeat(3,minmax(0,1fr))}
.kinds button{font-size:13px;padding:5px 2px}
@media(max-width:360px){.kinds{grid-template-columns:repeat(2,minmax(0,1fr))}}
</style>
