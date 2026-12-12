<script setup lang="ts">
import { computed, inject, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { schedule, type Job } from "../../learningDemos";
import { atTick, decisionTicks, explainTick, type CpuMode } from "../../scheduleLens";
import { motionEnabledKey } from "../../uiPreferences";
import CpuBoard from "./CpuBoard.vue";
import CpuTimeline from "./CpuTimeline.vue";
import "./cpu.css";

const props = defineProps<{
  jobs: Job[];
  probe: number;
  initialMode?: CpuMode;
  allowTrial?: boolean;
  lesson?: boolean;
}>();
const emit = defineEmits<{ trial: [duration: number | null]; inspect: [question: string] }>();
const motion = inject(motionEnabledKey, ref(true));
const root = ref<HTMLElement>();
const mode = ref<CpuMode>(props.initialMode ?? "SJF");
const time = ref(props.probe);
const paired = ref(false);
const playing = ref(false);
const durationB = ref<number | null>(null);
const originalB = computed(() => props.jobs.find(j => j.id === "B")!);
watch(durationB, value => emit("trial", value));
const jobs = computed(() => props.jobs.map(j => j.id === "B" && durationB.value !== null
  ? { ...j, duration: durationB.value } : j));
const tracks = computed(() => [
  { mode: "SJF" as const, trace: schedule(jobs.value, false) },
  { mode: "SRTF" as const, trace: schedule(jobs.value, true) }
]);
const ticks = computed(() => decisionTicks(jobs.value, ...tracks.value.map(t => t.trace)));
const end = computed(() => ticks.value.at(-1)!);
const trace = computed(() => tracks.value.find(track => track.mode === mode.value)!.trace);
const tasks = computed(() => atTick(jobs.value, trace.value, time.value));
const why = computed(() => explainTick(tasks.value, trace.value, time.value, mode.value));
const segment = computed(() => {
  const current = trace.value.findIndex(s => s.start <= time.value && time.value < s.end);
  return current < 0 ? trace.value.length - 1 : current;
});
const firstB = computed(() => tracks.value.map(row => row.trace.find(s => s.id === "B")!.start));
watch([time, mode, playing], ([t, rule, live]) => {
  if (!props.lesson) return;
  if (live || t === end.value) return emit("inspect","");
  const inputs = jobs.value.map(j => j.id + "(" + j.arrival + "," + j.duration + ")").join("、");
  emit("inspect", "单 CPU，无 I/O，忽略切换开销。" + inputs + "，括号里是到达时刻与 CPU 需求。按 "
    + rule + " 调度，请解释时刻 " + t + " 的就绪任务、剩余时间和运行选择。");
}, { immediate:true });
const tickMs = 1100;
let timer: ReturnType<typeof setInterval> | undefined;
let observer: IntersectionObserver | undefined;

function stop() {
  if (timer !== undefined) clearInterval(timer);
  timer = undefined;
  playing.value = false;
}
function seek(value: number) {
  stop();
  time.value = Math.min(end.value, Math.max(0, value));
}
function changeRule(next: CpuMode) {
  stop();
  mode.value = next;
}
function play() {
  if (!motion.value || playing.value) return stop();
  if (time.value >= end.value) time.value = 0;
  playing.value = true;
  timer = setInterval(() => {
    time.value++;
    if (time.value >= end.value) stop();
  }, tickMs);
}
function changeB(duration: number | null) {
  durationB.value = duration === originalB.value.duration ? null : duration;
  mode.value = "SRTF";
  seek(props.probe);
}
function reset() {
  durationB.value = null;
  mode.value = props.initialMode ?? "SJF";
  seek(props.probe);
}
function pauseIfHidden() { if (document.hidden) stop(); }
watch(motion, enabled => { if (!enabled) stop(); }, { flush: "sync" });
watch(() => props.jobs, reset);
onMounted(() => {
  document.addEventListener("visibilitychange", pauseIfHidden);
  if (typeof IntersectionObserver !== "undefined" && root.value) {
    observer = new IntersectionObserver(entries => {
      if (!entries[0]?.isIntersecting) stop();
    });
    observer.observe(root.value);
  }
});
onBeforeUnmount(() => {
  stop();
  observer?.disconnect();
  document.removeEventListener("visibilitychange", pauseIfHidden);
});
</script>

<template>
  <section ref="root" class="cpu-case cpu-palette" aria-label="CPU 调度实验，比较 SJF 和 SRTF">
    <header class="cpu-case-head">
      <div class="cpu-rule" role="group" aria-label="选择调度规则">
        <button type="button" :aria-pressed="mode === 'SJF'" @click="changeRule('SJF')">不抢占</button>
        <button type="button" :aria-pressed="mode === 'SRTF'" @click="changeRule('SRTF')">允许抢占</button>
      </div>
      <button type="button" class="cpu-reset" @click="reset" title="恢复原例与观察时刻">
        <svg aria-hidden="true" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" stroke-width="1.9">
          <path d="M4 5v6h6M4 11a8 8 0 1 1 2 7"/>
        </svg>重置
      </button>
    </header>
    <CpuBoard :tasks="tasks" :time="time" :playing="playing" />
    <div class="cpu-clock">
      <span class="time-tag">时刻 <b>{{ String(time).padStart(2,"0") }}</b><span> / {{ end }}</span></span>
      <button class="pair-switch" type="button" :aria-pressed="paired" @click="paired=!paired">{{ paired ? '单轨' : '双轨对比' }}</button>
      <div class="clock-controls">
        <button type="button" aria-label="上一个关键时刻" title="上一个关键时刻" :disabled="!time"
          @click="seek(ticks.filter(n => n < time).at(-1) ?? 0)">
          <svg viewBox="0 0 20 20" aria-hidden="true"><path d="M5 4v12m10-12-8 6 8 6Z" /></svg>
        </button>
        <button v-if="motion" class="clock-play" type="button" :aria-label="playing ? '暂停推演' : time===end ? '从头播放' : '播放推演'"
          :title="playing ? '暂停推演' : time===end ? '从头播放' : '播放推演'" @click="play">
          <svg viewBox="0 0 20 20" aria-hidden="true">
            <path v-if="playing" d="M6.5 4v12m7-12v12" stroke-width="3.5" />
            <path v-else d="M6 4l10 6-10 6Z" fill="currentColor" />
          </svg>
        </button>
        <button type="button" aria-label="下一个关键时刻" title="下一个关键时刻" :disabled="time===end"
          @click="seek(ticks.find(n => n > time) ?? end)">
          <svg viewBox="0 0 20 20" aria-hidden="true"><path d="M15 4v12M5 4l8 6-8 6Z" /></svg>
        </button>
      </div>
    </div>
    <CpuTimeline :tracks="tracks" :mode="mode" :end="end" :time="time" :compare="paired" :markers="ticks"
      :sweep-ms="playing ? tickMs : 0" @seek="seek" />
    <div class="cpu-reason" :aria-live="playing ? 'off' : 'polite'" aria-atomic="true">
      <strong>{{ mode }}</strong>
      <span v-if="lesson && time === trace[segment]?.start" :key="'step'+segment">
        <slot name="step" :mode="mode" :index="segment" />
      </span>
      <span v-else :key="mode+time+why">{{ why }}</span>
    </div>
    <div v-if="lesson" class="cpu-step-pick">
      <nav aria-label="逐段回看">
        <button type="button" aria-label="上一步" :disabled="!segment" @click="seek(trace[segment-1]!.start)">←</button>
        <button v-for="(s,i) in trace" :key="s.start" type="button" :aria-pressed="segment===i"
          :aria-label="'步骤'+(i+1)+'：'+s.id+'，'+s.start+'至'+s.end" @click="seek(s.start)">{{ i+1 }}</button>
        <button type="button" aria-label="下一步" :disabled="segment===trace.length-1" @click="seek(trace[segment+1]!.start)">→</button>
      </nav>
    </div>
    <details v-if="allowTrial" class="cpu-trial" @toggle="stop">
      <summary><span>{{ durationB === null ? '只改 B 的运行时长' : '试算中 · B 需 ' + durationB }}</span>
        <svg width="20" height="20" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true"><path d="M4 10h12M10 4v12" /></svg>
      </summary>
      <div class="trial-options" role="group" aria-label="B 的运行时长">
        <button v-for="n in [3,4,5,6]" :key="n" type="button"
          :aria-pressed="n === (durationB ?? originalB.duration)" @click="changeB(n)">{{ n }}{{ n===originalB.duration ? ' · 原例' : '' }}</button>
      </div>
      <p>时刻 {{ probe }}，A 还剩 5。试试 B 也需要 5 时，会不会抢占？</p>
      <p>B 首次运行的时刻　<b>SJF {{ firstB[0] }}</b>　<b>SRTF {{ firstB[1] }}</b></p>
    </details>
  </section>
</template>

<style scoped>
.cpu-case {
  min-width: 0;
  container-type: inline-size;
  isolation: isolate;
  padding: 17px clamp(18px, 2vw, 26px) 12px;
  border: 1px solid #d9dce5;
  border-radius: 24px;
  color: var(--ink);
  background: var(--panel);
  box-shadow: 0 3px 4px #121b3807, 0 18px 50px -26px #17285844;
}
.cpu-case-head, .cpu-clock, .cpu-rule, .cpu-case button, .clock-controls, .cpu-trial summary {
  display: flex; align-items: center;
}
.cpu-case-head, .cpu-clock, .cpu-trial summary { justify-content: space-between; }
.cpu-case-head { margin-bottom: 14px; }
.cpu-case button {
  justify-content: center; gap: 6px;
  padding: 0 12px; margin: 0; min-height: 44px;
  font: 560 14px/1.25 var(--ui-font); border: 0; background: none; color: var(--muted); box-shadow: none;
}
.cpu-case button:not(:disabled):hover { color: var(--accent); background: var(--tint); }
.cpu-case .cpu-rule { padding: 3px; gap: 2px; background: #f0f1f6; border-radius: 12px; }
.cpu-rule button { min-width: 100px; border-radius: 9px; }
.cpu-case button[aria-pressed=true]:not(.pair-switch) {
  color: #fff;
  background: var(--accent);
  box-shadow: 0 2px 3px #1c35812b;
}
.cpu-case .cpu-reset { padding: 0 4px; font-size: 13px; }
.cpu-reset svg { transition: transform .35s ease; }
.cpu-reset:hover svg { transform: rotate(-65deg); }
.cpu-clock { padding-top: 10px; gap: 6px; }
.time-tag { font-size: 13px; font-weight: 600; display: flex; gap: 8px; align-items: baseline; }
.time-tag b { font: 720 21px/1.25 ui-monospace, Menlo, monospace; color: var(--accent); }
.time-tag span { font-size: 13px; color: var(--muted); font-variant-numeric: tabular-nums; }
.clock-controls { gap: 3px; }
.clock-controls button { padding: 0; width: 44px; border-radius: 50%; color: var(--ink); }
.clock-controls button:disabled { background: transparent; border: 0; color: #9fa4b3; }
.clock-controls .clock-play { color: var(--panel); background: var(--ink); }
.clock-controls button.clock-play:hover { color: var(--panel); background: var(--accent); }
.clock-controls svg { width: 18px; height: 18px; stroke: currentColor; stroke-width: 1.8; stroke-linejoin: round; stroke-linecap: round; fill: none; }
.cpu-case .pair-switch { display: none; }
.cpu-clock + :deep(.cpu-gantt) { margin-top: 10px; }
.cpu-reason {
  display: grid; grid-template-columns: auto 1fr; gap: 12px;
  padding: 13px 15px; margin-top: 12px;
  border-radius: 10px; color: #293357;
  background: var(--tint); font-size: 15px; line-height: 1.65;
}
.cpu-reason strong { color: var(--accent); }
.cpu-reason span { animation: explain .23s ease-out; }
@keyframes explain { from { transform: translateY(3px); opacity: .5; } }
.cpu-trial { margin: 5px 0 0; }
.cpu-trial summary { cursor: pointer; list-style: none; min-height: 44px; padding: 0 2px; font-size: 14px; color: var(--accent); font-weight: 600; }
.cpu-trial summary::-webkit-details-marker { display: none; }
.cpu-trial[open] summary svg { transform: rotate(45deg); }
.trial-options { display: grid; grid-template-columns: 1fr 1.3fr 1fr 1fr; gap: 6px; }
.trial-options button { background: #f3f4fa; color: var(--ink); }
.cpu-trial p { margin: 8px 0; color: var(--muted); font-size: 14px; line-height: 1.65; }
.cpu-trial b { color: var(--ink); font-variant-numeric: tabular-nums; }
.cpu-step-pick nav { display: flex; margin: 12px 0; gap: 4px; justify-content: center; }
.cpu-step-pick nav button { flex: 1 1 0; max-width: 52px; min-width: 28px; padding: 0; }
@media(max-width: 660px) {
  .cpu-case { border-radius: 18px; padding: 10px 13px 5px; }
}
@container (max-width: 450px) {
  .cpu-case-head { margin-bottom: 9px; }
  .cpu-rule button { min-width: 0; padding: 0 13px; }
  .cpu-case .pair-switch { display: flex; color: var(--accent); font-size: 12px; min-width: 56px; padding: 0 3px; }
  .cpu-reason { padding: 10px; gap: 8px; font-size: 14px; line-height: 1.6; min-height: 65px; }
  .cpu-clock { padding-top: 6px; }
  .clock-controls { gap: 0; }
  .cpu-trial p { font-size: 13px; }
  .cpu-clock + :deep(.cpu-gantt) { margin-top: 9px; }
  .cpu-trial { margin-top: 1px; }
}
@container (max-width: 321px) {
  .time-tag { gap: 3px; font-size: 12px; }
  .time-tag span { display: none; }
  .time-tag b { font-size: 18px; }
  .cpu-case .trial-options button { padding: 0 3px; font-size: 13px; }
  .cpu-rule button { font-size: 13px; padding: 0 10px; }
  .cpu-case .cpu-reset { font-size: 12px; padding: 0; }
  .cpu-clock { gap: 0; }
}
</style>
