<script setup lang="ts">
import { RouterLink, useRoute } from "vue-router";
import { useFreshLayout } from "../uiPreferences";
import { studioEnabled, useMotionMode, type MotionMode } from "../motionStudio";
const mode = useMotionMode();
const studyRoute = useFreshLayout() ? useRoute() : undefined;
withDefaults(defineProps<{ hasSession: boolean; motionEnabled?: boolean; motionReduced?: boolean; cpuSample?: boolean; workspaceLabel?: string }>(), { motionEnabled: true, workspaceLabel: "我的学习" });
defineEmits<{ toggleMotion: []; selectMode: [mode: MotionMode] }>();
</script>

<template>
  <a class="fusion-skip-link" href="#system-content">跳到主要内容</a>
  <header class="fusion-masthead" :class="{ 'cpu-header': cpuSample, 'studio-header':studioEnabled }">
    <RouterLink class="fusion-brand" :to="hasSession ? '/learn' : '/'" aria-label="操作系统课程智能体首页">
      <span class="fusion-brand-mark">OS<span v-if="!cpuSample">·</span></span>
      <span class="fusion-brand-name">{{ cpuSample ? '智学伴' : '操作系统' }}</span>
    </RouterLink>
    <nav class="masthead-nav" aria-label="主导航">
      <template v-if="studyRoute?.name === 'learning-home' && workspaceLabel === '我的学习' && hasSession">
        <RouterLink :to="{ path:'/learn',query:{courseId:studyRoute.query.courseId} }" class="home-tab">学习首页</RouterLink>
        <template v-if="studyRoute.query.courseId">
          <RouterLink :to="{ path:'/learn/record',query:{courseId:studyRoute.query.courseId} }">学习记录</RouterLink>
          <RouterLink :to="{ path:'/learn/mistakes',query:{courseId:studyRoute.query.courseId} }">错题本</RouterLink>
        </template>
        <RouterLink to="/welcome" class="welcome-tab">探索首页</RouterLink>
      </template>
      <template v-else>
        <RouterLink to="/welcome">{{ cpuSample ? '探索首页' : '展示首页' }}</RouterLink>
        <RouterLink to="/learn">{{ hasSession ? workspaceLabel : '进入课程' }}</RouterLink>
      </template>
      <div id="course-agent-nav"></div>
      <label v-if="studioEnabled" class="mode-pick" :title="motionReduced ? '已遵循系统的减少动态效果设置' : '选择动效强度'">
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="m13 2 2.7 7.3L23 12l-7.3 2.7L13 22l-2.7-7.3L3 12l7.3-2.7Z"/></svg>
        <select aria-label="页面动效" :disabled="motionReduced" :value="mode" @change="$emit('selectMode', ($event.target as HTMLSelectElement).value as MotionMode)">
          <option value="fresh">清新</option><option value="immersive">沉浸</option><option value="focus">专注</option>
        </select>
      </label>
      <button v-else type="button" class="motion-control" :aria-pressed="motionEnabled" :disabled="motionReduced"
        :title="motionReduced ? '已遵循系统的减少动态效果设置' : '切换页面动效'" @click="$emit('toggleMotion')">
        动效<span class="motion-value">{{ motionEnabled ? '开' : '关' }}</span>
      </button>
    </nav>
  </header>
</template>

