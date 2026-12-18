<script setup lang="ts">
import { nextTick, onBeforeUnmount, reactive, ref, watch } from "vue";
import { ApiError } from "../api";
import { agentSolveProblem } from "../courseAgentApi";
import type { AgentPage } from "../courseAgentContext";
import { readInteger, readVector, studyToolNames, type StudyProblem, type StudyToolResult } from "../studyTools";
import StudyToolTrace from "./StudyToolTrace.vue";
import copy from "../data/studyToolCopy.json";

const props = defineProps<{ accessToken: string; page: AgentPage; owner: string; disabled?: boolean }>();
const localCourse = import.meta.env.VITE_LOCAL_COURSE === "true";
const emit = defineEmits<{ ask: [problem: StudyProblem, message: string] }>();
const form = reactive({
  kind: "paging" as StudyProblem["kind"], address: "", pageSize: "", pageUnit: "KB" as "KB" | "B", pageCount: "",
  deriveSize: false, memorySize: "", memoryUnit: "KB" as "KB" | "B", memoryFrames: "",
  pages: [{ page: "", frame: "", present: true }],
  available: "", processes: [{ name: "P0", allocation: "", maximum: "" }, { name: "P1", allocation: "", maximum: "" }],
  requestEnabled: false, requestProcess: "P0", requestResources: "",
  algorithm: "FIFO" as "FIFO" | "LRU" | "OPT", frameCount: "", references: ""
});
const result = ref<StudyToolResult | null>(null), error = ref(""), busy = ref(false), storageWarning = ref(false);
const resultElement = ref<HTMLElement | null>(null);
let generation = 0;
let controller: AbortController | undefined;
const storageKey = () => `os-study-tool-draft:${encodeURIComponent(props.owner)}:${encodeURIComponent(props.page.course_id)}`;

function restore(): void {
  try {
    const raw = sessionStorage.getItem(storageKey());
    if (!raw || raw.length > 16000) return;
    const parsed = JSON.parse(raw);
    const saved = { deriveSize: false, memorySize: "", memoryUnit: "KB", memoryFrames: "", ...parsed };
    const shortText = (value: unknown) => typeof value === "string" && value.length <= 600;
    if (!saved || !["paging", "banker", "replacement"].includes(saved.kind)
      || !["B", "KB"].includes(saved.pageUnit) || !["B", "KB"].includes(saved.memoryUnit) || !["FIFO", "LRU", "OPT"].includes(saved.algorithm)
      || !["address", "pageSize", "pageCount", "available", "requestProcess", "requestResources", "frameCount", "references", "memorySize", "memoryFrames"].every(key => shortText(saved[key]))
      || typeof saved.deriveSize !== "boolean"
      || typeof saved.requestEnabled !== "boolean"
      || !Array.isArray(saved.pages) || !saved.pages.length || saved.pages.length > 64
      || !saved.pages.every((row: Record<string, unknown>) => row && shortText(row.page) && shortText(row.frame) && typeof row.present === "boolean")
      || !Array.isArray(saved.processes) || !saved.processes.length || saved.processes.length > 8
      || !saved.processes.every((row: Record<string, unknown>) => row && shortText(row.name) && shortText(row.allocation) && shortText(row.maximum))) return;
    for (const key of Object.keys(form) as (keyof typeof form)[]) Reflect.set(form, key, saved[key]);
  } catch { storageWarning.value = true; }
}
restore();
watch(form, () => {
  generation++; controller?.abort(); busy.value = false; result.value = null; error.value = "";
  try { sessionStorage.setItem(storageKey(), JSON.stringify(form)); storageWarning.value = false; }
  catch { storageWarning.value = true; }
}, { deep: true });
watch([() => JSON.stringify(props.page), () => props.disabled], () => {
  generation++; controller?.abort(); busy.value = false; result.value = null;
});
// A refreshed token does not change the verified owner/course. The parent hides
// the panel until authority is rechecked; only an in-flight request is stale.
watch(() => props.accessToken, () => { generation++; controller?.abort(); busy.value = false; });
onBeforeUnmount(() => { generation++; controller?.abort(); });

