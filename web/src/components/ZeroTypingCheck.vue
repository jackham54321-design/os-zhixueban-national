<script setup lang="ts">
import { computed, nextTick, ref, watch } from "vue";
import { resolveBoardExpected, type CheckResult, type HelpRequestPayload, type UnitCheckConfig } from "../a2/a2Schema";

const props = defineProps<{
  check: UnitCheckConfig;
  canRequestHelp?: boolean;
  helpBusy?: boolean;
  helpNotice?: string;
  revealExplanationKey?: number;
}>();
const emit = defineEmits<{ "request-help": [payload: HelpRequestPayload]; result: [summary: CheckResult<string>] }>();
const root = ref<HTMLElement>();
const index = ref(0);
const scenario = computed(() => props.check.scenarios[index.value]);
const hasNext = computed(() => !!props.check.scenarios[index.value + 1]);
const board = computed(() => scenario.value.board);
const groups = computed(() => [...new Set(board.value?.cells.map(c => c.group))]);
const picked = ref<string[]>([]);
const locked = ref(false);
const started = ref(false);
const answers = ref<boolean[]>([]);
const current = computed(() => scenario.value.verdicts[answers.value.length]);
const cause = ref<number>();
const confident = ref<boolean>();
const note = ref("");
const submitted = ref(false);
const revealed = ref(false);
const noticeVisible = ref(false);
const expected = computed(() => board.value ? resolveBoardExpected(board.value) : []);
const matches = (id: string) => picked.value.includes(id) === expected.value.includes(id);
const mismatch = computed(() => board.value?.cells.find(c => !matches(c.id)));
const wrongVerdict = computed(() => scenario.value.verdicts.findIndex((v, i) => answers.value[i] !== v.holds));
const chosen = computed(() => cause.value === undefined ? undefined : scenario.value.cause.options[cause.value]);
const correct = computed(() => !mismatch.value && wrongVerdict.value === -1 && chosen.value?.causal === true);
const mark = (value: boolean) => value ? "成立" : "不成立";
function labels(ids: string[]) {
  return board.value?.cells.filter(c => ids.includes(c.id)).map(c => c.label) ?? [];
}
function toggle(id: string) {
  if (locked.value) return;
  picked.value = picked.value.includes(id) ? picked.value.filter(item => item !== id) : [...picked.value, id];
}
function answer(value: boolean, event: MouseEvent) {
  if (event.detail > 1 || !current.value) return;
  answers.value.push(value);
}
function submit() {
  if (submitted.value || current.value || !chosen.value || confident.value === undefined) return;
  submitted.value = true;
  revealed.value = !correct.value && !confident.value;
  emit("result", { kp: props.check.kp, scenarioId: scenario.value.id, correct: correct.value, confident: confident.value });
}
function forceRevealLocal() {
  if (submitted.value && !correct.value) revealed.value = true;
}
defineExpose({ forceRevealLocal });
watch(() => props.revealExplanationKey, forceRevealLocal);
async function begin(next: number, focus = true) {
  index.value = next;
  locked.value = started.value = submitted.value = revealed.value = noticeVisible.value = false;
  note.value = "";
  picked.value = [];
  answers.value = [];
  cause.value = confident.value = undefined;
  if (!focus) return;
  await nextTick();
  root.value?.focus({ preventScroll: true });
  root.value?.scrollIntoView?.({ block: "start" });
}
watch(() => props.check, () => begin(0, false));

