<script lang="ts">
import type { LearningOverview } from "../api";

// These illustrations correspond to one syllabus. Keep a plain directory for other courses.
const topics=[/引论|概述/,/进程/,/调度/,/存储器管理|内存管理/,/虚拟存储|虚拟内存/,/设备|输入输出/,/文件/,/磁盘/];
export function atlasChapters(course: LearningOverview) {
  const chapters = [...course.chapters].sort((a,b)=>(a.chapter_order??0)-(b.chapter_order??0));
  if (chapters.length !== topics.length || !chapters.every((c,i) =>
    c.chapter_order === i+1 && topics[i].test(c.chapter) && c.stage_source_ids.length
  )) return [];
  return chapters;
}
</script>

<script setup lang="ts">
import { computed, ref, onMounted, shallowRef, watch, nextTick } from "vue";
import { useRoute } from "vue-router";
import type { MotionMode } from "../motionStudio";
import { stageTopics } from "../learningLabels";
import TopicLines from "./TopicLines.vue";
import { learningWritesAllowed } from "./learningAccess";

const props=defineProps<{course:LearningOverview;mode:MotionMode}>();
const route=useRoute(), root=ref<HTMLElement>();
const chapters = computed(() => atlasChapters(props.course));
const requested=computed(()=>route.hash==="#atlas" && (!route.query.courseId || route.query.courseId===props.course.course_id));
const open=ref(requested.value);
// The chapter picker remains usable even if an older tab cannot fetch the illustration.
const ChapterTerrain = shallowRef<typeof import("./ChapterTerrain.vue").default>();
const terrainFailed = ref(false);
watch(open, async (expanded, _, onCleanup) => {
  if (!expanded || ChapterTerrain.value) return;
  let active = true;
  onCleanup(() => { active = false; });
  try {
    const terrain = await import("./ChapterTerrain.vue");
    if (active) ChapterTerrain.value = terrain.default;
  } catch {
    if (active) terrainFailed.value = true;
  }
}, { immediate: true });
const picked=ref(0);
const selected=computed(()=>picked.value || chapters.value.find(c=>c.stage_source_ids.includes(props.course.continue_target?.stage_source_id??""))?.chapter_order||1);
const chapter=computed(()=>chapters.value[selected.value-1]);
const stages = computed(() => chapter.value.stage_source_ids.map(id =>
  props.course.stages.find(s => s.source_id === id) ?? { source_id:id, objective:"", latest_passed:false }
));
const passed=computed(()=>learningWritesAllowed(props.course) ? chapters.value.filter(c=>
  c.stage_source_ids.every(id=>props.course.stages.some(s=>s.source_id===id && s.latest_passed===true))
).map(c=>c.chapter_order as number):[]);
async function reveal() {
  if(!requested.value) return;
  open.value=true; await nextTick();
  root.value?.scrollIntoView({block:"start"});
}
onMounted(reveal);
watch(requested,reveal);
</script>

<template>
  <section v-if="chapters.length" ref="root" class="atlas" :class="{ animate:mode!=='focus' }">
    <button class="map-title" :aria-expanded="open" @click="open=!open">
      <svg viewBox="0 0 32 32" width="30" height="30" stroke="#25243a" stroke-width="1.8" stroke-linejoin="round" aria-hidden="true">
        <path fill="#d9f45c" d="m2 8 9-5v21l-9 5z"/><path fill="#c4b8fa" d="m11 3 10 5v21l-10-5z"/><path fill="#ffab84" d="m21 8 9-5v21l-9 5z"/>
      </svg>
      知识地图 <small>8 章</small>
      <span>{{open?"收起":"展开"}}</span>
      <svg width="15" height="10" viewBox="0 0 15 10" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="m1 2 6.5 6L14 2"/></svg>
    </button>
    <div v-if="open" class="terrain">
      <ChapterTerrain v-if="ChapterTerrain" :selected="selected" :passed="passed" :motion="mode!=='focus'" @select="picked=$event" />
      <select v-else-if="terrainFailed" :value="selected" @change="picked=Number(($event.target as HTMLSelectElement).value)" aria-label="选择章节">
        <option v-for="(c,i) in chapters" :key="i" :value="i+1">{{i+1}} · {{c.chapter}}</option>
      </select>
      <span v-else role="status">正在加载地图…</span>
      <div :key="selected" class="dest" aria-live="polite">
        <small>第 {{selected}} 章 · {{stages.length}} 个阶段 · {{chapter.knowledge_point_count}} 个知识点</small>
        <h3>{{ chapter.chapter }}</h3>
        <RouterLink v-for="(s,i) in stages" :key="s.source_id"
          :to="{path:'/learn/stages/'+encodeURIComponent(s.source_id),query:{courseId:course.course_id}}">
          <b>{{i+1}}</b>
          <TopicLines compact :items="stageTopics(s.objective || '第 '+(i+1)+' 阶段')" />
          <span v-if="s.latest_passed && learningWritesAllowed(course)" class="done">已通过</span><span v-else aria-hidden="true">→</span>
        </RouterLink>
      </div>
    </div>
  </section>
</template>

<style scoped>
.atlas {margin:0 0 26px;background:white;border:1px solid #e1e2db;border-radius:17px;scroll-margin-top:85px;color:#232335}
.atlas .map-title{width:100%;display:flex;gap:12px;align-items:center;padding:19px 26px;min-height:60px;border-radius:17px;box-shadow:none;background:none;color:#232335;border:none;font-size:19px;font-weight:680;cursor:pointer}
.map-title small,.map-title span,.dest small {font-size:14px;font-weight:500;color:#646577}
.map-title span{margin-left:auto}
.map-title[aria-expanded=true] svg:last-child{transform:rotate(180deg)}
.terrain{display:grid;grid-template-columns:minmax(0,1.9fr) minmax(280px,1fr);align-items:center;gap:22px;padding:0 28px 26px 18px}
.terrain select{width:100%;min-width:0;min-height:46px;font-size:16px;color:inherit;background:white;border:1px solid #d8d9d5;border-radius:12px;padding:8px}
.dest{padding:24px;border-radius:16px;background:#f8f8f2;min-width:0}
.atlas .dest h3{font-size:23px;line-height:1.4;letter-spacing:-.035em;margin:8px 0 15px;color:#212337}
.dest a{display:flex;align-items:center;gap:11px;text-decoration:none;color:#29293b;border-top:1px solid #ddded9;font-size:15px;line-height:1.6;min-height:52px;padding:11px 0}
.dest b{font-size:13px;color:#344dd1;background:#e1e6ff;line-height:26px;min-width:26px;text-align:center;border-radius:8px}
.dest a:has(.many-topics){align-items:flex-start}
.dest .topic-lines{flex:1}
.dest a:has(.many-topics) > span{line-height:26px}
.dest a span:last-child{margin-left:auto;color:#304ed4;white-space:nowrap}
.dest a:hover{color:#304ed4}.dest .done{font-size:12px}
@media(prefers-reduced-motion:no-preference){.animate .terrain,.animate .dest{animation:rise .28s ease-out}}
@keyframes rise{from{transform:translateY(6px);opacity:.45}}
@media(max-width:850px){.terrain{grid-template-columns:minmax(0,1fr);padding:0 10px 12px;gap:8px}.dest{padding:17px}.atlas .dest h3{font-size:20px}.atlas .map-title{padding:14px 16px;gap:8px;font-size:17px}}
</style>