function problem(): StudyProblem {
  if (form.kind === "paging") return {
    kind: "paging", address: readInteger(form.address, "逻辑地址", 281474976710655),
    ...(form.deriveSize ? {
      page_size: null, memory_size: readInteger(form.memorySize, "物理内存容量", 1000000000),
      memory_unit: form.memoryUnit, frame_count: readInteger(form.memoryFrames, "物理页框数")
    } : { page_size: readInteger(form.pageSize, "页大小", 1048576) }), page_unit: form.pageUnit,
    page_count: form.pageCount.trim() ? readInteger(form.pageCount, "逻辑页数") : null,
    page_table: form.pages.map(row => ({ page: readInteger(row.page, "页号"), present: row.present,
      frame: row.present && row.frame.trim() ? readInteger(row.frame, "页框号") : null }))
  };
  if (form.kind === "replacement") return {
    kind: "replacement", algorithm: form.algorithm, frame_count: readInteger(form.frameCount, "页框数", 8),
    references: readVector(form.references, "页面访问序列", 64)
  };
  const available = readVector(form.available, "Available", 4);
  const processes = form.processes.map(row => {
    if (!/^[A-Za-z][A-Za-z0-9_]{0,11}$/.test(row.name)) throw new Error("进程名请使用 P0、P1 这样的字母和数字组合，且不要重复。");
    const allocation = readVector(row.allocation, `${row.name} 的 Allocation`, 4);
    const maximum = readVector(row.maximum, `${row.name} 的 Max`, 4);
    if (allocation.length !== available.length || maximum.length !== available.length) throw new Error("每组资源数的个数要和 Available 相同，列的顺序也要相同。");
    return { name: row.name, allocation, maximum };
  });
  return { kind: "banker", available, processes, request: form.requestEnabled
    ? { process: form.requestProcess, resources: readVector(form.requestResources, "申请资源数", 4) } : null };
}
async function run(): Promise<void> {
  if (busy.value || props.disabled) return;
  error.value = ""; result.value = null;
  let input: StudyProblem;
  try { input = problem(); } catch (failure) { error.value = (failure as Error).message; return; }
  const current = ++generation; busy.value = true; controller = new AbortController();
  try {
    const computed = await agentSolveProblem(props.accessToken, props.page, input, controller.signal);
    if (current === generation && !props.disabled) {
      result.value = computed;
      await nextTick();
      resultElement.value?.scrollIntoView?.({ block: "nearest" });
    }
  } catch (failure) {
    if (current !== generation) return;
    error.value = failure instanceof ApiError && failure.code === "global_qa_assessment_hints_only"
      ? "正式测评期间先独立作答。结束测评后，可以回来逐步核对。"
      : failure instanceof ApiError && failure.status === 422
      ? "这些条件还不能一起计算，请核对页大小、页表或资源表中的数值和行列。原输入已保留。"
      : "暂时无法读取推演。输入已保留，可以稍后重试。";
  } finally { if (current === generation) busy.value = false; }
}
function askStep(step: number): void {
  if (!result.value || props.disabled) return;
  const current = result.value;
  const selected = current.steps[step];
  emit("ask", current.input, `${studyToolNames[current.kind]}：我已确认本次题设，请解释第 ${step + 1} 步“${selected.title}”为什么这样做，先讲我需要理解的原理。`);
}
function example(): void {
  if (form.kind === "paging") Object.assign(form, { address: "7169", pageSize: "2", pageUnit: "KB", pageCount: "", deriveSize: false, pages: [{ page: "3", frame: "7", present: true }] });
  else if (form.kind === "replacement") Object.assign(form, { frameCount: "3", references: "1 2 3 1 4 2 5", algorithm: "FIFO" });
  else Object.assign(form, { available: "1", processes: [{ name: "P0", allocation: "1", maximum: "3" }, { name: "P1", allocation: "1", maximum: "2" }], requestEnabled: false, requestProcess: "P0", requestResources: "1" });
}
function loadProblem(input: StudyProblem): void {
  form.kind = input.kind;
  if (input.kind === "paging") Object.assign(form, {
    address: String(input.address), pageSize: input.page_size == null ? "" : String(input.page_size), pageUnit: input.page_unit,
    deriveSize: input.memory_size != null, memorySize: input.memory_size == null ? "" : String(input.memory_size),
    memoryUnit: input.memory_unit ?? "KB", memoryFrames: input.frame_count == null ? "" : String(input.frame_count),
    pageCount: input.page_count == null ? "" : String(input.page_count),
    pages: input.page_table.map(row => ({ page: String(row.page), frame: row.frame == null ? "" : String(row.frame), present: row.present !== false }))
  });
  else if (input.kind === "banker") Object.assign(form, {
    available: input.available.join(" "),
    processes: input.processes.map(row => ({ name: row.name, allocation: row.allocation.join(" "), maximum: row.maximum.join(" ") })),
    requestEnabled: Boolean(input.request), requestProcess: input.request?.process ?? input.processes[0]!.name,
    requestResources: input.request?.resources.join(" ") ?? ""
  });
  else Object.assign(form, { algorithm: input.algorithm, frameCount: String(input.frame_count), references: input.references.join(" ") });
}
defineExpose({ loadProblem });
</script>

