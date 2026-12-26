<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { studioEnabled, useMotionMode } from "../motionStudio";
import type { ReaderCheckpointResponse } from "../readerCheckpointSession";
import type { CheckpointResult, NumericCheckpointField } from "../api";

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
  fields?: NumericCheckpointField[];
  labels?: Record<string, string>;
  remediationTargets?: Record<string, string>;
  givens?: {caption: string; headers: string[]; rows: string[][]};
}>();
const emit = defineEmits<{
  change: [response: ReaderCheckpointResponse];
  submit: [response: ReaderCheckpointResponse];
  retry: [];
  remediate: [fieldId: string];
}>();
const selected = ref("");
const reflection = ref("");
const submitted = ref(false);
const mode = useMotionMode();
const justSubmitted = ref(false);
watch([()=>props.id,()=>props.prompt,mode],()=>{ justSubmitted.value=false; });
const hintsUsed = ref(0);
const explanationViewed = ref(false);
const numericValues = ref<Record<string, string>>({});
const numeric = computed(() => !!props.fields?.length);
const text = (name: string, fallback: string) => props.labels?.[name] ?? fallback;
const inputId = (field: NumericCheckpointField) => `checkpoint-${props.id}-${field.id}`;
const displayPrompt = computed(() => numeric.value
  ? props.prompt.replace(/求：①/, "求：\n①").replace(/；([②③④])/g, "；\n$1") : props.prompt);
function completeInteger(value: string): boolean {
  const raw = value.trim();
  return /^[0-9]{1,13}$/.test(raw) && Number(raw) <= 1_000_000_000_000;
}
function completeField(field: NumericCheckpointField): boolean {
  let raw = (numericValues.value[field.id] ?? "").trim();
  if (field.kind === "integer") return completeInteger(raw);
  if (raw.startsWith("[") && raw.endsWith("]")) raw = raw.slice(1, -1).trim();
  const values = raw ? raw.split(/[,\s，、;；]+/) : [];
  return values.length === field.length && values.every(completeInteger);
}
function fieldIncorrect(field: NumericCheckpointField): boolean {
  return submitted.value && props.result?.correct === false
    && props.result.incorrect_fields?.includes(field.id) === true;
}
const verifiedKey = computed(() => props.answerKey ?? (props.options.some(option => option.key === props.answer) ? props.answer : null));
// Mirror only the verdict already displayed by this checkpoint. A draft,
// reflection, pending numeric result or failed save is never a new success.
const verdict = computed(() => {
  if (!studioEnabled || !submitted.value || props.saving || props.saveError) return null;
  if (numeric.value) return props.result?.correct ?? null;
  if (!verifiedKey.value || !props.options.some(option=>option.key===verifiedKey.value)) return null;
  const correct = selected.value === verifiedKey.value;
  if (props.result && (props.result.selected !== selected.value || props.result.correct !== correct)) return null;
  return correct;
});
const otherAnalysis = computed(() => Object.entries(props.analysis ?? {}).filter(([key]) => key !== selected.value));
const referenceAnswer = computed(() => {
  const option = props.options.find(item => item.key === props.answer);
  return option ? `${option.key}. ${option.text}` : props.answer;
});
const answerId = computed(() => `checkpoint-${props.id.replace(/[^\w-]/g, "-")}-answer`);
const canSubmit = computed(() => numeric.value
  ? props.fields!.every(completeField)
  : props.options.length ? !!selected.value : !!reflection.value.trim());
