<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { schedule, schedulingCases } from "../../learningDemos";
import { atTick, atTime, explainTick, type CpuMode } from "../../scheduleLens";
import CpuExperiment from "./CpuExperiment.vue";
import CpuTimeline from "./CpuTimeline.vue";

const scenario = ref(0);
const mode = ref<CpuMode>("SJF");
const prediction = ref("");
const revealed = ref(false);
const step = ref(0);
const current = computed(() => schedulingCases[scenario.value]!);
const trace = computed(() => schedule(current.value.jobs, mode.value === "SRTF"));
const answer = computed(() => atTime(trace.value, current.value.probe)!.id);
const active = computed(() => trace.value[step.value - 1]!);
const why = (t: number) => explainTick(atTick(current.value.jobs, trace.value, t), trace.value, t, mode.value);
const outcome = ref<HTMLElement>();
const picker = ref<HTMLFieldSetElement>();
const completeTitle = ref<HTMLElement>();

function reset() {
  prediction.value = "";
  revealed.value = false;
  step.value = 0;
}
function check() {
  if (!prediction.value || revealed.value) return;
  step.value = 1;
  revealed.value = true;
}
watch([scenario, mode], reset);
watch(step, n => {
  if (n === trace.value.length) completeTitle.value?.focus({ preventScroll: true });
}, { flush: "post" });
watch(revealed, value => {
  if (value) outcome.value?.focus({ preventScroll: true });
  else if (document.activeElement === document.body) picker.value?.querySelector("input")?.focus({ preventScroll: true });
}, { flush: "post" });
</script>

<template>
  <section class="prediction-lab demo-lab" aria-labelledby="lab-title">
    <div class="lab-input">
      <h2 id="lab-title">选一组任务</h2>
      <label class="case-picker">
        <span>选择情境</span>
        <select v-model.number="scenario">
          <option v-for="(item,i) in schedulingCases" :key="i" :value="i">{{ i+1 }} · {{ item.title }}</option>
        </select>
      </label>
      <table class="cpu-job-data">
        <thead><tr><th>任务</th><th>到达时刻</th><th>CPU 需求</th></tr></thead>
        <tbody>
          <tr v-for="job in current.jobs" :key="job.id" :data-job="job.id">
            <th scope="row"><b>{{ job.id }}</b></th><td>{{ job.arrival }}</td>
            <td><strong>{{ job.duration }}</strong>
              <svg width="85" height="12" viewBox="0 0 82 12" aria-hidden="true">
                <rect v-for="n in 7" :key="n" :x="(n-1)*12" y="0" width="9" height="12" rx="2" :class="{filled:n<=job.duration}"/>
              </svg>
            </td>
          </tr>
        </tbody>
      </table>
      <p class="lab-small">时间单位相同。单 CPU，运行时长已知，无 I/O，忽略切换开销。</p>
    </div>
    <div class="lab-focus">
      <fieldset class="rule-pick">
        <legend>调度规则</legend>
        <label v-for="rule in (['SJF','SRTF'] as const)" :key="rule">
          <input v-model="mode" type="radio" name="schedule-mode" :value="rule" />
          <span>{{ rule === 'SJF' ? 'SJF · 非抢占' : 'SRTF · 可抢占' }}</span>
        </label>
      </fieldset>
      <p class="lab-hint">{{ mode==='SJF' ? '一旦开始，就做完这段 CPU 工作。空闲时，先选已到达的短任务。' : '有任务到达时，比较剩余时间。只有新任务更短，才会抢占。' }}同长时先到者优先。</p>
      <form class="predict-form" @submit.prevent="check">
        <fieldset ref="picker" :disabled="revealed">
          <legend><strong>{{ current.probe }}</strong>时刻处理完到达事件后，谁在运行？</legend>
          <div class="demo-options">
            <label v-for="job in current.jobs" :key="job.id" :data-job="job.id">
              <input v-model="prediction" type="radio" name="prediction" :value="job.id" />
              <span>{{ job.id }}</span>
            </label>
          </div>
        </fieldset>
        <button v-if="!revealed" type="submit" class="verify" :disabled="!prediction">验证我的预测</button>
        <button v-else type="button" class="retry" @click="reset">再试一次</button>
      </form>
      <div v-if="revealed" ref="outcome" tabindex="-1" class="prediction-result" role="status" :class="{miss:prediction !== answer}">
        <strong>{{ prediction === answer ? '预测正确。' : '这里值得再想一下。' }}{{ current.probe }} 时刻运行的是 {{ answer }}。</strong>
        <p>{{ why(current.probe) }}</p>
        <p v-if="prediction !== answer && current.jobs.find(j => j.id===prediction)!.arrival > current.probe">你选的 {{ prediction }} 还没到达，暂时不能参与选择。</p>
      </div>
      <div v-if="revealed && step < trace.length" class="partial-run">
        <div><b>第 {{ step }} 段 · {{ active.id }} 从 {{ active.start }} 到 {{ active.end }}</b><span>{{ step }} / {{ trace.length }}</span></div>
        <CpuTimeline :tracks="[{ mode, trace:trace.slice(0,step) }]" :mode="mode" :end="trace.at(-1)!.end" />
        <p v-if="active.start !== current.probe" aria-live="polite">{{ why(active.start) }}</p>
        <div>
          <button class="verify" type="button" @click="step++">继续一步</button>
          <button class="retry" type="button" @click="step=trace.length">展开完整时间线</button>
        </div>
      </div>
      <div v-if="revealed && step === trace.length" class="complete-run">
        <h3 ref="completeTitle" tabindex="-1">完整时间线</h3>
        <p class="lab-small">拖动指针查看每个时刻的决定。下方可以切换规则，对照同一批任务。</p>
        <CpuExperiment :jobs="current.jobs" :probe="current.probe" :initial-mode="mode" />
      </div>
    </div>
  </section>
