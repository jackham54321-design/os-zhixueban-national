<script setup lang="ts">
import { computed, ref, watch } from "vue";
import type { ReaderCheckpointResponse } from "../readerCheckpointSession";
import type { CheckpointResult } from "../api";

const props = defineProps<{
  id: string;
  prompt: string;
  options: Array<{ key: string; text: string }>;
  answer: string;
  answerKey?: string | null;
  explanation?: string | null;
  analysis?: Record<string, string>;
  response?: ReaderCheckpointResponse;
  hints?: string[];
  remediation?: string | null;
  result?: CheckpointResult;
  saving?: boolean;
  saveError?: string;
  showBoundaryNote?: boolean;
}>();
const emit = defineEmits<{
  change: [response: ReaderCheckpointResponse];
  submit: [response: ReaderCheckpointResponse];
  retry: [];
}>();
const selected = ref("");
const reflection = ref("");
const submitted = ref(false);
const hintsUsed = ref(0);
const explanationViewed = ref(false);
const verifiedKey = computed(() => props.answerKey ?? (props.options.some(option => option.key === props.answer) ? props.answer : null));
const otherAnalysis = computed(() => Object.entries(props.analysis ?? {}).filter(([key]) => key !== selected.value));
const referenceAnswer = computed(() => {
  const option = props.options.find(item => item.key === props.answer);
  return option ? `${option.key}. ${option.text}` : props.answer;
});
const answerId = computed(() => `checkpoint-${props.id.replace(/[^\w-]/g, "-")}-answer`);
const canSubmit = computed(() => props.options.length ? !!selected.value : !!reflection.value.trim());
function snapshot(): ReaderCheckpointResponse {
  return { selected: selected.value, reflection: reflection.value, submitted: submitted.value,
    hintsUsed: hintsUsed.value, explanationViewed: explanationViewed.value };
}
function notify(): void {
  emit("change", snapshot());
}
function reset(): void {
  selected.value = "";
  reflection.value = "";
  submitted.value = false;
  explanationViewed.value = true;
  notify();
}
watch(() => [props.id, props.prompt, props.answer, JSON.stringify(props.options), props.response] as const, () => {
  const saved = props.response;
  selected.value = props.options.some((option) => option.key === saved?.selected) ? saved!.selected : "";
  reflection.value = typeof saved?.reflection === "string" ? saved.reflection.slice(0, 3000) : "";
  submitted.value = saved?.submitted === true && canSubmit.value;
  hintsUsed.value = saved?.hintsUsed ?? 0;
  explanationViewed.value = saved?.explanationViewed ?? false;
}, { immediate: true });
function submit(): void {
  if (canSubmit.value) {
    submitted.value = true;
    // Snapshot assistance before revealing this submission's explanation.
    emit("submit", snapshot());
    notify();
  }
}
function showHint(): void { hintsUsed.value += 1; notify(); }
</script>