function snapshot(): ReaderCheckpointResponse {
  return { selected: selected.value,
    reflection: numeric.value ? JSON.stringify(numericValues.value) : reflection.value,
    submitted: submitted.value,
    hintsUsed: hintsUsed.value, explanationViewed: explanationViewed.value };
}
function notify(): void {
  emit("change", snapshot());
}
function reset(): void {
  justSubmitted.value = false;
  selected.value = "";
  if (!numeric.value) reflection.value = "";
  submitted.value = false;
  explanationViewed.value = true;
  notify();
}
watch(() => [props.id, props.prompt, props.answer, JSON.stringify(props.options), JSON.stringify(props.fields), props.response] as const, () => {
  const saved = props.response;
  selected.value = props.options.some((option) => option.key === saved?.selected) ? saved!.selected : "";
  reflection.value = typeof saved?.reflection === "string" ? saved.reflection.slice(0, 3000) : "";
  let values: Record<string, unknown> = {};
  if (numeric.value) {
    try {
      const candidate: unknown = JSON.parse(reflection.value);
      if (candidate && typeof candidate === "object" && !Array.isArray(candidate)) values = candidate as Record<string, unknown>;
    } catch { /* An empty or old prose draft is never evaluated as code. */ }
  }
  numericValues.value = Object.fromEntries((props.fields ?? []).map(field => {
    const value = values[field.id];
    return [field.id, typeof value === "string" || typeof value === "number" ? String(value)
      : Array.isArray(value) ? value.map(String).join(", ") : ""];
  }));
  submitted.value = saved?.submitted === true && canSubmit.value;
  hintsUsed.value = saved?.hintsUsed ?? 0;
  explanationViewed.value = saved?.explanationViewed ?? false;
}, { immediate: true });
function submit(): void {
  if (!submitted.value && !props.saving && canSubmit.value) {
    justSubmitted.value = mode.value === "immersive";
    submitted.value = true;
    // Snapshot assistance before revealing this submission's explanation.
    emit("submit", snapshot());
    notify();
  }
}
function showHint(): void { hintsUsed.value += 1; notify(); }
function showSolution(event: Event): void {
  if ((event.target as HTMLDetailsElement).open && !explanationViewed.value) {
    explanationViewed.value = true; notify();
  }
}
</script>

