<script setup lang="ts">
import { ref } from "vue";
import type { AgentPage } from "../courseAgentContext";
import { samples, saveReview, scopeFor, topics, type Review } from "../workLesson";
import { studyToolNames } from "../studyTools";
import WorkReview from "./WorkReview.vue";
import WorkTransfer from "./WorkTransfer.vue";

const props=defineProps<{token:string;owner:string;page:AgentPage;items:Review[];scan:boolean;now:number;canAsk:boolean}>();
defineEmits<{photo:[];ask:[text:string]}>();
const choice=ref<keyof typeof samples>("replacement"), active=ref<Review>(), notice=ref("");
function cancel(item:Review){
  notice.value=saveReview(scopeFor(props.owner,props.page),item.skill,0)?"已取消本机提醒。":"未能取消，请检查浏览器存储。";
}
</script>
<template>
<section class="desk" aria-label="作业诊断">
  <WorkTransfer v-if="active" :token="token" :page="page" :owner="owner" :skill="active.skill" :due="active.due" @back="active=undefined"/>
  <template v-else>
    <div v-for="item in items" class="return" :key="item.skill">
      <b>{{topics[item.skill]}}</b>
      <button v-if="item.due<=now" @click="active=item">隔日回想 · 换题再试</button>
      <small v-else>{{new Date(item.due).toLocaleString('zh-CN',{month:'numeric',day:'numeric',hour:'2-digit',minute:'2-digit'})}} 后可复练</small>
      <button @click="cancel(item)">取消提醒</button>
    </div>
    <p v-if="notice" role="status">{{notice}}</p>
    <header><h3>从哪一步开始不同？</h3>
      <button v-if="scan" class="photo" @click="$emit('photo')">拍照或选图</button>
    </header>
    <div class="kinds" role="group" aria-label="手动核对题型">
      <button v-for="(_,key) in samples" :key="key" :aria-pressed="choice===key" @click="choice=key">{{studyToolNames[key]}}</button>
    </div>
    <WorkReview :key="choice" :sheet="{kind:choice,fields:samples[choice]}" :token="token" :page="page" :owner="owner" manual
      :can-ask="canAsk" @ask="$emit('ask',$event)"/>
  </template>
</section>
</template>
<style scoped>
.desk{overflow:auto;overscroll-behavior:contain;flex:1;min-height:0;padding:14px 16px max(22px,env(safe-area-inset-bottom));background:#fbfaf4}
header,.kinds,.return{display:flex;align-items:center;gap:6px;justify-content:space-between;flex-wrap:wrap}
.return{padding:10px;background:#eff8cf;border-radius:14px;margin-bottom:10px}
h3{font-size:18px;margin:8px 0}.kinds{margin-top:10px}.kinds button{flex:auto}
button{border:1px solid #d7dae6;min-height:44px;background:white;color:#34364a;border-radius:12px;padding:8px;font:600 14px/1.5 var(--ui-font);cursor:pointer}
.photo{background:#e0f577;border-color:#c1dd4b}button[aria-pressed=true]{background:#e7eaff;border-color:#6379ec;color:#263ebb}
</style>
