<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { studyToolNames, type StudyToolResult } from "../studyTools";
import copy from "../data/studyToolCopy.json";
const props = defineProps<{ result: StudyToolResult; canAsk?: boolean }>();
const emit = defineEmits<{ ask: [step: number] }>();
const index = ref(0);
const showResult = ref(false);
const step = computed(() => props.result.steps[index.value]);
watch(() => props.result, () => { index.value = 0; showResult.value = false; });
const vector = (values: number[]) => `(${values.join(", ")})`;
</script>

<template>
  <section class="study-trace" aria-label="程序推演">
    <header><span class="trace-kicker">{{ studyToolNames[result.kind] }} · 程序推演</span><span>{{ index + 1 }} / {{ result.steps.length }}</span></header>
    <p v-if="result.status === 'needs_input'" role="status" class="trace-missing">{{ result.summary }}</p>
    <div class="trace-step" aria-live="polite" aria-atomic="true">
      <h3>{{ step?.title }}</h3><p>{{ step?.detail }}</p>
      <div v-if="step?.values?.frame !== undefined" class="address-parts" aria-label="页到页框，偏移不变"><div><small>页号</small><strong>{{ step.values.page }}</strong></div><span aria-hidden="true">→</span><div><small>页框号</small><strong>{{ step.values.frame }}</strong></div><p>偏移 {{ step.values.offset }} B 保持不变</p></div>
      <div v-else-if="step?.values?.page !== undefined" class="address-parts" aria-label="地址分解">
        <div><small>页号</small><strong>{{ step.values.page }}</strong></div><span aria-hidden="true">＋</span><div><small>页内偏移</small><strong>{{ step.values.offset }} B</strong></div>
      </div>
      <div v-if="step?.values?.frames" class="trace-frames" aria-label="本次访问后的页框">
        <div v-for="(page, slot) in step.values.frames" :key="slot" :class="{ current: page === step.values.reference }"><small>页框 {{ slot }}</small><strong>{{ page === null ? '空' : page }}</strong></div>
      </div>
      <table v-if="step?.values?.page_starts" class="trace-starts"><thead><tr><th>逻辑页号</th><th>页框号</th><th>物理起点（B）</th></tr></thead><tbody><tr v-for="row in step.values.page_starts" :key="row.page"><td>{{ row.page }}</td><td>{{ row.frame }}</td><td>{{ row.address }}</td></tr></tbody></table>
      <dl v-if="step?.values?.work_before" class="trace-vectors"><div><dt>完成前 Work</dt><dd>{{ vector(step.values.work_before) }}</dd></div><div><dt>完成后 Work</dt><dd>{{ vector(step.values.work_after ?? []) }}</dd></div></dl>
      <ul v-if="step?.rows" class="trace-needs"><li v-for="row in step.rows" :key="row.process"><strong>{{ row.process }}</strong><span>Need {{ vector(row.need) }}</span></li></ul>
    </div>
    <nav aria-label="推演步骤" class="trace-controls"><button type="button" :disabled="index === 0" @click="index--">上一步</button><button type="button" :disabled="index >= result.steps.length - 1" @click="index++">下一步 →</button></nav>
    <button v-if="canAsk" type="button" class="trace-ask" @click="emit('ask', index)">{{ copy.ask_step }}</button>
    <details class="trace-result" :open="showResult" @toggle="showResult = ($event.target as HTMLDetailsElement).open"><summary>查看结果和适用条件</summary><p><strong>{{ result.summary }}</strong></p><ul><li v-for="assumption in result.assumptions" :key="assumption">{{ assumption }}</li></ul><p>{{ copy.not_graded }}</p></details>
  </section>
</template>

<style scoped>
.study-trace{border:1px solid var(--control-line);border-radius:16px;padding:18px;background:var(--panel);min-width:0;color:var(--ink)}
.study-trace header{display:flex;justify-content:space-between;gap:12px;color:var(--muted);font-size:12px}.trace-kicker{font-weight:700;color:var(--accent)}
.trace-step{min-height:150px;padding:8px 0}.trace-step h3{font-size:19px;line-height:1.5;margin:10px 0}.trace-step p{font-size:15px;line-height:1.85;margin:8px 0;overflow-wrap:anywhere}
.trace-controls{display:flex;gap:8px;justify-content:space-between}.study-trace button{min-height:44px;border:1px solid var(--control-line);border-radius:9px;background:var(--panel);color:var(--ink);padding:8px 12px;font:600 13px/1.5 var(--ui-font);cursor:pointer}.study-trace button:disabled{opacity:.45;cursor:default}.study-trace button:focus-visible{outline:3px solid var(--accent);outline-offset:3px}
.trace-starts{width:100%;border-collapse:collapse;font-size:13px;font-variant-numeric:tabular-nums}.trace-starts th,.trace-starts td{text-align:left;border-bottom:1px solid var(--line);padding:8px 4px}
.trace-ask{width:100%;margin-top:12px;background:var(--lavender-soft)!important}.trace-result{margin-top:16px;border-top:1px solid var(--line);padding-top:12px;font-size:13px;line-height:1.8}.trace-result summary{cursor:pointer;font-weight:600;min-height:30px}.trace-result ul{padding-left:20px;color:var(--muted)}.trace-missing{padding:10px;background:var(--lime-soft);border-radius:8px;font-size:14px}
.address-parts,.trace-frames{display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin:18px 0}.address-parts div,.trace-frames div{display:grid;text-align:center;padding:10px 14px;border:1px solid var(--control-line);border-radius:10px;background:var(--lavender-soft);min-width:65px}.address-parts small,.trace-frames small{font-size:11px;color:var(--muted)}.address-parts strong,.trace-frames strong{font-size:20px;font-variant-numeric:tabular-nums}.trace-frames .current{background:var(--lime-soft);border-color:var(--ink)}.trace-needs{list-style:none;margin:12px 0;padding:0}.trace-needs li{display:flex;gap:16px;justify-content:space-between;border-bottom:1px solid var(--line);padding:6px 0;font-size:14px}.trace-vectors{font-size:13px}.trace-vectors div{display:flex;justify-content:space-between;gap:10px}.trace-vectors dd{margin:0;font-variant-numeric:tabular-nums}
</style>