<template>
  <form class="formative-checkpoint" :class="{'numeric-checkpoint': numeric, 'live-feedback': studioEnabled && mode==='immersive'}" data-testid="teaching-checkpoint" @submit.prevent="submit">
    <fieldset :disabled="submitted">
      <legend>{{ displayPrompt }}</legend>
      <div v-if="numeric && givens" class="checkpoint-givens">
        <table><caption>{{ givens.caption }}</caption><thead><tr><th v-for="header in givens.headers" :key="header" scope="col">{{ header }}</th></tr></thead>
          <tbody><tr v-for="(row, index) in givens.rows" :key="index"><td v-for="(cell, column) in row" :key="column">{{ cell }}</td></tr></tbody></table>
      </div>
      <p v-if="numeric" class="checkpoint-format">{{ text('input_format', '按题目单位填写整数，多个起点可用逗号或空格分隔。') }}</p>
      <div v-if="numeric" class="checkpoint-numeric-fields">
        <div v-for="field in fields" :key="field.id" class="checkpoint-numeric-field"
          :class="{'field-incorrect': fieldIncorrect(field)}" :data-checkpoint-field="field.id">
          <label :for="inputId(field)">{{ field.label }}<span v-if="field.unit">（{{ field.unit }}）</span><small v-if="field.kind === 'integer_list'"> · {{ field.length }} 个</small></label>
          <input :id="inputId(field)" v-model="numericValues[field.id]" type="text"
            :inputmode="field.kind === 'integer' ? 'numeric' : 'text'" maxlength="200"
            :placeholder="field.placeholder" :aria-invalid="fieldIncorrect(field) || undefined"
            :aria-describedby="fieldIncorrect(field) ? `${inputId(field)}-feedback` : undefined"
            @input="notify" />
          <div v-if="fieldIncorrect(field)" :id="`${inputId(field)}-feedback`" class="numeric-field-feedback">
            <p>{{ field.error_feedback }}</p>
            <a v-if="remediationTargets?.[field.id]" :href="remediationTargets[field.id]" class="learning-link"
              @click="emit('remediate', field.id)">{{ text('remediate', '回看这一步') }} →</a>
          </div>
        </div>
      </div>
      <label v-for="option in options" :key="option.key" class="checkpoint-option" :class="{ 'is-selected': selected === option.key }">
        <input v-model="selected" type="radio" :name="answerId" :value="option.key" @change="notify" />
        <span><strong>{{ option.key }}.</strong> {{ option.text }}</span>
      </label>
      <label v-if="!numeric && !options.length" class="checkpoint-reflection">
        先写下你的判断
        <textarea v-model="reflection" rows="3" maxlength="3000" @input="notify" />
      </label>
    </fieldset>
    <div v-if="hints?.length && !submitted" class="checkpoint-hints">
      <button v-if="hintsUsed < hints.length" type="button" @click="showHint">{{ hintsUsed ? '再给一个提示' : '需要一点提示' }}</button>
      <p v-for="hint in hints.slice(0, hintsUsed)" :key="hint">{{ hint }}</p>
    </div>
    <div class="checkpoint-actions">
      <button v-if="!submitted" type="submit" :disabled="!canSubmit || saving" :aria-controls="answerId">{{ numeric ? text('submit', '提交答案') : '提交判断，查看解析' }}</button>
      <button v-else type="button" :disabled="saving" @click="reset">{{ numeric ? text('revise', '重新思考') : '重新思考' }}</button>
      <small v-if="showBoundaryNote !== false">随堂自测，不计入阶段成绩</small>
    </div>
    <section v-if="submitted" :id="answerId" class="checkpoint-feedback" aria-live="polite"
      :class="{'answer-ok':verdict===true,'answer-review':verdict===false,'new-verdict':studioEnabled && justSubmitted}">
      <svg v-if="verdict!==null" class="verdict-mark" width="32" height="32" viewBox="0 0 32 32" fill="none" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
        <g v-if="verdict" stroke-width="2.2" class="rays">
          <path stroke="#176ca0" d="M2 3l3 4m22 18 3 4M4 26l-3 2"/>
          <path stroke="#7955d6" d="M23 3l1-4M9 29l-1 4"/>
          <path stroke="#ce6709" d="M29 8l4-2M2 16h-4"/>
        </g>
        <circle cx="16" cy="16" r="12" :fill="verdict?'#dafa75':'#ffdebb'" stroke="#292e42" stroke-width="1.6"/>
        <path v-if="verdict" class="check" d="m10.5 16.5 3.6 3.6 7.5-8" stroke="#243327" stroke-width="2.5"/>
        <path v-else d="M10 11v5h5m-5 0a6 6 0 1 1 3 5.2" stroke="#45321d" stroke-width="2"/>
      </svg>
      <template v-if="numeric">
        <p v-if="result" class="checkpoint-result" role="status">{{ result.correct ? text('saved_correct', '这次全部答对了，已记录作答。') : text('saved_wrong', '这次还有答错的地方，已记录作答。') }}{{ result.independent ? ' · 未用页面提示答对' : '' }}</p>
        <p v-else-if="!saveError" role="status">{{ text('checking', '正在核对答案……') }}</p>
        <details v-if="result" class="numeric-solution" @toggle="showSolution">
          <summary>{{ text('show_solution', '查看完整讲解') }}</summary>
          <p><strong>{{ referenceAnswer }}</strong></p><p v-if="explanation">{{ explanation }}</p>
        </details>
      </template>
      <template v-else>
      <p v-if="options.length && verifiedKey" class="checkpoint-result">你的选择：{{ selected }} · {{ selected === verifiedKey ? "判断正确" : "一起检查推理" }}</p>
      <p v-else>请用参考答案核对自己的推理。</p>
      <p><strong>参考答案：{{ referenceAnswer }}</strong></p>
      <p v-if="explanation">{{ explanation }}</p>
      <p v-if="analysis?.[selected] && selected !== verifiedKey"><strong>这次混淆：</strong>{{ analysis[selected] }}</p>
      <p v-if="remediation && selected !== verifiedKey"><strong>接下来：</strong>{{ remediation }}</p>
      <p v-if="result" role="status">已保存到账号{{ result.independent ? ' · 未用页面提示答对' : '' }}{{ result.delayed_review_passed ? ' · 隔日复习通过' : '' }}</p>
      <p v-else-if="saving" role="status">正在保存到账号…</p>
      </template>
      <div v-if="saveError" role="alert"><p>{{ saveError }}</p><button type="button" @click="emit('retry')">重试保存</button></div>
      <details v-if="otherAnalysis.length"><summary>其他选项怎么判断</summary><dl class="checkpoint-analysis">
        <div v-for="[key, text] in otherAnalysis" :key="key"><dt>{{ key }}</dt><dd>{{ text }}</dd></div>
      </dl></details>
    </section>
  </form>
