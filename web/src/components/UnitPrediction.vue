<script setup lang="ts">
import { computed, ref, watch } from "vue";
import type { UnitLesson } from "../a2/a2Schema";
import { processTransition, stateLabels } from "../learningDemos";
import ProcessConceptVisual from "./ProcessConceptVisual.vue";
import ProcessThreadWorkbench from "./ProcessThreadWorkbench.vue";

const props = defineProps<{ lesson: UnitLesson }>();
const workbench = ref<InstanceType<typeof ProcessThreadWorkbench>>();
const experiment = ref(0);
const prediction = computed(() => props.lesson.guided_predictions[experiment.value]);
const stateChange = computed(() => {
  const demo = prediction.value?.demo;
  if (demo?.engine !== "process-states") return null;
  const { initial, event, cpuFree } = demo.input;
  return { from: initial, to: processTransition(initial, event, cpuFree) };
});
const choice = ref("");
const feedback = ref("");
const busy = ref(false);

function start(index: number) {
  experiment.value = index;
  choice.value = feedback.value = "";
  busy.value = false;
  workbench.value?.reset();
}
watch(() => props.lesson, () => start(0));
async function predict() {
  const item = prediction.value;
  if (!item || !choice.value || busy.value || feedback.value) return;
  const { demo } = item;
  let result: string;
  if (demo.engine === "process-states") {
    const { from: initial, to: actual } = stateChange.value!;
    result = `${actual === choice.value ? "判断正确" : "再看一步"} · ${stateLabels[initial]} → ${stateLabels[actual]}。`;
  } else if (demo.engine === "predict-choice") {
    const correct = item.options.find(option => option.id === demo.correct_option_id);
    result = demo.correct_option_id === choice.value ? "判断正确。" : `再看一步 · ${correct?.label}。`;
  } else {
    busy.value = true;
    const played = await workbench.value?.play(demo.input);
    busy.value = false;
    if (!played || item !== prediction.value) return;
    result = demo.correct_option_id === choice.value ? "预测相符。" : "对照平面图再看一次。";
  }
  feedback.value = result + (item.feedback_by_option[choice.value] ?? "");
}
</script>

<template>
  <template v-if="prediction">
    <ProcessConceptVisual v-if="lesson.kp === 'KP-02-041' && stateChange" mode="KP-02-041"
      :active-state="stateChange.from" :transition="feedback ? stateChange : null" />
    <div class="prediction">
      <strong>先猜一猜 · {{ experiment + 1 }} / {{ lesson.guided_predictions.length }}</strong>
      <p>{{ prediction.prompt }}</p>
      <button v-for="option in prediction.options" :key="option.id" type="button" :aria-pressed="choice === option.id"
        :disabled="busy || !!feedback" @click="choice = option.id">{{ option.label }}</button>
      <button v-if="!feedback" class="go" type="button" :disabled="busy || !choice" @click="predict">锁定预测，看看结果</button>
      <template v-else>
        <p role="status">{{ feedback }}</p>
        <button class="go" v-if="experiment + 1 < lesson.guided_predictions.length" type="button" @click="start(experiment + 1)">下一个实验 →</button>
        <button v-else type="button" @click="start(0)">再做一次实验</button>
      </template>
    </div>
    <ProcessThreadWorkbench v-if="prediction.demo.engine === 'process-thread'" class="lesson-workbench" ref="workbench" />
  </template>
</template>

<style scoped>
.prediction p { margin:12px 0; color:#1e233b }
.prediction,.lesson-workbench {
  background:#fff; border:1px solid #dfe3f0; border-radius:18px; color:#1e233b;
  padding:clamp(14px,3vw,26px); margin:20px 0;
}
.lesson-workbench :deep(.shared) { background:#e6ebfe; color:#1e233b }
.lesson-workbench :deep([data-thread][aria-pressed=false]),
.lesson-workbench :deep(.controls > button) { color:#1e233b }
.prediction strong { color:#2845ce }
.prediction button { display:block; width:100%; min-height:44px; margin-top:8px; border:1px solid #b1bfeb; border-radius:10px; color:#1e233b; background:#f7f9ff; font:inherit; text-align:left; padding:8px 12px; cursor:pointer; white-space:normal }
.prediction button[aria-pressed=true],button.go { color:white; background:#2845ce }
button.go { text-align:center }
.prediction button:disabled { opacity:1; cursor:default }
.prediction button.go:disabled { color:#555d75; background:#f1f2f8; border-color:#d5d8eb }
</style>
