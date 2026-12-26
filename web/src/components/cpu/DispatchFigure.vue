<script setup lang="ts">
import { computed, ref } from "vue";
import CpuTimeline from "./CpuTimeline.vue";
import "./cpu.css";

const emit = defineEmits<{ inspect: [question: string] }>();

// Compact transcription of DIA-BEGIN-FULL-016. Keep the other lessons out
// of the browser bundle. A contract test matches each interval to ch03.json.
const jobs = [
  { id:"A", arrival:0, duration:3 },
  { id:"B", arrival:1, duration:6 },
  { id:"C", arrival:2, duration:4 },
  { id:"D", arrival:3, duration:2 }
];
const tracks = [
  { mode:"FCFS", order:"ABCD" },
  { mode:"SJF", order:"ADCB" },
  { mode:"HRRN", order:"ABDC" }
].map(({ mode, order }) => {
  let time = 0;
  const trace = [...order].map(id => {
    const start = time;
    time += jobs.find(j => j.id === id)!.duration;
    return { id, start, end: time };
  });
  return { mode, trace };
});
const selected = ref(jobs[3]!);
const waits = computed(() => tracks.map(row => {
  const start = row.trace.find(s => s.id === selected.value.id)!.start;
  return { mode:row.mode, start, wait:start-selected.value.arrival };
}));
function inspect(job: typeof jobs[number]) {
  selected.value = job;
  const inputs = jobs.map(j => j.id + "(" + j.arrival + "," + j.duration + ")").join("、");
  emit("inspect", "单 CPU、非抢占，" + inputs + "，括号里是到达时刻和服务时间（ms）。请用图中作业 "
    + job.id + " 说明 FCFS、SJF 和 HRRN 分别怎样确定它的开始时刻和等待时间。");
}
</script>

<template>
  <div class="cpu-figure cpu-palette" aria-label="按作业对比等待时间" role="group">
    <header><strong>同一批作业，三种顺序</strong><span>单位 ms</span></header>
    <div class="dispatch-select" role="group" aria-label="选一个作业">
      <button v-for="job in jobs" :key="job.id" :data-job="job.id" type="button"
        :aria-pressed="selected.id === job.id" @click="inspect(job)">
        <b>{{ job.id }}</b><span>{{ job.arrival }} 到达</span>
      </button>
    </div>
    <CpuTimeline :tracks="tracks" :focus-job="selected.id" :end="15" compare />
    <section class="waits" aria-live="polite" :data-job="selected.id">
      <div><b>{{ selected.id }}</b> 等了多久？<small>开始时刻 − 到达时刻</small></div>
      <dl :key="selected.id">
        <div v-for="item in waits" :key="item.mode">
          <dt>{{ item.mode }}</dt>
          <dd>{{ item.start }} − {{ selected.arrival }} = <strong>{{ item.wait }}</strong></dd>
        </div>
      </dl>
    </section>
  </div>
</template>

<style scoped>
.cpu-figure {
  container-type: inline-size;
  padding: clamp(12px, 3vw, 24px);
  color: #192039;
  border: 1px solid var(--cpu-line);
  border-radius: 17px;
  background: #fff;
  text-align: left;
  line-height: 1.4;
  font-size: 15px;
  font-variant-numeric: tabular-nums;
}
.cpu-figure header, .waits > div { display: flex; gap: 8px; align-items: center; }
.cpu-figure header { justify-content: space-between; margin-bottom: 18px; }
.cpu-figure header strong { font-size: 18px; }
.cpu-figure header span, .waits small { color: var(--muted); font-size: 13px; }
.dispatch-select { display: grid; grid-template-columns: repeat(4,1fr); gap: 8px; }
.cpu-figure .dispatch-select button {
  padding: 7px 0; min-height: 46px;
  border-radius: 10px; color: var(--ink);
  display: flex; align-items: center; justify-content: center; gap: 8px;
  background: white; border: 1px solid #acb3c6; box-shadow: none;
  font-size: 14px; font-weight: 480;
}
.cpu-figure .dispatch-select button[aria-pressed=true] { border-color: #273660; box-shadow: inset 0 0 0 1px #273660; }
.cpu-figure .dispatch-select button:hover { background: #f2f4fb; }
.cpu-figure b { background: var(--task); color: #192039; padding: 3px 0; font-size: 15px; width: 28px; text-align: center; border-radius: 6px; }
.cpu-figure :deep(.cpu-gantt) { margin: 20px 0; }
.waits { background: #f6f7fb; border-radius: 10px; padding: 14px; margin: 0; }
.waits > div { font-size: 15px; font-weight: 650; }
.waits small { font-weight: 450; margin-left: auto; }
.waits dl { display: grid; grid-template-columns: repeat(3,minmax(0,1fr)); gap: 5px; margin: 12px 0 0; animation: settle .22s ease-out; }
@keyframes settle { from { opacity:.6; transform: translateY(3px); } }
.waits dt { margin: 0; color: var(--muted); font-size: 13px; }
.waits dd { font-size: 16px; margin: 2px 0 0; }
.waits dd strong { color: var(--accent); }
@container (max-width: 440px) {
  .dispatch-select { gap: 5px; }
  .cpu-figure header strong { font-size: 16px; }
  .cpu-figure .dispatch-select button { flex-direction: column; gap: 4px; font-size: 12px; }
  .cpu-figure b { font-size: 13px; }
  .waits { padding: 11px; }
  .waits > div { font-size: 13px; }
  .waits small { font-size: 12px; }
  .waits dd { font-size: 13px; }
}
@container (max-width: 287px) {
  .waits dl { grid-template-columns: 1fr; }
  .waits dl > div { display: flex; justify-content: space-between; align-items: baseline; }
  .waits > div { flex-wrap: wrap; }
  .waits small { margin-left: 0; }
}
</style>