</template>

<style scoped>
.formative-checkpoint .checkpoint-feedback:is(.answer-ok,.answer-review){display:flow-root;border-radius:12px;padding:16px 18px;color:#24273a}
.formative-checkpoint .checkpoint-feedback.answer-ok{background:#eff9df;border-color:#51813d}
.formative-checkpoint .checkpoint-feedback.answer-review{background:#fff3e6;border-color:#cb743f}
.verdict-mark{float:left;margin:3px 10px 4px 0;overflow:visible}
.rays{opacity:0;transform-origin:center}
.checkpoint-feedback:is(.answer-ok,.answer-review) .checkpoint-result{font-weight:640;line-height:1.7}
@media(prefers-reduced-motion:no-preference){
  .live-feedback .checkpoint-option{transition:border-color .16s,background-color .16s,box-shadow .16s}
  .live-feedback fieldset:not(:disabled) .checkpoint-option.is-selected{box-shadow:inset 4px 0 #4561e5}
  .live-feedback .new-verdict .check{stroke-dasharray:20;animation:check-in .36s ease-out}
  .live-feedback .new-verdict .rays{animation:burst .72s ease-out both}
  .live-feedback .new-verdict .verdict-mark{animation:land .36s cubic-bezier(.2,.8,.42,1.4)}
  .live-feedback:has(.new-verdict) .numeric-field-feedback{animation:explain .23s ease-out}
  @keyframes check-in{from{stroke-dashoffset:20}}
  @keyframes burst{0%{opacity:0;transform:scale(.56)}40%{opacity:1}100%{opacity:0;transform:scale(1.55)}}
  @keyframes land{from{transform:scale(.65) rotate(-14deg)}}
  @keyframes explain{from{opacity:.65;transform:translateY(3px)}}
}
.formative-checkpoint { line-height: 1.75; }
fieldset { min-width: 0; margin: 0; padding: 0; border: 0; }
legend { width: 100%; margin-bottom: 1rem; font-weight: 650; }
.checkpoint-option { display: flex; align-items: baseline; gap: .75rem; margin: .55rem 0; padding: .8rem 1rem; border: 1px solid var(--cp-line, #bdc9c4); border-radius: .5rem; cursor: pointer; }
.checkpoint-option.is-selected { border-color: var(--cp-accent, #17644f); background: var(--cp-tint, #eaf6f0); }
input { accent-color: var(--cp-accent, #17644f); }
.checkpoint-format { margin: 0 0 1rem; font-size: .9rem; }
.numeric-checkpoint legend { white-space: pre-line; }
.checkpoint-givens { margin: 0 0 1rem; }
.checkpoint-givens table { border-collapse: collapse; min-width: min(100%, 18rem); }
.checkpoint-givens caption { text-align: left; font-size: .9rem; margin-bottom: .25rem; }
.checkpoint-givens th, .checkpoint-givens td { padding: .25rem 1rem; border: 1px solid var(--cp-line, #bdc9c4); text-align: center; }
.checkpoint-numeric-fields { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 1rem; }
.checkpoint-numeric-field { min-width: 0; }
.checkpoint-numeric-field:has(input[inputmode="text"]) { grid-column: 1 / -1; }
.checkpoint-numeric-field label { display: block; margin-bottom: .35rem; font-weight: 600; }
.checkpoint-numeric-field input { width: 100%; box-sizing: border-box; min-height: 44px; padding: .65rem; border: 1px solid var(--cp-line, #bdc9c4); border-radius: .4rem; background: white; color: inherit; font: inherit; }
.checkpoint-numeric-field input:disabled { opacity: 1; -webkit-text-fill-color: currentColor; background: var(--cp-tint, #f5f8f5); }
.field-incorrect input { border-color: #9b4931; }
.numeric-field-feedback p { margin: .35rem 0; }
.numeric-field-feedback { font-size: .9rem; }
.numeric-solution { margin: .75rem 0; }
.numeric-solution summary { cursor: pointer; font-weight: 600; }
.numeric-solution p { white-space: pre-line; }
@media (max-width: 600px) { .checkpoint-numeric-fields { grid-template-columns: minmax(0, 1fr); } }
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
