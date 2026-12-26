<script setup lang="ts">
import { inject, ref } from "vue";
import { launchAgentMode, type AgentLaunchMode } from "../courseAgentContext";

const props = defineProps<{ courseId: string }>();
const launch = inject(launchAgentMode, null);
const unavailable = ref(false);
const launching = ref(false);
const modes = [
  { mode: "picture", title: "拍照批改手写作业", detail: "识图定位首个错步并出变式题", tag: "多模态 OCR",
    icon: "M3 8V4h4m10 0h4v4M3 16v4h4m10 0h4v-4M8 12a4 4 0 1 0 8 0 4 4 0 1 0-8 0" },
  { mode: "tools", title: "一起推演 · 程序验算", detail: "分页 / 银行家 / 页面置换逐步复算", tag: "确定性工具",
    icon: "M4 6h6M7 3v6m7-3h6M5 15l5 5m0-5-5 5m9-4h6m-6 4h6" },
  { mode: "coach", title: "预测陪练", detail: "先猜替换结果，再对照程序轨迹纠偏", tag: "苏格拉底",
    icon: "M20 11a8 8 0 1 1-7-7m3 8a4 4 0 1 1-4-4m0 4 9-9m-4 0v4h4" },
  { mode: "chat", title: "课程溯源答疑", detail: "结合本课资料作答，附可核查原文出处", tag: "RAG 溯源",
    icon: "M3 4h18v13H9l-6 4zM8 9h8m-8 4h5" },
  { mode: "memory", title: "学习记忆与规划", detail: "查看、纠正或随时遗忘偏好与复习提醒", tag: "可控记忆",
    icon: "M5 3h15v18H5zM3 8h4m-4 8h4m3-4 2 2 4-5" }
] as const;

async function start(mode: AgentLaunchMode) {
  if (!launch || launching.value) return;
  launching.value = true;
  unavailable.value = false;
  try {
    unavailable.value = !(mode === "picture"
      ? await launch(props.courseId, mode, { scan: true })
      : await launch(props.courseId, mode));
  } catch {
    unavailable.value = true;
  } finally {
    launching.value = false;
  }
}
</script>

<template>
  <section v-if="launch" class="agent-hub" data-agent-home-hub aria-labelledby="agent-hub-title">
    <p class="hub-label">OS 智学伴 · 可验证教学智能体</p>
    <h3 id="agent-hub-title">AI 助教工作台</h3>
    <p class="hub-lead">不只给结论，而是识图找首错、程序逐步验算、附上课程原文出处。选一个模式直接开始：</p>
    <div class="hub-modes" :aria-busy="launching">
      <button v-for="item in modes" :key="item.mode" type="button" :data-agent-hub-mode="item.mode"
        :disabled="launching" @click="start(item.mode)">
        <svg viewBox="0 0 24 24" width="23" height="23" aria-hidden="true" fill="none"
          stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
          <path :d="item.icon" />
        </svg>
        <small>{{ item.tag }}</small>
        <strong>{{ item.title }}</strong>
        <span>{{ item.detail }}</span>
      </button>
    </div>
    <p v-if="unavailable" role="status">助教当前正忙或处于受限状态，可稍后再试或点击右上角「问助教」。</p>
    <p class="hub-note">首次使用需本人确认知情同意；正式测评期间读图与验算工具自动锁定（HTTP 403），仅开放概念提示。</p>
  </section>
</template>

<style scoped>
.agent-hub {
  min-width: 0;
  margin-block: 18px 24px;
  padding: clamp(14px, 2vw, 26px);
  border: 1px solid var(--line);
  border-radius: 20px;
  color: var(--ink);
  background: var(--panel);
  container-type: inline-size;
}
.agent-hub p { margin: 0; line-height: 1.65; }
.agent-hub .hub-label { color: var(--accent); font-size: 13px; font-weight: 700; letter-spacing: .04em; }
#agent-hub-title { margin: 4px 0; font-size: clamp(23px, 2vw, 30px); line-height: 1.35; }
.agent-hub .hub-lead { color: #454b63; font-size: 15px; }
.hub-modes { display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: 10px; margin-block: 18px 12px; }
.hub-modes button {
  display: grid;
  grid-template-columns: auto 1fr;
  align-items: center;
  align-content: start;
  gap: 6px 10px;
  min-width: 0;
  min-height: 44px;
  padding: 15px 12px;
  text-align: left;
  font: inherit;
  line-height: 1.5;
  color: var(--ink);
  background: #f3f5ff;
  border: 1px solid #dbe0f6;
  border-radius: 13px;
  cursor: pointer;
}
.hub-modes button:first-child { background: var(--accent); color: #fff; border-color: var(--accent); }
.hub-modes button:is(:hover, :focus-visible):enabled { outline: 2px solid var(--accent); outline-offset: 2px; }
.hub-modes svg, .hub-modes small { color: var(--accent); }
.hub-modes small { font-size: 12px; font-weight: 650; justify-self: end; }
.hub-modes strong, .hub-modes span { grid-column: 1 / -1; }
.hub-modes strong { margin-top: 6px; font-size: 16px; text-wrap: balance; }
.hub-modes span { color: #4a516a; font-size: 13px; }
.hub-modes button:first-child :is(svg, span) { color: inherit; }
.hub-modes button:first-child small { color: #e0f680; }
.agent-hub .hub-note { font-size: 13px; color: var(--muted); }
.agent-hub [role=status] { margin-bottom: 8px; font-size: 14px; color: var(--accent); }
@container (max-width: 888px) {
  .hub-modes { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .hub-modes button:last-child { grid-column: 1 / -1; }
}
@container (max-width: 365px) {
  .hub-modes { grid-template-columns: minmax(0, 1fr); gap: 8px; }
  .hub-modes button { grid-template-columns: auto minmax(0, 1fr) auto; gap: 4px 8px; padding: 12px; }
  .hub-modes strong { grid-area: 1 / 2; margin: 0; font-size: 15px; }
  .hub-modes small { grid-area: 1 / 3; }
}
@container (max-width: 266px) {
  .hub-modes button { grid-template-columns: auto minmax(0, 1fr); }
  .hub-modes small { grid-area: 1 / 2; }
  .hub-modes strong { grid-area: 2 / 1 / 3 / -1; }
}
@media (max-width: 420px) {
  .hub-modes { grid-template-columns: minmax(0, 1fr); }
}
</style>