// For a correct board, add the student's actual conflicting pick. Never pass a
// verdict key, the right alternative, a note, or any explanation to the tutor.
function requestHelp() {
  if (!props.canRequestHelp || props.helpBusy || !submitted.value || correct.value) return;
  const item = scenario.value.verdicts[wrongVerdict.value];
  const pickedLabels = labels(picked.value);
  const actualLabels = labels(expected.value);
  if (!mismatch.value) {
    if (item) pickedLabels.push(`“${item.text}”${mark(answers.value[wrongVerdict.value])}`);
    else if (chosen.value) pickedLabels.push(chosen.value.text);
  }
  const keys = board.value?.cellMisconception;
  const conflicts = board.value?.cells.filter(c => !matches(c.id) && keys?.[c.id]);
  const cell = conflicts?.find(c => picked.value.includes(c.id)) ?? conflicts?.[0];
  const key = (cell && keys?.[cell.id]) ?? item?.misconception ?? chosen.value?.misconception;
  const belief = (key && props.check.misconceptions[key]?.belief) || pickedLabels.join("、") || "未选中任何项";
  noticeVisible.value = true;
  emit("request-help", { lessonTitle: props.check.lessonTitle, prompt: scenario.value.prompt, pickedLabels, actualLabels, belief });
}
</script>

<template>
  <section ref="root" class="zt-check" :key="scenario.id" tabindex="-1" aria-label="本节自测练习">
    <strong class="kicker">本节自测练习 · 不计入正式成绩</strong>
    <h4><slot name="number" /> {{ scenario.title }}</h4>
    <p class="zt-prompt">{{ scenario.prompt }}</p>
    <div v-if="board" class="board">
      <p class="zt-instruction">{{ board.instruction }}</p>
      <div v-for="group in groups" :key="group" role="group" :aria-label="group">
        <strong>{{ group }}</strong>
        <div class="actions">
          <button v-for="cell in board.cells.filter(c => c.group === group)" :key="cell.id" type="button"
            :data-cell="cell.id" :title="cell.gloss" :disabled="locked" :aria-pressed="picked.includes(cell.id)"
            :class="locked ? (matches(cell.id) ? 'match' : 'miss') : ''" @click="toggle(cell.id)">
            {{ cell.label }}
            <small v-if="locked">{{ matches(cell.id) ? '✓' : '✕' }} 预测{{ picked.includes(cell.id) ? '选' : '不选' }} · 实际{{ expected.includes(cell.id) ? '选' : '不选' }}</small>
          </button>
        </div>
      </div>
      <button v-if="!locked" type="button" class="primary" @click="locked = true">锁定预测</button>
      <p v-else role="status">我的预测：{{ labels(picked).join('、') || '未选中任何项' }}；模拟结果：{{ labels(expected).join('、') || '无变化' }}。</p>
    </div>
    <template v-if="!board || locked">
      <button v-if="!started" type="button" class="primary" @click="started = true">我想好了，逐条判断</button>
      <div v-else-if="current" aria-live="polite">
        <p class="zt-verdict-stem">判断 {{ answers.length + 1 }} / {{ scenario.verdicts.length }} · {{ current.text }}</p>
        <div class="actions">
          <button v-for="value in [true, false]" :key="String(value)" type="button" @click="answer(value, $event)">{{ mark(value) }}</button>
        </div>
      </div>
      <template v-else-if="!submitted">
        <p class="zt-cause-stem">{{ scenario.cause.stem }}</p>
        <div class="options">
          <button v-for="(option, i) in scenario.cause.options" :key="i" type="button" :data-option="i"
            :aria-pressed="cause === i" @click="cause = i">{{ option.text }}</button>
        </div>
        <div class="actions" role="group" aria-label="把握程度">
          <button v-for="value in [true, false]" :key="String(value)" type="button"
            :aria-pressed="confident === value" @click="confident = value">{{ value ? '确定' : '不太确定' }}</button>
        </div>
        <details data-ui-transient>
          <summary>选填：写一句自己的理解（不填也能直接提交）</summary>
          <textarea v-model="note" aria-label="自己的理解" rows="2"></textarea>
        </details>
        <button class="primary" type="button" :disabled="cause === undefined || confident === undefined" @click="submit">提交自测</button>
      </template>
      <div v-else class="result" aria-live="polite">
        <strong v-if="correct">{{ confident ? '本节自测练习已掌握 · 不计入正式成绩'
          : hasNext ? '这次答对了。可以换一道变式，确认自己真的理解了。' : '这次答对了，可以从头再练一次巩固把握度。' }}</strong>
        <template v-else>
          <p v-if="mismatch">对照上面的预测和模拟结果，看看「{{ mismatch.label }}」这一项。</p>
          <p v-else-if="wrongVerdict >= 0">你判断“{{ scenario.verdicts[wrongVerdict].text }}”{{ mark(answers[wrongVerdict]) }}，与情景不符。</p>
          <p v-else>你选的“{{ chosen?.text }}”成立，但不能解释这个结果。</p>
          <div class="actions">
            <button v-if="canRequestHelp" type="button" :disabled="helpBusy" @click="requestHelp">问助教（AI 语境纠偏）</button>
            <button v-if="!revealed" type="button" @click="forceRevealLocal">看本地解析</button>
          </div>
          <p v-if="noticeVisible && helpNotice" role="status" aria-live="polite">{{ helpNotice }}</p>
          <div v-if="revealed" data-local-explanation>
            <strong>本地解析</strong>
            <p v-for="(v, i) in scenario.verdicts" :key="i">{{ v.text }} 你选{{ mark(answers[i]) }}，实际{{ mark(v.holds) }}。{{ v.why }}</p>
            <p v-for="(option, i) in scenario.cause.options" :key="i">{{ i === cause ? '你的选择 · ' : '' }}{{ option.text }} {{ option.causal ? '这是直接原因。' : option.whyNot }}</p>
          </div>
        </template>
        <p v-if="note.trim()">我的理解 · {{ note }}</p>
        <template v-if="correct || revealed">
          <button v-if="hasNext" type="button" :disabled="helpBusy" @click="begin(index + 1)">换一道变式巩固</button>
          <button v-else type="button" :disabled="helpBusy" @click="begin(0)">从头再练一次</button>
        </template>
      </div>
    </template>
  </section>
