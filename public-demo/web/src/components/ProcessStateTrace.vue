<script setup lang="ts">
import { computed, ref } from "vue";
import { processTransition, stateLabels, type ProcessEvent, type ProcessState } from "../learningDemos";

const state = ref<ProcessState>("ready");
const cpuFree = ref(true);
const explanation = ref("A已经准备好，只差获得CPU执行机会。");
const events: Array<{ event: ProcessEvent; title: string; from: ProcessState; reason: string }> = [
  { event: "dispatch", title: "调度A运行", from: "ready", reason: "A被选中并获得CPU，从就绪变为运行。" },
  { event: "wait_io", title: "等待读取", from: "running", reason: "A需要的数据尚未读到，即使有CPU也不能继续这一步，转为阻塞。" },
  { event: "io_complete", title: "读取完成", from: "blocked", reason: "等待条件已经满足，A先回到就绪。即使CPU空闲，也要经过调度才能运行。" },
  { event: "slice_end", title: "时间片用完", from: "running", reason: "A仍能继续执行，只是让出了CPU，从运行变回就绪。" }
];
const cpuLabel = computed(() => state.value === "running" ? "CPU正在执行A" : cpuFree.value ? "CPU当前空闲" : "CPU正由其他进程使用");
function apply(event: ProcessEvent): void {
  const previous = state.value;
  state.value = processTransition(state.value, event, cpuFree.value);
  if (state.value === "running") cpuFree.value = false;
  else if (previous === "running") cpuFree.value = true;
  explanation.value = events.find(item => item.event === event)!.reason;
}
function reset(): void { state.value = "ready"; cpuFree.value = true; explanation.value = "A已经准备好，只差获得CPU执行机会。"; }
</script>

<template>
  <section class="process-state-trace" aria-label="进程A的三态推演">
    <h4>跟着A，读一次文件</h4>
    <div class="process-state-cards" aria-label="当前进程状态">
      <div v-for="value in (['ready', 'running', 'blocked'] as const)" :key="value" :class="{ active: state === value }" :aria-current="state === value ? 'step' : undefined">
        <span class="state-face" aria-hidden="true">{{ state === value ? '● ●' : '· ·' }}</span><strong>{{ stateLabels[value] }}</strong><small>{{ value === 'ready' ? '只差CPU' : value === 'running' ? '正在执行' : '还在等事件' }}</small>
      </div>
    </div>
    <label class="process-cpu"><input v-model="cpuFree" type="checkbox" :disabled="state === 'running'">{{ cpuLabel }}</label>
    <div class="process-events" role="group" aria-label="让一个事件发生">
      <button v-for="item in events" :key="item.event" type="button" :disabled="state !== item.from || (item.event === 'dispatch' && !cpuFree)" @click="apply(item.event)">{{ item.title }}</button>
    </div>
    <p class="process-reason" aria-live="polite" aria-atomic="true">{{ explanation }}</p>
    <button type="button" class="process-reset" @click="reset">重新推演</button>
  </section>
</template>

<style scoped>
/* file: lesson-09.css — replace Vue scoped CSS */
.process-state-trace,
.system-fusion .editorial-lab .process-state-trace{
  --ink:#243047;
  --blue:#2f4ed1;
  --teal:#087c67;
  --orange:#b35a13;
  --line:#cbd3df;
  color:var(--ink);
  background:#fffaf1;
  border:1.5px solid var(--line);
  border-radius:18px;
  padding:18px;
}
.process-state-trace *{box-sizing:border-box;min-width:0}
.process-state-trace h4{
  margin:0 0 17px;
  font-size:clamp(19px,3vw,23px);
  line-height:1.35;
}
.process-state-cards{
  display:grid;
  grid-template-columns:repeat(3,minmax(0,1fr));
  gap:9px;
}
.process-state-cards>div{
  --tone:#2f4ed1;
  --wash:#edf1ff;
  display:flex;
  flex-direction:column;
  align-items:center;
  justify-content:center;
  gap:8px;
  min-height:111px;
  padding:13px 4px;
  border:1.5px solid var(--line);
  border-radius:14px;
  background:white;
  text-align:center;
  transition:transform 230ms,border-color 230ms,
    background-color 230ms;
}
.process-state-cards>div:nth-child(2){
  --tone:#087c67;
  --wash:#e8f7f0;
}
.process-state-cards>div:nth-child(3){
  --tone:#b35a13;
  --wash:#fff0df;
}
.process-state-cards>.active{
  transform:translateY(-3px);
  border-color:var(--tone);
  background:var(--wash);
}
.process-state-cards strong{
  color:var(--tone);
  font-size:16px;
}
.process-state-cards small{
  font-size:12px;
  color:#526078;
}
.state-face{
  display:grid;
  place-items:center;
  min-width:42px;
  min-height:33px;
  padding-left:6px;
  border:1.5px solid var(--ink);
  border-radius:12px;
  background:var(--wash);
  font-size:12px;
  letter-spacing:6px;
  color:var(--ink);
}
.process-cpu{
  display:flex;
  align-items:center;
  gap:9px;
  margin:17px 0;
  padding:10px 12px;
  border:1px solid #cbd7ef;
  border-radius:10px;
  background:#f3f6ff;
  font-size:14px;
  font-weight:650;
}
.process-cpu input{
  flex-shrink:0;
  width:20px;
  height:20px;
  accent-color:var(--blue);
}
.process-events{
  display:flex;
  flex-wrap:wrap;
  gap:8px;
}
.process-state-trace button{
  min-height:44px;
  padding:9px 12px;
  border:1.5px solid var(--line);
  border-radius:10px;
  background:white;
  color:var(--ink);
  font:inherit;
  font-size:13px;
  font-weight:750;
  cursor:pointer;
  overflow-wrap:anywhere;
}
.process-state-trace button:focus-visible,
.process-cpu input:focus-visible{
  outline:3px solid #91a5ff;
  outline-offset:3px;
}
.process-state-trace button:disabled{
  opacity:.47;
  cursor:default;
}
.process-state-trace button:not(:disabled):active{
  background:#edf1ff;
}
.process-reason{
  min-height:76px;
  margin:14px 0 10px;
  padding:12px 14px;
  border-left:4px solid var(--blue);
  border-radius:0 10px 10px 0;
  background:#f1f4ff;
  color:var(--ink);
  line-height:1.65;
}
.process-reset{
  display:block;
  margin-left:auto;
}
@media(max-width:360px){
  .process-state-trace,
.system-fusion .editorial-lab .process-state-trace{padding:11px 7px}
  .process-state-cards{gap:5px}
  .process-state-cards>div{
    padding:10px 2px;
    gap:6px;
  }
  .process-state-cards strong{font-size:13px}
  .process-state-cards small{font-size:11px}
  .state-face{min-width:32px;min-height:29px}
  .process-events button{flex:1 1 95px}
}
[data-motion="off"] .process-state-trace *,
[data-motion="off"] .process-state-trace *::before,
[data-motion="off"] .process-state-trace *::after{
  transition:none!important;
  animation:none!important;
}
@media(prefers-reduced-motion:reduce){
  .process-state-trace *,
  .process-state-trace *::before,
  .process-state-trace *::after{
    transition:none!important;
    animation:none!important;
  }
}
</style>
