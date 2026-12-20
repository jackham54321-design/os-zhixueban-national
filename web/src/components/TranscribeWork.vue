<script setup lang="ts">
import {ref} from "vue";
import type {AgentPage} from "../courseAgentContext";
import type {Worksheet} from "../courseAgentApi";
import {fields,traceTitles,type TraceKind,type TraceSheet} from "../workTraces";
import TraceLesson from "./TraceLesson.vue";
import WorkReview from "./WorkReview.vue";

defineProps<{preview:string;owner:string;page:AgentPage;token:string;canAsk:boolean}>();
defineEmits<{ask:[text:string]}>();
const classic={
  paging:["逻辑地址",["address","size","unit","table","work"]],
  replacement:["页面置换",["algorithm","frames","refs","work"]],
  banker:["安全序列",["available","matrix","work"]]
} as const;
const sheet=ref<TraceSheet|Worksheet>();
function blank(keys:readonly string[]){return Object.fromEntries(keys.map(k=>[k,""]))}
function choose(kind:TraceKind|Worksheet["kind"]){
  if(kind==="cpu"||kind==="disk"||kind==="sync")
    sheet.value={kind,fields:blank(Object.keys(fields[kind]))};
  else sheet.value={kind,fields:blank(classic[kind][1])};
}
function trace(s:TraceSheet|Worksheet):s is TraceSheet{return Object.hasOwn(fields,s.kind)}
</script>
<template>
  <div class="transcribe">
    <template v-if="!sheet">
      <img :src="preview" alt="本次作业图">
      <h3>对着题图填，按哪种规则核对？</h3>
      <div class="options">
        <button v-for="(title,key) in traceTitles" type="button" :key="key" @click="choose(key)">{{title}}</button>
        <button v-for="(item,key) in classic" type="button" :key="key" @click="choose(key)">{{item[0]}}</button>
      </div>
      <p>前三项在浏览器推演。后三项只将填写的数据交给本站程序核算。均不再发送图片。</p>
    </template>
    <template v-else>
      <button type="button" @click="sheet=undefined">清空填写并重选题型</button>
      <TraceLesson v-if="trace(sheet)" :sheet="sheet" :owner="owner" :page="page" :preview="preview" :can-ask="canAsk" self-entry @ask="$emit('ask',$event)"/>
      <WorkReview v-else :sheet="sheet" :owner="owner" :page="page" :preview="preview" :token="token" :can-ask="canAsk" self-entry @ask="$emit('ask',$event)"/>
    </template>
  </div>
</template>
<style scoped>
.transcribe{min-width:0;line-height:1.6}
.options{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}
.transcribe img{display:block;max-width:100%;max-height:46dvh;margin:auto;border-radius:10px}
.transcribe button{font:inherit;border:1px solid var(--line);border-radius:12px;background:#eef1ff;color:#253bb3;min-height:44px;cursor:pointer}
.transcribe p{font-size:14px;color:var(--muted)}
</style>