</template>

<style scoped>
.zt-check { margin:20px 0; padding:clamp(14px,3vw,26px); background:#fff; border:1px solid #dfe3f0; border-radius:18px; overflow-wrap:anywhere }
.zt-check, .zt-check p, .zt-check .zt-prompt, .zt-check .zt-verdict-stem,
.zt-check .zt-instruction, .zt-check .zt-cause-stem {
  color:#1e233b; font-size:clamp(16px, 2vw, 18px); line-height:1.75;
}
.zt-check .zt-prompt, .zt-check .zt-verdict-stem, .zt-check .zt-cause-stem { font-weight:600 }
.kicker { color:#2845ce; font-size:15px }
h4 { display:flex; align-items:baseline; gap:10px; color:#1e233b; margin:10px 0; font-size:1.18em }
.actions,.options { display:flex; flex-wrap:wrap; gap:8px; margin:10px 0 16px }
.options { flex-direction:column }
.zt-check button { flex:1 1 auto; min-height:44px; padding:10px 14px; cursor:pointer; background:#fafbff; border:1px solid #acb9e2; border-radius:12px; font:inherit; color:#1e233b; white-space:normal }
.zt-check .board .actions { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)) }
.zt-check .actions :where([data-cell]) {
  min-width:0; min-height:48px; padding:10px 8px; font-weight:550; color:#1e233b;
  box-shadow:0 2px 0 #dce2f6; overflow-wrap:anywhere;
}
.zt-check .actions [data-cell]:enabled:hover { border-color:#2845ce }
.zt-check .actions [data-cell]:active:enabled { transform:translateY(1px); box-shadow:none }
.zt-check button[aria-pressed=true],.zt-check button.primary { background:#2845ce; color:white }
.zt-check button:disabled { cursor:default; opacity:1; color:#555d75; background:#f1f2f8; border-color:#d5d8eb }
.zt-check button.match,.zt-check button.miss { opacity:1; color:#126142; background:#eefbe5; border-color:#6da383 }
.zt-check button.miss { background:#fff0ed; color:#a12e29; border-color:#da807b }
small { display:block }
details { margin-block:16px }
summary { min-height:44px; align-content:center; cursor:pointer; font-size:.9em }
textarea { width:100%; box-sizing:border-box; font:inherit }
.result { margin-top:16px }
.result > button { margin-top:12px; display:block }
</style>