<template>
  <form class="formative-checkpoint" data-testid="teaching-checkpoint" @submit.prevent="submit">
    <fieldset :disabled="submitted">
      <legend>{{ prompt }}</legend>
      <label v-for="option in options" :key="option.key" class="checkpoint-option" :class="{ 'is-selected': selected === option.key }">
        <input v-model="selected" type="radio" :name="answerId" :value="option.key" @change="notify" />
        <span><strong>{{ option.key }}.</strong> {{ option.text }}</span>
      </label>
      <label v-if="!options.length" class="checkpoint-reflection">
        先写下你的判断
        <textarea v-model="reflection" rows="3" maxlength="3000" @input="notify" />
      </label>
    </fieldset>
    <div v-if="hints?.length && !submitted" class="checkpoint-hints">
      <button v-if="hintsUsed < hints.length" type="button" @click="showHint">{{ hintsUsed ? '再给一个提示' : '需要一点提示' }}</button>
      <p v-for="hint in hints.slice(0, hintsUsed)" :key="hint">{{ hint }}</p>
    </div>
    <div class="checkpoint-actions">
      <button v-if="!submitted" type="submit" :disabled="!canSubmit" :aria-controls="answerId">提交判断，查看解析</button>
      <button v-else type="button" :disabled="saving" @click="reset">重新思考</button>
      <small v-if="showBoundaryNote !== false">随堂自测，不计入阶段成绩</small>
    </div>
    <section v-if="submitted" :id="answerId" class="checkpoint-feedback" aria-live="polite">
      <p v-if="options.length && verifiedKey" class="checkpoint-result">你的选择：{{ selected }} · {{ selected === verifiedKey ? "判断正确" : "一起检查推理" }}</p>
      <p v-else>请用参考答案核对自己的推理。</p>
      <p><strong>参考答案：{{ referenceAnswer }}</strong></p>
      <p v-if="explanation">{{ explanation }}</p>
      <p v-if="analysis?.[selected] && selected !== verifiedKey"><strong>这次混淆：</strong>{{ analysis[selected] }}</p>
      <p v-if="remediation && selected !== verifiedKey"><strong>接下来：</strong>{{ remediation }}</p>
      <p v-if="result" role="status">已保存到账号{{ result.independent ? ' · 未用页面提示答对' : '' }}{{ result.delayed_review_passed ? ' · 隔日复习通过' : '' }}</p>
      <p v-else-if="saving" role="status">正在保存到账号…</p>
      <div v-if="saveError" role="alert"><p>{{ saveError }}</p><button type="button" @click="emit('retry')">重试保存</button></div>
      <details v-if="otherAnalysis.length"><summary>其他选项怎么判断</summary><dl class="checkpoint-analysis">
        <div v-for="[key, text] in otherAnalysis" :key="key"><dt>{{ key }}</dt><dd>{{ text }}</dd></div>
      </dl></details>
    </section>
  </form>
</template>

<style scoped>
.formative-checkpoint { line-height: 1.75; }
fieldset { min-width: 0; margin: 0; padding: 0; border: 0; }
legend { width: 100%; margin-bottom: 1rem; font-weight: 650; }
.checkpoint-option { display: flex; align-items: baseline; gap: .75rem; margin: .55rem 0; padding: .8rem 1rem; border: 1px solid var(--cp-line, #bdc9c4); border-radius: .5rem; cursor: pointer; }
.checkpoint-option.is-selected { border-color: var(--cp-accent, #17644f); background: var(--cp-tint, #eaf6f0); }
input { accent-color: var(--cp-accent, #17644f); }
.checkpoint-actions { display: flex; flex-wrap: wrap; gap: .8rem; align-items: center; margin-top: 1rem; }
button { min-height: 44px; border: 1px solid var(--cp-accent, #17644f); border-radius: .4rem; background: var(--cp-accent, #17644f); color: var(--cp-on-accent, white); padding: .65rem 1rem; font: inherit; font-weight: 650; cursor: pointer; }
button:disabled { opacity: .5; cursor: not-allowed; }
input:focus-visible, button:focus-visible, textarea:focus-visible { outline: 3px solid var(--cp-accent, #17644f); outline-offset: 4px; }
.checkpoint-feedback { margin-top: 1.25rem; padding: 1rem; border-left: 3px solid var(--cp-accent, #17644f); background: var(--cp-tint, #eaf6f0); }
.checkpoint-feedback p { margin: .3rem 0 .8rem; }
.checkpoint-analysis { margin-bottom: 0; }
.checkpoint-analysis div { display: grid; grid-template-columns: 1.5rem 1fr; margin: .4rem 0; }
.checkpoint-analysis dt { font-weight: 700; }
.checkpoint-analysis dd { margin: 0; }
.checkpoint-reflection { display: grid; gap: .5rem; }
textarea { box-sizing: border-box; width: 100%; padding: .65rem; font: inherit; }
small { color: var(--cp-muted, #52615b); }
</style>