<template>
  <section class="study-tools" aria-label="一起推演">
    <header class="tools-heading"><p>一起推演</p><h3>{{ copy.tools_title }}</h3><span>{{ copy.tools_intro }}</span></header>
    <label class="tool-kind">这次做什么<select v-model="form.kind" :disabled="disabled"><option v-for="(name, key) in studyToolNames" :key="key" :value="key">{{ name }}</option></select></label>
    <form @submit.prevent="run" class="tool-form">
      <fieldset :disabled="disabled"><legend>确认本次题设</legend>
        <template v-if="form.kind === 'paging'">
          <label>逻辑地址（B）<input v-model="form.address" inputmode="numeric" maxlength="15"></label>
          <label class="tool-checkbox"><input v-model="form.deriveSize" type="checkbox">题目给的是内存总容量和页框数</label>
          <div v-if="form.deriveSize" class="tool-pair"><label>物理内存容量<div class="size-input"><input v-model="form.memorySize" inputmode="numeric" maxlength="10"><select v-model="form.memoryUnit" aria-label="内存容量单位"><option>KB</option><option>B</option></select></div></label><label>物理页框数<input v-model="form.memoryFrames" inputmode="numeric" maxlength="7"></label></div>
          <label v-else>页大小<div class="size-input"><input v-model="form.pageSize" inputmode="numeric" maxlength="7"><select v-model="form.pageUnit" aria-label="页大小单位"><option>KB</option><option>B</option></select></div></label>
          <p class="tool-note">按字节编址。本校题设中，1 KB 按 1024 B 换算。</p>
          <div class="tool-table-wrap"><table><caption>题目给出的页表</caption><thead><tr><th>页号</th><th>页框号</th><th>在内存</th><th><span class="sr-only">行操作</span></th></tr></thead><tbody><tr v-for="(row, index) in form.pages" :key="index"><td><input v-model="row.page" :aria-label="`第 ${index + 1} 行页号`" inputmode="numeric" maxlength="7"></td><td><input v-model="row.frame" :aria-label="`第 ${index + 1} 行页框号`" inputmode="numeric" maxlength="7" :disabled="!row.present"></td><td><input v-model="row.present" type="checkbox" :aria-label="`第 ${index + 1} 行在内存`"></td><td><button type="button" :disabled="form.pages.length <= 1" :aria-label="`移除第 ${index + 1} 行页表`" @click="form.pages.splice(index, 1)">−</button></td></tr></tbody></table></div>
          <button type="button" :disabled="form.pages.length >= 64" @click="form.pages.push({page:'',frame:'',present:true})">＋补一行页表</button>
          <details class="tool-extra"><summary>题目还给了逻辑页数？</summary><p>{{ copy.page_count_help }}</p><label>逻辑页数（未给可留空）<input v-model="form.pageCount" inputmode="numeric" maxlength="7"></label></details>
        </template>
        <template v-else-if="form.kind === 'banker'">
          <label>可用资源 Available<input v-model="form.available" placeholder="例如：3 3 2" maxlength="40"></label><p class="tool-note">每组数按 A、B、C… 的相同顺序填写，用空格隔开。</p>
          <div class="tool-table-wrap"><table><caption>当前资源分配</caption><thead><tr><th>进程</th><th>已占 Allocation</th><th>最大 Max</th><th><span class="sr-only">行操作</span></th></tr></thead><tbody><tr v-for="(row, index) in form.processes" :key="index"><td><input v-model="row.name" :aria-label="`第 ${index + 1} 行进程名`" maxlength="12"></td><td><input v-model="row.allocation" :aria-label="`${row.name} 已占资源`" maxlength="40"></td><td><input v-model="row.maximum" :aria-label="`${row.name} 最大需求`" maxlength="40"></td><td><button type="button" :disabled="form.processes.length <= 1" :aria-label="`移除进程 ${row.name}`" @click="form.processes.splice(index, 1)">−</button></td></tr></tbody></table></div>
          <button type="button" :disabled="form.processes.length >= 8" @click="form.processes.push({ name:`P${form.processes.length}`, allocation:'', maximum:'' })">＋补一个进程</button>
          <label class="tool-checkbox"><input v-model="form.requestEnabled" type="checkbox">还要判断一次资源申请</label><div v-if="form.requestEnabled" class="tool-pair"><label>申请进程<select v-model="form.requestProcess"><option v-for="row in form.processes" :key="row.name">{{ row.name }}</option></select></label><label>申请资源数<input v-model="form.requestResources" maxlength="40"></label></div>
        </template>
        <template v-else>
          <div class="tool-pair"><label>置换算法<select v-model="form.algorithm"><option>FIFO</option><option>LRU</option><option>OPT</option></select></label><label>页框数<input v-model="form.frameCount" inputmode="numeric" maxlength="1"></label></div><label>页面访问序列<textarea v-model="form.references" rows="3" maxlength="600" placeholder="例如：1 2 3 1 4 2 5" /></label><p class="tool-note">开始时页框为空。最多 8 个页框、64 次访问。</p>
        </template>
      </fieldset>
      <p v-if="storageWarning" class="tool-note" role="status">此浏览器无法暂存输入，关闭前请先复制题设。</p>
      <p v-if="error" class="tool-error" role="alert">{{ error }}</p>
      <div class="tool-actions"><button type="button" :disabled="disabled || busy" @click="example">试试示例条件</button><button class="tool-run" type="submit" :disabled="disabled || busy">{{ busy ? '正在推演…' : copy.confirm_run }}</button></div>
    </form>
    <div v-if="result" ref="resultElement"><StudyToolTrace :result="result" :can-ask="!localCourse && !disabled" @ask="askStep" /></div>
  </section>
