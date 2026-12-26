<script setup lang="ts">
import { computed, type Ref } from "vue";
import type { RouteLocationNormalizedLoaded } from "vue-router";
import scope from "../data/finalReviewScope.json";
const props = defineProps<{teacher:boolean; route:Readonly<Ref<RouteLocationNormalizedLoaded>>}>();
const entries = [
  ["学习台", "/learn"],
  ["找课", "/learn/408"],
  ["读课", "/learn/points/OS408-OV-KP-01"],
  ["三维实验", "/learn/final/essentials/linking-modes"],
  ["错题", "/learn/mistakes"],
  ["教师", "/learn"]
] as const;
const current = computed(() => props.teacher ? 5 : entries.findIndex(([,path])=>path===props.route.value.path));
function destination(path:string,i:number) {
  const params = new URLSearchParams({uiState:"sample",uiRole:i===5?"teacher":"student",courseId:i===3?scope.course_id:"course-1"});
  if(i===2) {params.set("pathType","exam_408");params.set("stageId","OS408-OV-STG-L01");}
  return path+"?"+params;
}
</script>
<template>
  <div class="sample-bar">
    <nav aria-label="切换本地样板">
      <strong>本地样板 <span>· 模拟数据，不写入正式账号</span></strong>
      <a v-for="([label,path], i) in entries" :key="label" :aria-current="current===i?'page':undefined"
         :href="destination(path,i)">{{label}}</a>
    </nav>
  </div>
</template>
<style scoped>
.sample-bar { background:#f6f2ff; color:#292638; border-bottom:1px solid #e8dffc; font: 500 13px/1.5 var(--ui-font); }
.sample-bar nav { display:flex; align-items:center; gap:6px; max-width:1200px; width:calc(100% - 48px); margin:auto; padding:5px 0; }
.sample-bar strong { color:#412e76; margin-right:auto; font-size:13px; font-weight:620; }
.sample-bar strong span { color:#625884; font-weight:450; }
.sample-bar a { display:flex; align-items:center; justify-content:center; border-radius:7px; min-height:36px; padding:0 16px; color:#40365d; text-decoration:none; white-space:nowrap; }
.sample-bar a:hover { background:#e5dcff; }
.sample-bar a[aria-current] { color:#192039; background:#dff682; font-weight:700; }
.sample-bar a:focus-visible { outline:2px solid #4930a4; outline-offset:2px; }
@media(max-width:740px){
  .sample-bar nav { width:100%; padding:4px 8px; gap:2px; justify-content:space-between; }
  .sample-bar a { min-height:40px; font-size:13px; padding-inline:6px; }
  .sample-bar strong { font-size:0; margin:0; }
  .sample-bar strong span { font-size:0; }
  .sample-bar strong::before { content:"模拟"; font-size:11px; color:#625884; }
}
@media(max-width:375px){.sample-bar a { padding-inline:3px; font-size:12px; }}
</style>