</template>

<style scoped>
.prediction-lab.demo-lab {
  display: grid; grid-template-columns: minmax(290px,.84fr) minmax(0,1.16fr); gap: 5%;
  align-items: start; padding: 0; background: none; border: 0; line-height: 1.65;
}
.lab-input { padding-top: 5px; }
.prediction-lab .lab-input h2 { margin: 0 0 16px; font-size: 22px; }
.case-picker > span, .rule-pick legend { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path:inset(50%); }
.case-picker select {
  display: block; width: 100%; min-height: 48px; font: 540 15px/1.5 var(--ui-font);
  color: var(--ink); background: var(--panel); border: 1px solid #949aaf;
  padding: 9px 30px 9px 10px; border-radius: 10px; text-overflow: ellipsis;
}
.cpu-job-data { width: 100%; border-collapse: collapse; margin: 16px 0; color: var(--ink); font-variant-numeric: tabular-nums; }
.cpu-job-data th, .cpu-job-data td { text-align: left; border: none; border-bottom: 1px solid var(--cpu-line); padding: 10px 0 10px 6px; }
.cpu-job-data thead th, .lab-small { font-size: 14px; font-weight: 450; color: var(--muted); }
.cpu-job-data td, .cpu-job-data strong { font-size: 16px; font-weight: 600; }
.cpu-job-data th b { display: inline-block; min-width: 30px; text-align:center; line-height: 30px; background: var(--task); border-radius: 6px; }
.cpu-job-data td svg { margin-left: 12px; }
.cpu-job-data svg rect { fill:#ececf2; }
.cpu-job-data svg .filled { fill: var(--task); }
.lab-focus {
  container-type: inline-size;
  min-width: 0; padding: clamp(20px,2vw,32px);
  border: 1px solid var(--cpu-line); border-radius: 22px;
  box-shadow: 0 14px 44px -26px #28326038; background: var(--panel);
}
.lab-focus fieldset { border: none; padding: 0; margin: 0; min-width: 0; }
.lab-focus .rule-pick { display: grid; grid-template-columns: 1fr 1fr; background: #f0f1f6; padding: 4px; gap: 4px; border-radius: 12px; }
.rule-pick label, .demo-options label { position: relative; min-width: 0; cursor: pointer; }
.rule-pick input, .demo-options input { position: absolute; opacity: 0; inset: 0; margin: 0; width: 100%; height: 100%; cursor: inherit; }
.rule-pick label span, .demo-options label span {
  display: grid; place-items: center; min-height: 46px; font-size: 15px; font-weight: 600;
  border-radius: 9px; border: 1px solid transparent; transition: background-color .17s ease;
}
.rule-pick label :checked + span { color: white; background: var(--accent); }
.prediction-lab label input:focus-visible + span { outline: 3px solid var(--accent); outline-offset: 3px; }
.lab-focus .lab-hint { margin: 14px 0 18px; font-size: 15px; color: #43495d; line-height: 1.8; }
.predict-form { border-top: 1px solid var(--cpu-line); padding-top: 20px; }
.predict-form legend { font-weight: 680; font-size: clamp(17px,3.6cqi,20px); padding: 0; }
.predict-form legend strong { margin-right: .25em; color: var(--accent); }
.predict-form .demo-options { display: grid; grid-template-columns: repeat(3,1fr); gap: 12px; margin: 14px 0; }
.demo-options label span { border-color: #a8afc1; color: var(--ink); font-weight: 710; font-size: 18px; }
.demo-options label :checked + span { background: var(--task); border-color: var(--ink); box-shadow: inset 0 0 0 1px var(--ink); }
.prediction-lab .demo-options input:disabled { cursor: default; opacity: 0; }
.demo-options label:hover input:enabled + span { border-color: var(--accent); }
.lab-focus .verify, .lab-focus .retry { min-height: 46px; padding: 9px 18px; border: 1px solid var(--accent); border-radius: 10px; font: 620 15px var(--ui-font); }
.predict-form .verify { width: 100%; }
.lab-focus .verify:disabled { background: #edf0f7; color: var(--muted); border: 1px solid var(--cpu-line); }
.lab-focus .retry { background: transparent; color: var(--accent); border: none; padding: 5px 0; }
.prediction-result { background: #eef5db; color: #28472f; border-radius: 12px; padding: 14px 16px; font-size: 15px; }
.prediction-result.miss { background: #fff1e8; color: #81402a; }
.prediction-result p { margin: 4px 0 0; }
.complete-run, .partial-run { margin-top: 22px; }
.partial-run > div:not(.cpu-gantt) { display: flex; align-items: center; justify-content: space-between; gap: 12px; font-size: 14px; }
.partial-run p, .complete-run p { margin: 10px 0 14px; font-size: 14px; }
.complete-run h3 { margin: 0; font-size: 19px; }
.complete-run :deep(.cpu-case) { box-shadow: none; border-radius: 12px; padding: 0; border: none; }
@container (max-width:340px) {
  .rule-pick label span { font-size: 13px; }
  .lab-focus .verify, .lab-focus .retry { font-size: 13px; }
}
@media(max-width:850px) {
  .prediction-lab.demo-lab { grid-template-columns: minmax(0,1fr); gap: 16px; }
  .prediction-lab .lab-input h2 { display: none; }
  .lab-focus { padding: 14px; border-radius: 16px; }
  .case-picker select { min-height: 44px; font-size: 14px; padding-right: 16px; }
  .cpu-job-data { margin: 8px 0; }
  .cpu-job-data th, .cpu-job-data td { padding-block: 5px; }
  .lab-small { margin: 8px 0 0; font-size: 13px; }
  .lab-focus .lab-hint { margin: 10px 0; font-size: 14px; }
  .predict-form { padding-top: 12px; }
  .predict-form .demo-options { margin: 10px 0; }
}
</style>
