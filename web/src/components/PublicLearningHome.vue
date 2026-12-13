<script setup lang="ts">
import { onMounted, ref, useId } from "vue";
import { learningDemos, schedulingCases } from "../learningDemos";
import CpuExperiment from "./cpu/CpuExperiment.vue";
import SystemIllustration from "./SystemIllustration.vue";

const example = schedulingCases[0]!;
const trial = ref<number | null>(null);
const alternatives = learningDemos.filter(item => item.slug !== "cpu-scheduling");
const arrowId = useId() + "-lab-arrow-";
onMounted(() => { document.title = "OS 智学伴 · 操作系统交互实验"; });
</script>

<template>
  <main class="cpu-home cpu-palette" aria-labelledby="public-title">
    <section class="cpu-lead">
      <div class="lead-text">
        <p class="chapter-line"><span class="cpu-glyph" aria-hidden="true"><i></i><i></i><i></i></span> 操作系统 <span>/</span> CPU 调度</p>
        <h1 id="public-title">短任务来了，<br />要让出 <em>CPU<svg viewBox="0 0 145 16" fill="none" aria-hidden="true">
          <path d="M3 12Q57 0 142 6" stroke="#2f4ed1" stroke-width="4" stroke-linecap="round"/>
          <path d="M17 15Q76 7 130 10" stroke="#2f4ed1" stroke-width="1.4" stroke-linecap="round"/>
        </svg></em> 吗？</h1>
        <p class="opening">A 已经跑了 2 个时间单位，还剩 5。<br class="wide-only" />这时 B 来了，需要 {{ trial ?? 4 }}。<strong>谁先跑？</strong></p>
        <div class="lead-actions">
          <RouterLink to="/try/cpu-scheduling" class="cpu-primary">自己预测一次
            <svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M4 12H20m-7-7 7 7-7 7"/></svg>
          </RouterLink>
          <span>约 8 分钟 · 免登录</span>
        </div>
        <p class="lead-note">切换规则，拖动时间线，看谁在用 CPU。</p>
      </div>
      <div class="instrument">
        <CpuExperiment :jobs="example.jobs" :probe="example.probe" allow-trial @trial="trial=$event" />
        <p class="assumptions">单 CPU，运行时长已知，无 I/O，忽略切换开销。</p>
      </div>
    </section>
    <section class="more-labs" aria-labelledby="public-demos-title">
      <header><h2 id="public-demos-title">再试两个实验</h2><span>操作系统 · 免登录体验</span></header>
      <nav aria-label="其他免登录实验">
        <RouterLink v-for="demo in alternatives" :key="demo.slug" :to="'/try/'+demo.slug" class="more-lab">
          <svg viewBox="0 0 108 85" fill="none" aria-hidden="true" color="#485279">
            <defs>
              <marker :id="arrowId + demo.slug" markerUnits="userSpaceOnUse" markerWidth="13" markerHeight="14"
                refX="11" refY="7" orient="auto">
                <path d="M1 1 11 7 1 13Z" fill="currentColor" stroke="currentColor" stroke-linejoin="round"/>
              </marker>
            </defs>
            <g v-if="demo.slug === 'process-states'" stroke="currentColor" stroke-width="2.6">
              <!-- Each tip stops 19 units from its target centre, clear of the 14-unit radius. -->
              <g :marker-end="'url(#' + arrowId + demo.slug + ')'">
                <path d="M18 65 42.6 32.2"/>
                <path d="M54 17 78.6 49.8"/>
                <path d="M90 65H37"/>
              </g>
              <circle cx="54" cy="17" r="14" fill="var(--cpu-b)"/>
              <circle cx="18" cy="65" r="14" fill="var(--cpu-a)"/>
              <circle cx="90" cy="65" r="14" fill="var(--cpu-c)"/>
            </g>
            <g v-else stroke="currentColor" stroke-width="2.4" stroke-linejoin="round">
              <path d="M35 43.5H52L68 26.5" :marker-end="'url(#' + arrowId + demo.slug + ')'"/>
              <path d="M9 10h26v64H9zM73 3h26v78H73z" fill="#fff"/>
              <path d="M9 33h26v21H9z" fill="var(--cpu-a)"/><path d="M73 18h26v17H73z" fill="var(--cpu-b)"/>
              <path d="M73 50h26m-26 15h26" />
            </g>
          </svg>
          <div><small>{{ demo.topic }} · 约 {{ demo.minutes }} 分钟</small><h3>{{ demo.title }}</h3><p>{{ demo.takeaway }}</p></div>
          <span aria-hidden="true">↗</span>
        </RouterLink>
      </nav>
    </section>
    <section class="learn-more">
      <div>
        <p class="chapter-line">从熟悉的场景开始</p>
        <h2>一台电脑，<br />怎样同时做几件事？</h2>
        <p>在下方选择一件事，看看操作系统在忙什么。进入课程后，可以读讲解、动手推演，再独立做一道题。</p>
        <RouterLink to="/learn" class="cpu-primary">进入学习台 <span aria-hidden="true">→</span></RouterLink>
      </div>
      <SystemIllustration />
    </section>
  </main>