<style scoped>
.cpu-header .mode-pick { display:inline-flex; position:relative; color:#334ed3; align-items:center; width:auto; margin:0; }
.mode-pick svg { position:absolute;left:9px;pointer-events:none }
.cpu-header .mode-pick select { font-weight:600; font-size:13px; font-family:inherit; cursor:pointer; color:inherit; min-width:0; width:79px; min-height:38px; padding:0 2px 0 28px; border:1px solid #dedfe9; border-radius:12px; background:#fff; }
@media(max-width:550px){.mode-pick svg{display:none}.cpu-header .mode-pick select{width:57px;padding-left:7px}}
#course-agent-nav:empty { display: none; }
.fusion-masthead.cpu-header {
  width: min(calc(100% - 80px), 1200px);
  padding: 16px 0;
  margin: 0 auto;
  background: var(--paper);
  border: 0;
  border-bottom: 1px solid #dedfd9;
  border-radius: 0;
  box-shadow: none;
}
.cpu-header .fusion-brand { gap: 10px; }
.cpu-header .fusion-brand-mark {
  display: grid;
  place-content: center;
  width: 35px;
  height: 35px;
  background: var(--ink);
  color: var(--panel);
  font: 800 15px/1 "Avenir Next", Arial, sans-serif;
  letter-spacing: -.04em;
  border-radius: 10px;
  box-shadow: inset 0 -3px 0 #070b24;
}
.cpu-header .fusion-brand-name { font-size: 18px; letter-spacing: .02em; }
.cpu-header .masthead-nav { gap: 26px; }
.cpu-header .masthead-nav a { font-size: 14px; font-weight: 550; color: var(--ink); }
.cpu-header .masthead-nav a:hover { color: var(--accent); }
.system-fusion .cpu-header .motion-control {
  display: inline-flex;
  align-items: center;
  gap: 9px;
  min-height: 44px;
  padding: 4px;
  color: var(--muted);
  font-weight: 500;
  font-size: 13px;
  background: transparent;
  border: none;
}
.cpu-header .motion-value {
  display: inline-flex;
  align-items: center;
  justify-content: space-between;
  background: var(--muted);
  font-size: 11px;
  padding-inline: 4px 7px;
  width: 46px;
  height: 24px;
  border-radius: 99px;
  color: white;
}
.cpu-header .motion-value::before {
  content: "";
  width: 16px;
  height: 16px;
  background: white;
  border-radius: 50%;
}
.cpu-header [aria-pressed=true] .motion-value { background: var(--accent); flex-direction: row-reverse; padding-inline: 7px 4px; }
.fusion-masthead:has(#course-agent-nav:not(:empty)) {
  position: sticky;
  z-index: 16;
  top: 0;
  width: 100%;
  max-width: none;
  height: 58px;
  padding: 6px max(16px, calc((100% - 1200px) / 2));
  flex-wrap: nowrap;
  margin: 0;
  border: 0;
  border-bottom: 1px solid var(--line);
  background: var(--paper);
  border-radius: 0;
  box-shadow: none;
}
@media (max-width: 700px) {
  .fusion-masthead.cpu-header { width: calc(100% - 32px); padding-block: 8px; flex-wrap: nowrap; gap: 8px; }
  .fusion-masthead:has(#course-agent-nav:not(:empty)) { padding-inline: 10px; width: 100%; gap: 8px; }
  .cpu-header .masthead-nav, .fusion-masthead:has(#course-agent-nav:not(:empty)) .masthead-nav { gap: 14px; }
  .cpu-header .masthead-nav a, .fusion-masthead:has(#course-agent-nav:not(:empty)) .masthead-nav a { font-size: 13px; }
  .cpu-header .fusion-brand { gap: 7px; }
  .cpu-header .fusion-brand-name { font-size: 16px; }
  .fusion-masthead:has(#course-agent-nav:not(:empty)) .fusion-brand-name { display: none; }
  .fusion-masthead:has(#course-agent-nav:not(:empty)) .motion-control { padding-left: 0; border-left: 0; }
}
@media (max-width: 520px) {
  .fusion-masthead.cpu-header .masthead-nav,
  .fusion-masthead:has(#course-agent-nav:not(:empty)) .masthead-nav { gap: 10px; }
  .fusion-masthead:has(#course-agent-nav:not(:empty)) .masthead-nav { gap: 8px; }
  .fusion-masthead.cpu-header .motion-control { gap: 5px; }
}
@media (max-width: 354px) {
  .cpu-header .fusion-brand-name { display: none; }
  .fusion-masthead:has(#course-agent-nav:not(:empty)) .masthead-nav { gap: 5px; }
  .cpu-header:has(#course-agent-nav:not(:empty)) .motion-value { width: auto; background: transparent; color: var(--accent); padding: 0; }
  .cpu-header:has(#course-agent-nav:not(:empty)) .motion-value::before { display: none; }
}
@media(max-width:610px) {
  .fusion-masthead.studio-header:has(.home-tab):has(#course-agent-nav:not(:empty)) .fusion-brand-name { display:inline; }
}
</style>