</template>

<style scoped>
.study-tools{padding:20px;overflow:auto;flex:1;min-height:0;min-width:0;overscroll-behavior:contain}.tools-heading{margin-bottom:20px}.tools-heading p{font-size:12px;color:var(--accent);font-weight:700;margin:0}.tools-heading h3{font-size:26px;line-height:1.4;margin:4px 0 10px}.tools-heading span{font-size:13px;color:var(--muted);line-height:1.8;display:block}.tool-kind{border-bottom:1px solid var(--line);padding-bottom:18px;margin-bottom:20px}.study-tools label{display:flex;flex-direction:column;gap:6px;font-size:13px;font-weight:600;min-width:0}.study-tools input,.study-tools select,.study-tools textarea{box-sizing:border-box;min-width:0;width:100%;min-height:44px;border:1px solid var(--control-line);border-radius:8px;background:var(--panel);color:var(--ink);font:14px/1.5 var(--ui-font);padding:9px}.study-tools input:focus-visible,.study-tools select:focus-visible,.study-tools textarea:focus-visible{outline:3px solid var(--accent);outline-offset:2px}.tool-form{margin-bottom:24px}.tool-form fieldset{border:0;padding:0;margin:0;min-width:0}.tool-form legend{font-weight:700;font-size:16px;margin-bottom:14px}.tool-pair{display:grid;grid-template-columns:1fr 1fr;gap:12px}.size-input{display:flex;gap:6px;min-width:0}.size-input select{width:70px;flex-shrink:0}.tool-note{font-size:12px;color:var(--muted);line-height:1.8;margin:10px 0}.tool-table-wrap{max-width:100%;overflow:auto;margin:15px 0 10px}.study-tools table{width:100%;border-collapse:collapse;font-size:12px}.study-tools caption{text-align:left;font-weight:700;padding-bottom:8px}.study-tools th{text-align:left;white-space:nowrap;color:var(--muted);padding:4px}.study-tools td{padding:4px;min-width:40px}.study-tools td:first-child{max-width:70px}.study-tools td input{min-width:48px;padding:7px}.study-tools input[type=checkbox]{width:20px;min-width:20px;min-height:20px;accent-color:var(--accent)}.study-tools button{min-height:44px;padding:8px 11px;border:1px solid var(--control-line);border-radius:9px;color:var(--ink);background:var(--panel);font:600 12px/1.5 var(--ui-font);cursor:pointer}.study-tools button:disabled{opacity:.5;cursor:default}.study-tools button:focus-visible{outline:3px solid var(--accent);outline-offset:3px}.tool-actions{display:flex;justify-content:space-between;gap:8px;margin-top:18px;flex-wrap:wrap}.study-tools .tool-run{background:var(--accent);color:var(--panel);border-color:var(--ink);box-shadow:2px 3px 0 var(--ink)}.tool-checkbox{flex-direction:row!important;align-items:center;gap:10px!important;margin:18px 0}.tool-extra{margin-top:16px;font-size:12px;color:var(--muted)}.tool-extra summary{cursor:pointer;padding:8px 0}.tool-error{padding:12px;border:1px solid var(--control-line);background:var(--lime-soft);border-radius:8px;font-size:13px;line-height:1.8}.sr-only{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%)}
</style>