</template>

<style scoped>
.cpu-home { width: min(calc(100% - 80px), 1200px); margin: 0 auto; padding: 0; }
.cpu-home :is(h1,h2,h3,p) { margin: 0; }
.cpu-lead {
  display: grid;
  grid-template-columns: minmax(0, .83fr) minmax(0, 1.17fr);
  gap: clamp(34px, 4.3vw, 76px);
  align-items: center;
  padding: clamp(34px, 4vw, 70px) 0 clamp(36px, 4.5vw, 76px);
}
.lead-text { padding: 0 0 30px 1%; }
.chapter-line { display: flex; align-items: center; gap: 11px; font-size: 15px; line-height: 1.4; letter-spacing: .025em; font-weight: 600; color: var(--accent); }
.chapter-line > span:nth-child(2) { color: #9aa4c3; }
.cpu-glyph { display: flex; align-items: end; gap: 2px; }
.cpu-glyph i { width: 6px; height: 15px; background: var(--accent); border-radius: 2px; }
.cpu-glyph i:nth-child(2) { height: 21px; background: #748cf4; }
.cpu-glyph i:nth-child(3) { height: 10px; background: #a2b2fc; }
.cpu-home .lead-text h1 {
  margin-top: 28px;
  color: #192039;
  font-size: clamp(42px, 4.55vw, 68px);
  line-height: 1.27;
  letter-spacing: -.045em;
  font-weight: 830;
  text-wrap: nowrap;
}
.lead-text h1 em { font-style: normal; color: var(--accent); position: relative; letter-spacing: -.055em; }
.lead-text h1 em svg { width: 105%; position: absolute; bottom: -.055em; left: 0; stroke-dasharray: 150; animation: mark .7s ease-out; }
@keyframes mark { from { stroke-dashoffset: 150; } }
.cpu-home .opening { margin: 30px 0 34px; font-size: clamp(17px,1.4vw,20px); color: #50576b; line-height: 1.9; }
.opening strong { color: var(--ink); }
.lead-actions { display: flex; align-items: center; gap: 22px; }
.lead-actions > span, .more-labs header span, .cpu-home .lead-note { font-size: 14px; color: var(--muted); }
.cpu-home .lead-note { margin-top: 20px; }
.cpu-home .cpu-primary {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 20px;
  min-height: 56px;
  padding: 0 23px;
  border-radius: 13px;
  background: var(--accent);
  color: white;
  font-size: 17px;
  font-weight: 650;
  text-decoration: none;
  box-shadow: 0 3px 0 #203da9, 0 9px 22px -9px #2f4ed18c;
}
.cpu-primary svg { width: 21px; height: 21px; transition: transform .2s; }
.cpu-home .cpu-primary:hover { background: #213fc2; transform: translateY(-2px); }
.cpu-home .cpu-primary:hover svg { transform: translateX(3px); }
.instrument { min-width: 0; }
.cpu-home .assumptions { margin: 13px 0 0; text-align: center; font-size: 13px; line-height: 1.6; color: var(--muted); }
.more-labs { border-top: 1px solid var(--line); padding: 32px 0 0; }
.more-labs header { display: flex; justify-content: space-between; align-items: center; }
.cpu-home .more-labs h2 { font-size: 25px; font-weight: 725; }
.more-labs nav, .learn-more { display: grid; grid-template-columns: repeat(2,minmax(0,1fr)); gap: 28px; }
.more-lab {
  display: grid; grid-template-columns: 94px 1fr auto; align-items: center;
  gap: 24px; border: 1px solid var(--cpu-line); background: var(--panel);
  border-radius: 18px; margin-top: 18px; padding: 24px;
  text-decoration: none; color: var(--ink);
}
.more-lab:hover { border-color: #a9b7ef; box-shadow: 0 8px 26px -16px #1b2b6440; transform: translateY(-2px); }
.more-lab > span { font-size: 20px; font-weight: 600; color: var(--accent); }
.more-lab small { font-size: 13px; color: var(--muted); }
.more-lab svg { width: 100%; }
.more-lab h3 { margin: 4px 0; font-size: 20px; }
.more-lab p { font-size: 14px; line-height: 1.65; color: var(--muted); }
.learn-more { align-items: center; margin: 40px 0; }
.learn-more h2 { margin: 18px 0; font-size: clamp(30px,3.2vw,44px); }
.learn-more p:not(.chapter-line) { max-width: 27em; line-height: 1.85; color: var(--muted); margin-bottom: 22px; }
@media(max-width: 1100px) {
  .cpu-lead { gap: 22px; }
  .lead-actions { gap: 15px; }
  .more-lab { grid-template-columns: 62px 1fr auto; gap: 16px; padding: 20px; }
}
@media(max-width: 920px) {
  .cpu-home { width: calc(100% - 56px); }
  .cpu-lead { gap: 18px; grid-template-columns: minmax(0,.79fr) minmax(0,1.21fr); }
  .cpu-home .lead-text h1 { font-size: 4.6vw; }
  .wide-only, .lead-actions > span { display: none; }
  .more-labs nav { grid-template-columns: 1fr; gap: 0; }
  .learn-more { grid-template-columns: 1fr; }
}
@media(max-width: 740px) {
  .cpu-home { width: min(calc(100% - 32px), 560px); }
  .cpu-lead { grid-template-columns: 1fr; padding: 24px 0 25px; gap: 22px; }
  .cpu-home .lead-text { padding: 0 2px; }
  .chapter-line { font-size: 13px; gap: 8px; }
  .cpu-home .lead-text h1 { margin-top: 13px; font-size: clamp(34px, 10vw, 47px); line-height: 1.25; }
  .cpu-home .opening { font-size: 16px; line-height: 1.65; margin: 12px 0 16px; max-width: 23em; }
  .cpu-home .lead-note { display: none; }
  .lead-actions > span { display: inline; font-size: 13px; }
  .cpu-home .cpu-primary { min-height: 45px; border-radius: 10px; padding: 0 17px; font-size: 15px; gap: 14px; }
  .cpu-home .assumptions { font-size: 12px; margin-top: 10px; }
  .more-labs { padding-top: 21px; }
  .cpu-home .more-labs h2 { font-size: 21px; }
  .more-labs header span { font-size: 12px; }
  .more-lab { padding: 16px 12px; gap: 10px; grid-template-columns: 52px 1fr auto; margin-top: 12px; }
  .more-lab h3 { font-size: 17px; }
  .more-lab p { font-size: 13px; }
}
@media(max-width: 355px) {
  .cpu-home { width: calc(100% - 24px); }
  .cpu-lead { padding-top: 16px; gap: 16px; }
  .cpu-home .opening { font-size: 15px; }
  .lead-actions { gap: 11px; }
  .lead-actions > span { font-size: 12px; }
  .more-lab > span { display: none; }
  .more-lab { grid-template-columns: 44px 1fr; }
}
</style>
