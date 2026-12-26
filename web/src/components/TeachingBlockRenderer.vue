<script setup lang="ts">
import { computed, inject, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
import FormativeCheckpoint from "./FormativeCheckpoint.vue";
import SaveVideoDemo from "./SaveVideoDemo.vue";
import ProcessStateTrace from "./ProcessStateTrace.vue";
import DispatchFigure from "./cpu/DispatchFigure.vue";
import checkinDemoUrl from "../assets/lesson-demos/kp-02-046-checkin-r2.html?url&no-inline";
import pvOrderDemoUrl from "../assets/lesson-demos/kp-02-020-pv-order-r2.html?url&no-inline";
import dispatchDemoUrl from "../assets/lesson-demos/kp-03-007-dispatch-r2.html?url&no-inline";
import bankerDemoUrl from "../assets/lesson-demos/kp-03-050-banker-r2.html?url&no-inline";
import relocationDemoUrl from "../assets/lesson-demos/kp-04-032-relocation-r2.html?url&no-inline";
import { editorialText } from "../editorialEmphasis";
import { correctedFinalSource } from "../finalReviewScope";
import { supplementalDemo } from "../supplementalDemos";
import { motionEnabledKey, useUiOwner, readUiPreference, writeUiPreference } from "../uiPreferences";
import { launchLessonHelp, offerAfterPractice, type LessonIntervention } from "../courseAgentContext";
import { usePageHelp } from "../pageHelp";
import { readReaderCheckpoint, saveReaderCheckpoint, type ReaderCheckpointResponse } from "../readerCheckpointSession";

import {
  loadKnowledgePointAsset,
  loadCheckpointProgress,
  submitCheckpoint,
  ApiError,
  type CheckpointContext,
  type CheckpointResult,
  type CheckpointAttempt,
  type CheckpointHistoryItem,
  type NumericCheckpointField,
  type TeachingContentBlock
} from "../api";

const emit = defineEmits<{ inspectDispatch: [question: string] }>();
const props = defineProps<{
  accessToken: string;
  blocks: TeachingContentBlock[];
  pathType: "beginner" | "final_review" | "exam_408";
  interactiveExamples?: boolean;
  dispatchLab?: boolean;
  checkpointScope?: string;
  fusionSections?: boolean;
  checkpointContext?: CheckpointContext;
  focused?: boolean;
  readingHash?: string;
}>();
const openHelp=inject(launchLessonHelp,null);
const learner=useUiOwner();
const intervention=ref<(LessonIntervention & {block:string})|null>(null);
const offerWarning=ref("");
const quietKey=()=> "tutor-pause:"+props.checkpointContext?.course_id;
function pauseHelp(){
  writeUiPreference(learner.value,quietKey(),Date.now()+86400000);
  window.dispatchEvent(new Event("os-coach-change"));
  intervention.value=null;
}
async function takeHelp(){
  if(!intervention.value || !props.checkpointContext || !openHelp)return;
  const item=intervention.value;
  const ok=await openHelp(props.checkpointContext,item.prompt);
  if(item!==intervention.value)return;
  if(ok)intervention.value=null;
  else offerWarning.value="请先确认助教已开启，并保留或处理已有草稿。";
}
type ReadingLayer = "brief" | "detail" | "shared";
type ReadingGroup = { id: string; title: string; number: string; blocks: TeachingContentBlock[]; layer?: ReadingLayer; disclosure?: boolean };
const readingMode = ref<"brief" | "detail">(props.pathType === "beginner" ? "detail" : "brief");
const readingRoot = ref<HTMLElement | null>(null);
const activeRemediation = ref<{ from: string; target: string; label: string } | null>(null);
const labOpen = ref(false);
const dispatchOpened = ref(false);
const originalDispatch = ref(false);
// This supplemental lab represents one exact four-job worked example, not
// the neighbouring quizzes or the separate three-job 408 example.
const dispatchSource = computed(() => {
  if (!props.dispatchLab || props.pathType !== "beginner" || !props.interactiveExamples
    || props.blocks.some(b => stringPayload(b, "kind") === "dispatch_compare_demo")) return;
  return props.blocks.find(b => b.source_id === "BEGIN-FULL-BLK-022-05" && b.block_type === "example"
    && stringPayload(b, "kind") === "worked_example"
    && b.text === "A(到达0,服务3)、B(1,6)、C(2,4)、D(3,2)，单位 ms，均非抢占。分别画三种顺序。");
});
function dispatchImage(block: TeachingContentBlock) {
  return Boolean(dispatchSource.value && block.source_id === "BEGIN-FULL-BLK-022-04"
    && stringPayload(block,"diagram_spec_id") === "DIA-BEGIN-FULL-016"
    && imageState(block).status === "ready" && imageState(block).objectUrl);
}
const motionEnabled = inject(motionEnabledKey, ref(true));
const supplementalFrames = ref<HTMLIFrameElement[]>([]);
function sendSupplementalMotion(frame: HTMLIFrameElement): void {
  if (frame.dataset.hostMotion !== "true") return;
  // Sandboxed frames have an opaque origin; the child validates its parent sender.
  frame.contentWindow?.postMessage({ type: "os-course-motion", enabled: motionEnabled.value }, "*");
}
function syncSupplementalMotion(event: Event): void {
  if (event.target instanceof HTMLIFrameElement) sendSupplementalMotion(event.target);
}
watch(motionEnabled, () => supplementalFrames.value.forEach(sendSupplementalMotion), { flush: "post" });
function resizeSupplementalFrame(event: MessageEvent): void {
  const data = event.data;
  if (!data || data.type !== "os-course-height" || typeof data.height !== "number"
    || !Number.isFinite(data.height) || data.height < 200 || data.height > 3000) return;
  const frame = supplementalFrames.value.find(item => item.dataset.hostMotion === "true" && item.contentWindow === event.source);
  if (frame) frame.style.height = `${Math.ceil(data.height)}px`;
}
onMounted(() => window.addEventListener("message", resizeSupplementalFrame));
const hasReadingLayers = computed(() => props.blocks.some(block => recordPayload(block).reading_layer === "brief"));
function hashBlock(): TeachingContentBlock | undefined {
  let id: string;
  try { id = decodeURIComponent((props.readingHash ?? "").slice(1)); } catch { return; }
  return props.blocks.find(block => `teaching-block-${block.source_id}` === id);
}
function revealReadingHash(): void {
  const block = hashBlock();
  if (!block) return;
  const layer = recordPayload(block).reading_layer;
  if (layer === "brief" || layer === "detail") readingMode.value = layer;
  if (layer === "shared" && !isCheckpoint(block)) labOpen.value = true;
}
watch(() => props.blocks, () => {
  readingMode.value = props.pathType === "beginner" ? "detail" : "brief"; labOpen.value = false;
  dispatchOpened.value = false;
  originalDispatch.value = false;
  activeRemediation.value = null;
  revealReadingHash();
}, { immediate: true });
watch(() => props.readingHash, revealReadingHash);
async function selectReadingMode(mode: "brief" | "detail"): Promise<void> {
  readingMode.value = mode;
  await nextTick();
  readingRoot.value?.querySelector<HTMLElement>(`#reading-${mode}`)?.scrollIntoView?.({
    // A reading-layer switch changes the document height. An animated scroll
    // can compete with the browser's scroll anchoring on a narrow viewport.
    block: "start", behavior: "instant"
  });
}
async function changeReadingMode(event: KeyboardEvent): Promise<void> {
  if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
  event.preventDefault();
  await selectReadingMode(event.key === "Home" ? "brief" : event.key === "End" ? "detail" : readingMode.value === "brief" ? "detail" : "brief");
  document.getElementById(`reading-${readingMode.value}-tab`)?.focus();
}
const practiceHelp = "课内轻练可反复做，不计入阶段成绩。已提交结果保存到账号；未提交草稿留在当前标签页，退出登录后清除。";
const sharedHelp = usePageHelp(computed(() => props.checkpointScope && !hasReadingLayers.value ? [{ title: "课内练习与保存", text: practiceHelp }] : []));

const checkpointResponses = ref<Record<string, ReaderCheckpointResponse>>({});
const checkpointStorageUnavailable = ref(false);
const savedCheckpoints = ref<Record<string, CheckpointResult>>({});
const checkpointSaving = ref<Record<string, boolean>>({});
const checkpointErrors = ref<Record<string, string>>({});
const checkpointHistory = ref<CheckpointHistoryItem[]>([]);
const historyTotal = ref(0);
const historyIncomplete = ref(false);
const historyLoading = ref(false);
const seenQuestionFingerprints = ref<string[]>([]);
const selectedNumericId = ref("");
const copiedHelp = ref("");
const pendingCheckpoints = ref<Record<string, CheckpointAttempt>>({});
let checkpointGeneration = 0;
const reviewAvailableAt = ref<string | null>(null);
const reviewClock = ref(Date.now());
let reviewTimer: number | undefined;
const reviewDue = computed(() => reviewAvailableAt.value !== null && Date.parse(reviewAvailableAt.value) <= reviewClock.value);
function scheduleReview(date: string | null): void {
  if (!date || (reviewAvailableAt.value && Date.parse(reviewAvailableAt.value) <= Date.parse(date))) return;
  reviewAvailableAt.value = date;
  reviewClock.value = Date.now();
  window.clearTimeout(reviewTimer);
  const delay = Date.parse(date) - Date.now();
  if (delay > 0 && delay < 2147483647) reviewTimer = window.setTimeout(() => { reviewClock.value = Date.now(); }, delay);
}
function checkpointFingerprint(block: TeachingContentBlock): string {
  const parts = [checkpointPrompt(block), checkpointOptions(block), stringPayload(block, "answer"), stringPayload(block, "answer_key"), stringPayload(block, "explanation")];
  if (isNumericCheckpoint(block)) parts.push(stringPayload(block, "question_fingerprint"), JSON.stringify(numericFields(block)), props.checkpointContext?.course_path_binding_id ?? null);
  return JSON.stringify(parts);
}
watch(() => [props.checkpointScope, props.blocks, props.accessToken, JSON.stringify(props.checkpointContext)] as const, async () => {
  const generation = ++checkpointGeneration;
  intervention.value=null;offerWarning.value="";
  window.clearTimeout(reviewTimer);
  reviewAvailableAt.value = null;
  checkpointResponses.value = {};
  savedCheckpoints.value = {};
  checkpointSaving.value = {};
  checkpointErrors.value = {};
  pendingCheckpoints.value = {};
  checkpointStorageUnavailable.value = false;
  checkpointHistory.value = []; historyTotal.value = 0; historyIncomplete.value = false;
  historyLoading.value = false; seenQuestionFingerprints.value = [];
  selectedNumericId.value = ""; copiedHelp.value = "";
  if (!props.checkpointScope) return;
  for (const block of props.blocks) {
    if (stringPayload(block, "assessment_mode") !== "formative_not_graded") continue;
    const response = readReaderCheckpoint(props.checkpointScope, block.source_id, checkpointFingerprint(block));
    if (response) {
      checkpointResponses.value[block.source_id] = response;
      if (response.clientEventId) checkpointErrors.value[block.source_id] = "上次提交还待确认保存，可重试。";
    }
  }
  if (!props.checkpointContext) return;
  historyLoading.value = true;
  try {
    const progress = await loadCheckpointProgress(props.accessToken, props.checkpointContext);
    if (generation !== checkpointGeneration) return;
    scheduleReview(progress.review_available_at);
    checkpointHistory.value = progress.history ?? [];
    historyTotal.value = progress.history_total ?? progress.attempts.length;
    historyIncomplete.value = progress.history_incomplete ?? false;
    seenQuestionFingerprints.value = progress.seen_question_fingerprints ?? [];
    for (const result of progress.attempts) {
      // A pending draft may differ from the last stored answer. Only its
      // original idempotent submission can confirm the matching result.
      if (checkpointResponses.value[result.block_source_id]?.clientEventId) continue;
      const current = savedCheckpoints.value[result.block_source_id];
      if (!current || result.submitted_at > current.submitted_at) savedCheckpoints.value[result.block_source_id] = result;
    }
    for (const [id, result] of Object.entries(savedCheckpoints.value)) {
      // An unfinished local answer takes precedence over an older submitted one.
      const draft = checkpointResponses.value[id];
      if (draft && (!draft.submitted || draft.clientEventId)) continue;
      checkpointResponses.value[id] = { selected: result.selected, reflection: result.reflection,
        submitted: true, hintsUsed: result.hints_used, explanationViewed: result.explanation_viewed };
    }
  } catch {
    if (generation === checkpointGeneration) checkpointErrors.value._progress = "账号练习记录暂未读到，当前草稿仍保留，可稍后重新进入本课。";
  } finally { if (generation === checkpointGeneration) historyLoading.value = false; }
}, { immediate: true });
function rememberCheckpoint(block: TeachingContentBlock, response: ReaderCheckpointResponse): void {
  if (stringPayload(block, "assessment_mode") !== "formative_not_graded") return;
  if (isNumericCheckpoint(block)) selectedNumericId.value = block.source_id;
  const current = { ...response, updatedAt: Date.now(), clientEventId: response.submitted ? checkpointResponses.value[block.source_id]?.clientEventId : undefined };
  checkpointResponses.value[block.source_id] = current;
  if (!response.submitted) {
    if(intervention.value?.block===block.source_id)intervention.value=null;
    delete savedCheckpoints.value[block.source_id];
    delete pendingCheckpoints.value[block.source_id];
    delete checkpointErrors.value[block.source_id];
  }
  if (props.checkpointScope && !saveReaderCheckpoint(props.checkpointScope, block.source_id, checkpointFingerprint(block), current)) checkpointStorageUnavailable.value = true;
}
async function saveCheckpoint(block: TeachingContentBlock, response: ReaderCheckpointResponse): Promise<void> {
  if (!props.checkpointContext || !props.checkpointScope) return;
  const pending = pendingCheckpoints.value[block.source_id] ?? {
    ...props.checkpointContext, block_source_id: block.source_id,
    client_event_id: response.clientEventId ?? `checkpoint:${crypto.randomUUID()}`,
    selected: response.selected, reflection: response.reflection,
    hints_used: response.hintsUsed ?? 0, explanation_viewed: response.explanationViewed ?? false,
  };
  pendingCheckpoints.value[block.source_id] = pending;
  const draft: ReaderCheckpointResponse = { ...response, updatedAt: Date.now(), clientEventId: pending.client_event_id };
  checkpointResponses.value[block.source_id] = draft;
  saveReaderCheckpoint(props.checkpointScope, block.source_id, checkpointFingerprint(block), draft);
  const generation = checkpointGeneration;
  checkpointSaving.value[block.source_id] = true;
  delete checkpointErrors.value[block.source_id];
  try {
    const result = await submitCheckpoint(props.accessToken, pending);
    if (generation !== checkpointGeneration) return;
    const latest=checkpointHistory.value.find(item=>
      item.content_version_id===props.checkpointContext?.content_version_id &&
      item.result.block_source_id===block.source_id && item.result.event_id!==result.event_id);
    const quiet=[quietKey(),"coach-dismiss:"+props.checkpointContext.course_id].some(key=>{
      const until=readUiPreference(learner.value,key);return typeof until==="number"&&until>Date.now();
    });
    const firstMiss=numericFields(block).find(field=>result.incorrect_fields?.includes(field.id));
    const move=offerAfterPractice(result,latest?.result.correct===false,firstMiss?.label);
    intervention.value=openHelp && move && !quiet
      ? {...move,block:block.source_id}:null;
    offerWarning.value="";
    savedCheckpoints.value[block.source_id] = result;
    if (result.question_fingerprint && !seenQuestionFingerprints.value.includes(result.question_fingerprint)) {
      seenQuestionFingerprints.value.push(result.question_fingerprint);
    }
    if (!checkpointHistory.value.some(item => item.result.event_id === result.event_id)) {
      checkpointHistory.value = [{content_version_id: props.checkpointContext.content_version_id, result}, ...checkpointHistory.value].slice(0, 20);
      historyTotal.value++;
    }
    scheduleReview(new Date(Date.parse(result.submitted_at) + 24 * 60 * 60 * 1000).toISOString());
    delete pendingCheckpoints.value[block.source_id];
    draft.clientEventId = undefined;
    checkpointResponses.value[block.source_id] = draft;
    saveReaderCheckpoint(props.checkpointScope, block.source_id, checkpointFingerprint(block), draft);
  } catch (error) {
    if (generation !== checkpointGeneration) return;
    checkpointErrors.value[block.source_id] = error instanceof ApiError && error.code === "checkpoint_review_not_due"
      ? "隔日复习尚未到期，首次练习满24小时后再检验。"
      : error instanceof ApiError && error.code === "content_generation_changed"
      ? "课程已更新，请刷新后进入新版。本次草稿仍留在当前标签页。"
      : "本次结果还未保存到账号。草稿已保留，网络恢复后可重试。";
  } finally {
    if (generation === checkpointGeneration) checkpointSaving.value[block.source_id] = false;
  }
}
function checkpointAnalysis(block: TeachingContentBlock): Record<string, string> {
  const value = !Array.isArray(block.payload) ? block.payload?.option_feedback : null;
  return value && typeof value === "object" && !Array.isArray(value)
    ? Object.fromEntries(Object.entries(value).filter((entry): entry is [string, string] => typeof entry[1] === "string")) : {};
}

function remediationTarget(block: TeachingContentBlock): string | null {
  const mapping = recordPayload(block).remediation_by_option;
  const selected = checkpointResponses.value[block.source_id]?.selected;
  const mapped = mapping && typeof mapping === "object" && !Array.isArray(mapping) && selected
    ? (mapping as Record<string, unknown>)[selected] : undefined;
  const target = typeof mapped === "string" ? mapped : stringPayload(block, "remediation_block_source_id");
  return target && props.blocks.some(item => item.source_id === target && !isCheckpoint(item)) ? target : null;
}
async function followRemediation(block: TeachingContentBlock, fieldId?: string): Promise<void> {
  const fieldMap = numericRemediationMap(block);
  const target = fieldId ? fieldMap[fieldId] : remediationTarget(block);
  if (!target) return;
  activeRemediation.value = { from: block.source_id, target, label: stringPayload(block, "return_question_label") ?? "返回原题" };
  const layer = recordPayload(props.blocks.find(item => item.source_id === target)!).reading_layer;
  if (layer === "brief" || layer === "detail") readingMode.value = layer;
  await nextTick();
  if (activeRemediation.value?.target !== target) return;
  document.getElementById(`teaching-block-${target}`)?.scrollIntoView({ block: "start", behavior: motionEnabled.value ? "smooth" : "auto" });
}
async function returnToCheckpoint(): Promise<void> {
  const original = activeRemediation.value?.from;
  activeRemediation.value = null;
  if (original && numericTasks.value.some(block => block.source_id === original)) selectedNumericId.value = original;
  await nextTick();
  if (original && props.blocks.some(block => block.source_id === original)) document.getElementById(`teaching-block-${original}`)?.scrollIntoView({ block: "start", behavior: motionEnabled.value ? "smooth" : "auto" });
}
const lessonEndNote = computed(() => {
  if (numericTasks.value.length) {
    const result = activeNumericTask.value && savedCheckpoints.value[activeNumericTask.value.source_id];
    if (!activeNumericTask.value || !checkpointResponses.value[activeNumericTask.value.source_id]?.submitted
        || pendingCheckpoints.value[activeNumericTask.value.source_id]) return "";
    if (result && !result.independent && !historyLoading.value && !historyIncomplete.value
        && !checkpointErrors.value._progress && !nextNumericTask.value) return "";
    return result?.correct === true && result.independent ? numericLabels.value.can_finish ?? ""
      : result?.correct === true ? numericLabels.value.assisted_next ?? ""
      : result?.correct === false ? numericLabels.value.need_recheck ?? "" : "";
  }
  const questions = props.blocks.filter(isCheckpoint);
  if (!questions.length) return "";
  const allCorrect = questions.every(block => savedCheckpoints.value[block.source_id]?.correct === true);
  const allIndependent = questions.every(block => savedCheckpoints.value[block.source_id]?.independent === true);
  const key = allCorrect ? (allIndependent ? "lesson_complete_note" : "lesson_assisted_end_note") : "lesson_end_note";
  return questions.map(block => stringPayload(block, key)).find(Boolean) ?? "";
});

const exampleSteps = ref<Record<string, number>>({});
const visibleSource = (source: string | null | undefined) => source ? (props.pathType === 'final_review' ? correctedFinalSource(source) : source) : '';
const sourceReferences = computed(() => [...new Set(props.blocks.map(block => visibleSource(block.source_reference)).filter(Boolean))]);
watch(() => props.blocks, () => { exampleSteps.value = {}; });

function visibleSteps(block: TeachingContentBlock): string[] {
  const steps = stringListPayload(block, "steps");
  return props.interactiveExamples ? steps.slice(0, exampleSteps.value[block.source_id] ?? 0) : steps;
}

function exampleComplete(block: TeachingContentBlock): boolean {
  return !props.interactiveExamples || visibleSteps(block).length === stringListPayload(block, "steps").length;
}

function inputTable(block: TeachingContentBlock): {caption: string; headers: string[]; rows: string[][]} | null {
  const value = recordPayload(block).input_table;
  if (!value || typeof value !== 'object' || Array.isArray(value)) return null;
  const table = value as Record<string, unknown>;
  if (!Array.isArray(table.headers) || !table.headers.every(item => typeof item === 'string')
      || !Array.isArray(table.rows) || !table.rows.every(row => Array.isArray(row)
        && row.length === (table.headers as string[]).length && row.every(item => typeof item === 'string'))) return null;
  return {caption: typeof table.caption === 'string' ? table.caption : '例题输入数据',
    headers: table.headers, rows: table.rows};
}

const pathLabels = computed(() => {
  if (props.pathType === "exam_408") {
    return {
      ariaLabel: "原创 408 教学内容",
      kicker: "原创讲解",
      imageAlt: "原创 408 教学插图",
      imageCaption: "原创教学插图"
    };
  }
  if (props.pathType === "final_review") {
    return {
      ariaLabel: "期末复习教学内容",
      kicker: "期末巩固",
      imageAlt: "期末复习教学插图",
      imageCaption: "期末复习教学插图"
    };
  }
  return {
    ariaLabel: "初学者教学内容",
    kicker: "轻松学会",
    imageAlt: "初学者教学插图",
    imageCaption: "初学者教学插图"
  };
});

type ImageLoadState = {
  status: "loading" | "ready" | "unavailable";
  objectUrl: string | null;
};

const imageStates = ref<Record<string, ImageLoadState>>({});
let loadGeneration = 0;

function recordPayload(block: TeachingContentBlock): Record<string, unknown> {
  return block.payload && !Array.isArray(block.payload)
    ? block.payload
    : {};
}

function stringPayload(
  block: TeachingContentBlock,
  key: string
): string | null {
  const value = recordPayload(block)[key];
  return typeof value === "string" && value.trim() ? value.trim() : null;
}

function supplementalBlockDemo(block: TeachingContentBlock) {
  return supplementalDemo(stringPayload(block, "lesson_point_id"));
}

function listItems(block: TeachingContentBlock): string[] {
  const candidate = Array.isArray(block.payload)
    ? block.payload
    : recordPayload(block).items;
  return Array.isArray(candidate)
    ? candidate.filter((item): item is string => typeof item === "string")
    : [];
}

function withoutLeadingLabel(block: TeachingContentBlock, key: string, label: string): string {
  return (stringPayload(block, key) ?? "").replace(new RegExp(`^${label}[：:]\\s*`), "");
}

function stringListPayload(
  block: TeachingContentBlock,
  key: string
): string[] {
  const candidate = recordPayload(block)[key];
  return Array.isArray(candidate)
    ? candidate.filter((item): item is string => typeof item === "string")
    : [];
}

function isCheckpoint(block: TeachingContentBlock): boolean {
  return stringPayload(block, "kind") === "checkpoint";
}
function isNumericCheckpoint(block: TeachingContentBlock): boolean {
  return isCheckpoint(block) && stringPayload(block, "response_format") === "numeric_fields";
}
function numericFields(block: TeachingContentBlock): NumericCheckpointField[] {
  const raw = recordPayload(block).fields;
  if (!Array.isArray(raw) || !raw.length || raw.length > 8) return [];
  const fields: NumericCheckpointField[] = [];
  for (const item of raw) {
    if (!item || typeof item !== "object" || Array.isArray(item)) return [];
    const field = item as Record<string, unknown>;
    if (typeof field.id !== "string" || !/^[A-Za-z][A-Za-z0-9_]{0,31}$/.test(field.id)
        || typeof field.label !== "string" || !["integer", "integer_list"].includes(String(field.kind))
        || !Number.isInteger(field.length) || Number(field.length) < 1 || Number(field.length) > 8
        || !["", "B"].includes(String(field.unit))) return [];
    fields.push({id:field.id, label:field.label, kind:field.kind as NumericCheckpointField["kind"],
      length:Number(field.length), unit:field.unit as "" | "B",
      placeholder:typeof field.placeholder === "string" ? field.placeholder : "",
      error_feedback:typeof field.error_feedback === "string" ? field.error_feedback : ""});
  }
  return new Set(fields.map(field => field.id)).size === fields.length ? fields : [];
}
const numericTasks = computed(() => props.blocks.filter(isNumericCheckpoint));
const numericLabels = computed<Record<string, string>>(() => {
  const raw = numericTasks.value[0] && recordPayload(numericTasks.value[0]).labels;
  return raw && typeof raw === "object" && !Array.isArray(raw)
    ? Object.fromEntries(Object.entries(raw).filter((entry): entry is [string,string] => typeof entry[1] === "string")) : {};
});
const activeNumericTask = computed(() => {
  const chosen = numericTasks.value.find(block => block.source_id === selectedNumericId.value);
  if (chosen) return chosen;
  const drafts = numericTasks.value.filter(block => checkpointResponses.value[block.source_id]
    && (!checkpointResponses.value[block.source_id].submitted
      || checkpointResponses.value[block.source_id].clientEventId
      || pendingCheckpoints.value[block.source_id]))
    .sort((a,b) => (checkpointResponses.value[b.source_id].updatedAt ?? 0) - (checkpointResponses.value[a.source_id].updatedAt ?? 0));
  if (drafts.length) return drafts[0];
  const saved = numericTasks.value.filter(block => savedCheckpoints.value[block.source_id])
    .sort((a,b) => Date.parse(savedCheckpoints.value[b.source_id].submitted_at) - Date.parse(savedCheckpoints.value[a.source_id].submitted_at));
  return saved[0] ?? numericTasks.value.find(block => !numericPreviouslyAnswered(block)) ?? numericTasks.value[0];
});
function numericSeen(block: TeachingContentBlock): boolean {
  const draft = checkpointResponses.value[block.source_id];
  return !!(draft?.submitted || draft?.hintsUsed || draft?.explanationViewed
    || savedCheckpoints.value[block.source_id] || numericPreviouslyAnswered(block));
}
function numericPreviouslyAnswered(block: TeachingContentBlock): boolean {
  const fingerprint = stringPayload(block,"question_fingerprint");
  return !!((fingerprint && seenQuestionFingerprints.value.includes(fingerprint))
    || checkpointHistory.value.some(item => fingerprint && item.result.question_fingerprint === fingerprint));
}
const nextNumericTask = computed(() => historyLoading.value || historyIncomplete.value || checkpointErrors.value._progress
  ? undefined : numericTasks.value.find(block => block.source_id !== activeNumericTask.value?.source_id && !numericSeen(block)));
const numericContinuationAvailable = computed(() => {
  const block = activeNumericTask.value;
  if (!block || checkpointSaving.value[block.source_id] || pendingCheckpoints.value[block.source_id]) return false;
  const result = savedCheckpoints.value[block.source_id];
  return checkpointResponses.value[block.source_id]?.submitted
    ? !!result && !result.independent : numericPreviouslyAnswered(block);
});
async function chooseNextNumericTask(): Promise<void> {
  if (historyLoading.value) return;
  const generation = checkpointGeneration;
  // Another tab may have submitted since this page loaded. Refresh only when
  // changing problems; never overwrite a live form with that tab's answers.
  await refreshPracticeHistory();
  if (generation !== checkpointGeneration) return;
  const next = nextNumericTask.value;
  if (!next) return;
  selectedNumericId.value = next.source_id; copiedHelp.value = "";
  rememberCheckpoint(next,{selected:"",reflection:"{}",submitted:false});
  await nextTick();
  document.getElementById(`teaching-block-${next.source_id}`)?.scrollIntoView?.({block:"start",behavior:"instant"});
}
function numericRemediationMap(block: TeachingContentBlock): Record<string,string> {
  const raw = recordPayload(block).remediation_by_field;
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return {};
  return Object.fromEntries(numericFields(block).flatMap(field => {
    const target = (raw as Record<string,unknown>)[field.id];
    return typeof target === "string" && props.blocks.some(item => item.source_id === target && !isCheckpoint(item))
      ? [[field.id,target]] : [];
  }));
}
function numericRemediationLinks(block: TeachingContentBlock): Record<string,string> {
  return Object.fromEntries(Object.entries(numericRemediationMap(block)).map(([id,target]) => [id,`#teaching-block-${encodeURIComponent(target)}`]));
}
function historyAnswer(result: Pick<CheckpointResult,"selected" | "reflection" | "question_fingerprint">): string {
  const matching = numericTasks.value.find(block => stringPayload(block,"question_fingerprint") === result.question_fingerprint);
  const fields = matching ? numericFields(matching) : [];
  if (result.question_fingerprint) {
    try {
      const data: unknown = JSON.parse(result.reflection);
      if (data && typeof data === "object" && !Array.isArray(data)) {
        if (!fields.length || !fields.every(field => Object.hasOwn(data, field.id))) return JSON.stringify(data);
        return fields.map(field => `${field.label}：${String((data as Record<string,unknown>)[field.id])} ${field.unit}`).join("；");
      }
    } catch { /* Old prose responses stay as prose. */ }
  }
  return result.selected ? `选择：${result.selected}` : result.reflection;
}
async function copyNumericHelp(): Promise<void> {
  const block = activeNumericTask.value;
  if (!block) return;
  const response = checkpointResponses.value[block.source_id];
  const previous = checkpointHistory.value.find(item => item.result.question_fingerprint
    && item.result.question_fingerprint === stringPayload(block,"question_fingerprint"))?.result;
  const result = savedCheckpoints.value[block.source_id] ?? previous;
  const data = !response && previous ? previous : {
    selected: response?.selected ?? "", reflection: response?.reflection ?? "",
    question_fingerprint: stringPayload(block,"question_fingerprint"),
  };
  const gaps = numericFields(block).filter(field => result?.incorrect_fields?.includes(field.id)).map(field => field.label);
  const table = inputTable(block);
  const parts = [checkpointPrompt(block), table ? [table.headers.join(" / "), ...table.rows.map(row => row.join(" → "))].join("\n") : "",
    historyAnswer(data), gaps.length ? gaps.join("、") : ""];
  try {
    await navigator.clipboard.writeText(parts.filter(Boolean).join("\n\n"));
    copiedHelp.value = numericLabels.value.copy_success ?? "已复制";
  } catch { copiedHelp.value = numericLabels.value.copy_failure ?? "复制失败，请重试。"; }
}
async function refreshPracticeHistory(): Promise<void> {
  if (!props.checkpointContext || historyLoading.value) return;
  const current = checkpointGeneration;
  historyLoading.value = true;
  try {
    const progress = await loadCheckpointProgress(props.accessToken, props.checkpointContext);
    if (current !== checkpointGeneration) return;
    const combined = new Map([...checkpointHistory.value, ...(progress.history ?? [])].map(item => [item.result.event_id,item]));
    checkpointHistory.value = [...combined.values()].sort((a,b) => Date.parse(b.result.submitted_at) - Date.parse(a.result.submitted_at)).slice(0,20);
    historyTotal.value = Math.max(historyTotal.value, progress.history_total ?? 0);
    historyIncomplete.value = progress.history_incomplete ?? false;
    seenQuestionFingerprints.value = [...new Set([...seenQuestionFingerprints.value, ...(progress.seen_question_fingerprints ?? [])])];
    // History refresh does not replace a live answer or its pending save.
  } catch {
    if (current === checkpointGeneration) historyIncomplete.value = true;
  } finally { if (current === checkpointGeneration) historyLoading.value = false; }
}

const readingGroups = computed<ReadingGroup[]>(() => {
  if (hasReadingLayers.value) {
    const shared = props.blocks.filter(block => recordPayload(block).reading_layer === "shared");
    return [
      { id: "reading-brief", title: "", number: "", layer: "brief", blocks: props.blocks.filter(block => recordPayload(block).reading_layer === "brief") },
      { id: "reading-detail", title: "", number: "", layer: "detail", blocks: props.blocks.filter(block => recordPayload(block).reading_layer === "detail") },
      { id: "fusion-worked", title: shared.some(block => !isCheckpoint(block) && (stringListPayload(block, "steps").length || ["service_demo", "process_state_demo", "checkin_demo", "pv_order_demo", "dispatch_compare_demo", "banker_safety_demo", "relocation_demo", "supplemental_html_demo"].includes(stringPayload(block, "kind") ?? ""))) ? "动手推演" : "图解", number: "", layer: "shared", disclosure: true, blocks: shared.filter(block => !isCheckpoint(block)) },
      { id: "fusion-basics", title: numericLabels.value.basics ?? "可选小检查", number:"", layer:"shared", disclosure:true,
        blocks: numericTasks.value.length ? shared.filter(block => isCheckpoint(block) && !isNumericCheckpoint(block)) : [] },
      { id: "fusion-selfcheck", title: numericTasks.value.length ? numericLabels.value.task_title ?? "课内练习" : "随堂检查", number: "", layer: "shared",
        blocks: shared.filter(block => isCheckpoint(block) && (!numericTasks.value.length || isNumericCheckpoint(block)) && (stringPayload(block, "practice_role") !== "delayed_review" || reviewDue.value)) }
    ].filter(group => group.blocks.length) as ReadingGroup[];
  }
  if (!props.fusionSections) return [{ id: "", title: "", number: "", blocks: props.blocks }];
  return [
    { id: "fusion-mechanism", title: "把机制讲清楚", number: "01", blocks: props.blocks.filter(block => block.block_type !== "example" && !isCheckpoint(block)) },
    { id: "fusion-worked", title: "亲手走通一次", number: "02", blocks: props.blocks.filter(block => block.block_type === "example" && !isCheckpoint(block)) },
    { id: "fusion-selfcheck", title: "检验自己的理解", number: "03", blocks: props.blocks.filter(isCheckpoint) }
  ].filter(group => group.blocks.length);
});

function checkpointPrompt(block: TeachingContentBlock): string {
  return stringPayload(block, "prompt") ?? block.text ?? block.title ?? "随手想一想";
}

function checkpointOptions(
  block: TeachingContentBlock
): Array<{ key: string; text: string }> {
  const candidate = recordPayload(block).options;
  if (Array.isArray(candidate)) {
    return candidate
      .filter((item): item is string => typeof item === "string")
      .map((text, index) => ({ key: String.fromCharCode(65 + index), text }));
  }
  if (!candidate || typeof candidate !== "object") return [];
  return Object.entries(candidate)
    .filter((entry): entry is [string, string] => typeof entry[1] === "string")
    .map(([key, text]) => ({ key, text }));
}

function tableHeaders(block: TeachingContentBlock): string[] {
  const candidate = recordPayload(block).headers;
  return Array.isArray(candidate)
    ? candidate.filter((item): item is string => typeof item === "string")
    : [];
}

function tableRows(block: TeachingContentBlock): string[][] {
  const candidate = recordPayload(block).rows;
  if (!Array.isArray(candidate)) return [];
  return candidate
    .filter((row): row is unknown[] => Array.isArray(row))
    .map((row) => row.map((cell) => String(cell ?? "")));
}

function imageAlt(block: TeachingContentBlock): string {
  return (
    stringPayload(block, "alt_text") ??
    block.title ??
    pathLabels.value.imageAlt
  );
}

function imageCaption(block: TeachingContentBlock): string {
  return (
    stringPayload(block, "caption") ??
    block.title ??
    pathLabels.value.imageCaption
  );
}

function imageState(block: TeachingContentBlock): ImageLoadState {
  return (
    imageStates.value[block.source_id] ?? {
      status: "unavailable",
      objectUrl: null
    }
  );
}

function revokeObjectUrls(states: Record<string, ImageLoadState>): void {
  for (const state of Object.values(states)) {
    if (state.objectUrl) URL.revokeObjectURL(state.objectUrl);
  }
}

async function refreshImages(): Promise<void> {
  const generation = ++loadGeneration;
  const previousStates = imageStates.value;
  const nextStates: Record<string, ImageLoadState> = {};
  const imageBlocks = props.blocks.filter((block) => block.block_type === "image");
  for (const block of imageBlocks) {
    nextStates[block.source_id] = {
      status: block.asset_url ? "loading" : "unavailable",
      objectUrl: null
    };
  }
  imageStates.value = nextStates;
  revokeObjectUrls(previousStates);

  await Promise.all(
    imageBlocks.map(async (block) => {
      if (!block.asset_url) return;
      try {
        const blob = await loadKnowledgePointAsset(
          props.accessToken,
          block.asset_url
        );
        const objectUrl = URL.createObjectURL(blob);
        if (generation !== loadGeneration) {
          URL.revokeObjectURL(objectUrl);
          return;
        }
        imageStates.value = {
          ...imageStates.value,
          [block.source_id]: { status: "ready", objectUrl }
        };
      } catch {
        if (generation !== loadGeneration) return;
        imageStates.value = {
          ...imageStates.value,
          [block.source_id]: { status: "unavailable", objectUrl: null }
        };
      }
    })
  );
}

watch(
  () => [
    props.accessToken,
    props.blocks
      .map((block) => `${block.source_id}:${block.asset_url ?? ""}`)
      .join("|")
  ],
  refreshImages,
  { immediate: true }
);

onBeforeUnmount(() => {
  window.removeEventListener("message", resizeSupplementalFrame);
  checkpointGeneration++;
  window.clearTimeout(reviewTimer);
  loadGeneration += 1;
  revokeObjectUrls(imageStates.value);
});
</script>

<template>
  <section
    ref="readingRoot"
    class="original-teaching-content"
    :class="{ 'editorial-lesson-card': hasReadingLayers }"
    :id="fusionSections && pathType === 'exam_408' ? 'exam408-content-title' : undefined"
    data-original-teaching-content
    :aria-label="pathLabels.ariaLabel"
  >
    <div v-if="hasReadingLayers" class="editorial-reader-bar">
      <div class="lesson-reading-tabs" role="tablist" aria-label="阅读方式" @keydown="changeReadingMode">
        <button v-for="mode in (['brief', 'detail'] as const)" :id="`reading-${mode}-tab`" :key="mode" type="button" role="tab" :aria-selected="readingMode === mode" :aria-controls="`reading-${mode}`" :tabindex="readingMode === mode ? 0 : -1" @click="selectReadingMode(mode)">{{ mode === 'brief' ? '知识提要' : '讲透一点' }}</button>
      </div>
      <slot name="reading-tools" />
    </div>
    <header v-if="!fusionSections && !hasReadingLayers" class="original-teaching-heading">
      <p class="route-kicker">{{ pathLabels.kicker }}</p>
      <h3 :id="pathType === 'exam_408' ? 'exam408-content-title' : undefined" tabindex="-1">课程讲解</h3>
    </header>

    <p v-if="!blocks.length" class="teaching-content-empty" role="status">
      当前原创教学内容尚未通过核验，系统不会拿旧版本来凑数。
    </p>
    <p v-if="checkpointScope && !hasReadingLayers" class="fusion-checkpoint-note">课内练习 · 不计入阶段成绩</p>
    <p v-if="checkpointErrors._progress" role="status">{{ checkpointErrors._progress }}</p>
    <p v-if="checkpointStorageUnavailable" role="status">浏览器未能保存自查，当前作答仍可继续，刷新后可能需要重新选择。</p>

    <component :is="group.disclosure ? 'details' : 'section'" v-for="group in readingGroups" :id="group.layer && group.layer !== 'shared' ? group.id : undefined" :key="group.id" :open="group.disclosure && group.id !== 'fusion-basics' ? labOpen : undefined" @toggle="group.disclosure && group.id !== 'fusion-basics' && (labOpen = ($event.target as HTMLDetailsElement).open)" v-show="!group.layer || group.layer === 'shared' || group.layer === readingMode" class="fusion-reading-section" :class="{ 'editorial-prose': group.layer === 'brief' || group.layer === 'detail', 'editorial-lab': group.disclosure, 'editorial-checkpoints': hasReadingLayers && group.id === 'fusion-selfcheck' }" :role="group.layer && group.layer !== 'shared' ? 'tabpanel' : undefined" :aria-labelledby="group.layer && group.layer !== 'shared' ? `${group.id}-tab` : group.title ? `${group.id}-title` : undefined" :tabindex="group.layer && group.layer !== 'shared' ? 0 : undefined">
    <summary v-if="group.disclosure" :id="`${group.id}-title`">{{ group.title }}</summary>
    <h3 v-else-if="group.title" :id="`${group.id}-title`" tabindex="-1" class="fusion-section-title"><span v-if="group.number">{{ group.number }}</span>{{ group.title }}</h3>
    <section
      v-for="block in group.blocks"
      :key="block.source_id"
      :id="`teaching-block-${block.source_id}`"
      class="teaching-block"
      :class="`teaching-block-${block.block_type}`"
      data-teaching-block
      :data-block-kind="isCheckpoint(block) ? 'checkpoint' : 'exposition'"
      :data-dispatch-lab="dispatchSource === block || dispatchImage(block) || stringPayload(block, 'kind') === 'dispatch_compare_demo' || undefined"
      :data-block-type="block.block_type"
      v-show="!isNumericCheckpoint(block) || block.source_id === activeNumericTask?.source_id"
    >
      <a v-if="activeRemediation?.target === block.source_id" class="remediation-return learning-link" :href="`#teaching-block-${encodeURIComponent(activeRemediation.from)}`" @click="returnToCheckpoint">← {{ activeRemediation.label }}</a>
      <template v-if="block.block_type === 'heading'">
        <h3>{{ block.title ?? block.text }}</h3>
      </template>

      <p v-else-if="block.block_type === 'paragraph'" class="teaching-prose">
        <component v-for="(part, index) in editorialText(block.source_id, block.text, recordPayload(block).emphasis)" :is="part.tag" :key="index" :class="{ 'editorial-emphasis': part.tag === 'strong' }">{{ part.text }}</component>
      </p>

      <template v-else-if="block.block_type === 'definition'">
        <p v-if="!hasReadingLayers" class="teaching-block-label">定义</p>
        <h4 v-if="block.title">{{ block.title }}</h4>
        <p>{{ block.text }}</p>
      </template>

      <ul v-else-if="block.block_type === 'bullet_list'">
        <li v-for="item in listItems(block)" :key="item"><component v-for="(part, index) in editorialText(block.source_id, item, recordPayload(block).emphasis)" :is="part.tag" :key="index" :class="{ 'editorial-emphasis': part.tag === 'strong' }">{{ part.text }}</component></li>
      </ul>

      <ol v-else-if="block.block_type === 'numbered_list'">
        <li v-for="item in listItems(block)" :key="item"><component v-for="(part, index) in editorialText(block.source_id, item, recordPayload(block).emphasis)" :is="part.tag" :key="index" :class="{ 'editorial-emphasis': part.tag === 'strong' }">{{ part.text }}</component></li>
      </ol>

      <div v-else-if="block.block_type === 'formula'" class="teaching-formula">{{ block.text }}</div>

      <template v-else-if="block.block_type === 'example'">
        <SaveVideoDemo v-if="stringPayload(block, 'kind') === 'service_demo'" :active="labOpen && !focused" />
        <ProcessStateTrace v-else-if="stringPayload(block, 'kind') === 'process_state_demo'" />
        <iframe v-else-if="stringPayload(block, 'kind') === 'checkin_demo'" ref="supplementalFrames" data-host-motion="true" @load="syncSupplementalMotion" class="checkin-html-demo" :src="checkinDemoUrl" title="两个检票入口的计数推演" sandbox="allow-scripts" referrerpolicy="no-referrer" />
        <iframe v-else-if="stringPayload(block, 'kind') === 'pv_order_demo'" ref="supplementalFrames" data-host-motion="true" @load="syncSupplementalMotion" class="pv-order-html-demo" :src="pvOrderDemoUrl" title="一个信号量的两种执行顺序" sandbox="allow-scripts" referrerpolicy="no-referrer" />
        <iframe v-else-if="stringPayload(block, 'kind') === 'dispatch_compare_demo'" ref="supplementalFrames" data-host-motion="true" @load="syncSupplementalMotion" class="dispatch-html-demo" :src="dispatchDemoUrl" title="三种调度规则的逐次对比" sandbox="allow-scripts" referrerpolicy="no-referrer" />
        <iframe v-else-if="stringPayload(block, 'kind') === 'banker_safety_demo'" ref="supplementalFrames" data-host-motion="true" @load="syncSupplementalMotion" class="banker-html-demo" :src="bankerDemoUrl" title="银行家算法的安全性试算" sandbox="allow-scripts" referrerpolicy="no-referrer" />
        <iframe v-else-if="stringPayload(block, 'kind') === 'relocation_demo'" ref="supplementalFrames" data-host-motion="true" @load="syncSupplementalMotion" class="relocation-html-demo" :src="relocationDemoUrl" title="地址重定位与边界保护" sandbox="allow-scripts" referrerpolicy="no-referrer" />
        <iframe v-else-if="stringPayload(block, 'kind') === 'supplemental_html_demo' && supplementalBlockDemo(block)" ref="supplementalFrames" class="supplemental-html-demo" :data-host-motion="supplementalBlockDemo(block)?.hostMotion || undefined" @load="syncSupplementalMotion" :src="supplementalBlockDemo(block)?.url" :title="supplementalBlockDemo(block)?.title" :style="{ '--demo-height': `${supplementalBlockDemo(block)?.desktopHeight}px`, '--demo-mobile-height': `${supplementalBlockDemo(block)?.mobileHeight}px` }" sandbox="allow-scripts" referrerpolicy="no-referrer" />
        <template v-else-if="isCheckpoint(block)">
          <h4 v-if="block.title">{{ block.title }}</h4>
          <p v-if="stringPayload(block, 'practice_role') === 'delayed_review' && !reviewDue" role="status">
            隔一天，再用一道题检验记忆。{{ reviewAvailableAt ? '首次练习满24小时后，这道题会开放。' : '先完成本课练习，明天再来。' }}
          </p>
          <FormativeCheckpoint
            v-else-if="stringPayload(block, 'assessment_mode') === 'formative_not_graded'"
            :id="block.source_id"
            :show-boundary-note="false"
            :prompt="checkpointPrompt(block)"
            :options="checkpointOptions(block)"
            :answer="stringPayload(block, 'reference_answer') ?? stringPayload(block, 'answer') ?? '请结合解析核对'"
            :answer-key="stringPayload(block, 'answer_key')"
            :analysis="checkpointAnalysis(block)"
            :hints="stringListPayload(block, 'hints')"
            :remediation="stringPayload(block, 'remediation')"
            :explanation="stringPayload(block, 'explanation')"
            :response="checkpointResponses[block.source_id]"
            :result="savedCheckpoints[block.source_id]"
            :saving="checkpointSaving[block.source_id]"
            :save-error="checkpointErrors[block.source_id]"
            :fields="isNumericCheckpoint(block) ? numericFields(block) : undefined"
            :labels="isNumericCheckpoint(block) ? numericLabels : undefined"
            :givens="isNumericCheckpoint(block) ? inputTable(block) ?? undefined : undefined"
            :remediation-targets="isNumericCheckpoint(block) ? numericRemediationLinks(block) : undefined"
            @change="rememberCheckpoint(block, $event)"
            @submit="saveCheckpoint(block, $event)"
            @retry="saveCheckpoint(block, checkpointResponses[block.source_id]!)"
            @remediate="followRemediation(block, $event)"
          />
          <template v-else>
            <p class="teaching-checkpoint-prompt">{{ checkpointPrompt(block) }}</p>
            <ol v-if="checkpointOptions(block).length" class="teaching-checkpoint-options">
              <li v-for="option in checkpointOptions(block)" :key="option.key">
                <strong>{{ option.key }}.</strong> {{ option.text }}
              </li>
            </ol>
            <details class="teaching-checkpoint-answer" data-testid="teaching-checkpoint">
              <summary>查看答案与解释</summary>
              <div>
                <p><strong>答案：</strong>{{ stringPayload(block, "answer") }}</p>
                <p v-if="stringPayload(block, 'explanation')">{{ stringPayload(block, "explanation") }}</p>
              </div>
            </details>
          </template>
          <aside v-if="intervention?.block===block.source_id" class="practice-nudge">
            <strong>助教建议</strong>
            <button type="button" @click="takeHelp">{{intervention.label}} →</button>
            <button type="button" @click="pauseHelp">暂停 24 小时</button>
            <small role="status">{{offerWarning || "只准备问题草稿，不附作答，不自动发送。"}}</small>
          </aside>
          <a v-if="savedCheckpoints[block.source_id]?.correct === false && remediationTarget(block)"
            :href="`#teaching-block-${encodeURIComponent(remediationTarget(block)!)}`"
            class="learning-link" @click="followRemediation(block)">{{ stringPayload(block, 'remediation_label') ?? '回到这道题所需的机制说明' }} →</a>
        </template>
        <template v-else>
          <p v-if="!hasReadingLayers" class="teaching-block-label">例题与情境</p>
          <h4 v-if="block.title">{{ block.title }}</h4>
          <p>{{ block.text }}</p>
          <div v-if="inputTable(block)" class="teaching-input-table-wrap">
            <table class="teaching-input-table">
              <caption>{{ inputTable(block)!.caption }}</caption>
              <thead><tr><th v-for="header in inputTable(block)!.headers" :key="header" scope="col">{{ header }}</th></tr></thead>
              <tbody><tr v-for="(row, index) in inputTable(block)!.rows" :key="index"><td v-for="(cell, column) in row" :key="column">{{ cell }}</td></tr></tbody>
            </table>
          </div>
          <p v-if="stringPayload(block, 'clue')">
            <strong>题眼：</strong>{{ withoutLeadingLabel(block, "clue", "题眼") }}
          </p>
          <div v-if="interactiveExamples && stringListPayload(block, 'steps').length" class="example-step-controls">
            <button type="button" :disabled="exampleComplete(block)" @click="exampleSteps[block.source_id] = (exampleSteps[block.source_id] ?? 0) + 1">{{ (exampleSteps[block.source_id] ?? 0) === 0 ? '开始推演' : '展开下一步' }}</button>
            <button type="button" :disabled="exampleComplete(block)" @click="exampleSteps[block.source_id] = stringListPayload(block, 'steps').length">查看完整过程</button>
            <button v-if="(exampleSteps[block.source_id] ?? 0) > 0" type="button" @click="exampleSteps[block.source_id] = 0">重新推演</button>
            <span aria-live="polite">{{ visibleSteps(block).length }} / {{ stringListPayload(block, 'steps').length }} 步</span>
          </div>
          <ol v-if="visibleSteps(block).length" aria-live="polite">
            <li
              v-for="step in visibleSteps(block)"
              :key="step"
            >
              {{ step }}
            </li>
          </ol>
          <p v-if="stringPayload(block, 'conclusion') && exampleComplete(block)">
            <strong>结论：</strong>{{ withoutLeadingLabel(block, "conclusion", "结论") }}
          </p>
          <details v-if="dispatchSource === block" class="cpu-dispatch" @toggle="dispatchOpened ||= ($event.target as HTMLDetailsElement).open">
            <summary>用这四个作业试一遍 · FCFS、SJF、HRRN</summary>
            <iframe v-if="dispatchOpened" ref="supplementalFrames" data-host-motion="true"
              @load="syncSupplementalMotion" class="dispatch-html-demo" :src="dispatchDemoUrl"
              title="三种调度规则的逐次对比" sandbox="allow-scripts" referrerpolicy="no-referrer" />
          </details>
        </template>
      </template>

      <template v-else-if="block.block_type === 'exam_tip'">
        <p class="teaching-block-label">{{ pathType === "exam_408" ? "考研提示" : "期末拿分提示" }}</p>
        <h4 v-if="block.title">{{ block.title }}</h4>
        <p>{{ block.text }}</p>
      </template>

      <template v-else-if="block.block_type === 'warning'">
        <p class="teaching-block-label">易错警示</p>
        <h4 v-if="block.title">{{ block.title }}</h4>
        <p>{{ block.text }}</p>
      </template>

      <figure v-else-if="block.block_type === 'image'" :class="{ 'cpu-figure-wrap':dispatchImage(block) }">
        <template v-if="dispatchImage(block)">
          <DispatchFigure v-show="!originalDispatch" @inspect="emit('inspectDispatch',$event)" />
          <div class="dispatch-figure-actions">
            <button type="button" :aria-pressed="originalDispatch" @click="originalDispatch=!originalDispatch">
              {{ originalDispatch ? "回到交互图" : "切换到原图" }}
            </button>
            <a :href="imageState(block).objectUrl!" target="_blank" rel="noopener noreferrer">查看高清原图 ↗</a>
          </div>
        </template>
        <a
          v-if="imageState(block).status === 'ready' && imageState(block).objectUrl"
          v-show="!dispatchImage(block) || originalDispatch"
          :href="imageState(block).objectUrl ?? undefined"
          target="_blank"
          rel="noopener noreferrer"
          :aria-label="`查看原图：${imageAlt(block)}`"
        >
          <img
            :src="imageState(block).objectUrl ?? undefined"
            :alt="imageAlt(block)"
            loading="lazy"
            decoding="async"
          />
          <span class="teaching-image-open-hint">点开看高清原图</span>
        </a>
        <p
          v-else-if="imageState(block).status === 'loading'"
          class="teaching-image-state"
          data-image-state="loading"
          role="status"
        >
          正在安全读取原创插图…
        </p>
        <div
          v-else
          class="teaching-image-state teaching-image-unavailable"
          data-image-state="unavailable"
          role="status"
        >
          <strong>插图待核验</strong>
          <span>当前插图不可用，系统不会显示破损图片或跨版本替代图。</span>
        </div>
        <figcaption>
          <span>{{ imageCaption(block) }}</span>
          <small v-if="!hasReadingLayers">{{ visibleSource(block.source_reference) }}</small>
        </figcaption>
      </figure>

      <div v-else-if="block.block_type === 'table'" class="teaching-table-scroll" tabindex="0" :aria-label="`${block.title ?? '知识对照表'}，可横向滚动`">
        <span class="table-scroll-hint">窄屏可左右滚动 ↔</span>
        <table>
          <caption>{{ block.title ?? "知识对照表" }}</caption>
          <thead v-if="tableHeaders(block).length">
            <tr>
              <th v-for="header in tableHeaders(block)" :key="header" scope="col">
                {{ header }}
              </th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(row, rowIndex) in tableRows(block)" :key="rowIndex">
              <td v-for="(cell, cellIndex) in row" :key="cellIndex">{{ cell }}</td>
            </tr>
          </tbody>
        </table>
      </div>

      <template v-else-if="block.block_type === 'summary'">
        <p class="teaching-block-label">本节小结</p>
        <h4 v-if="block.title">{{ block.title }}</h4>
        <p>{{ block.text }}</p>
        <ul v-if="listItems(block).length">
          <li v-for="item in listItems(block)" :key="item">{{ item }}</li>
        </ul>
      </template>

      <p v-if="block.block_type !== 'image' && pathType !== 'exam_408' && !fusionSections" class="teaching-block-source">
        {{ visibleSource(block.source_reference) }}
      </p>
    </section>
    </component>
    <details v-if="!sharedHelp && checkpointScope && !hasReadingLayers" class="learning-context-details"><summary>课内练习与保存</summary><p>{{ practiceHelp }}</p></details>
    <p v-if="lessonEndNote" class="lesson-end-note" role="status">{{ lessonEndNote }}</p>
    <section v-if="numericTasks.length" class="numeric-practice-next" aria-label="继续练习与记录">
      <p v-if="historyLoading" role="status">{{ numericLabels.loading_record }}</p>
      <p v-else-if="activeNumericTask && numericPreviouslyAnswered(activeNumericTask) && !checkpointResponses[activeNumericTask.source_id]?.submitted" role="status">{{ numericLabels.seen_problem }}</p>
      <template v-if="numericContinuationAvailable">
          <button v-if="nextNumericTask" type="button" class="learning-link numeric-next-button" @click="chooseNextNumericTask">{{ numericLabels.new_problem }} →</button>
          <p v-else-if="!historyLoading && !historyIncomplete && !checkpointErrors._progress" role="status">{{ numericLabels.pool_exhausted }}</p>
          <p>{{ numericLabels.copy_help }}</p>
          <button type="button" class="learning-link numeric-next-button" @click="copyNumericHelp">{{ numericLabels.copy_help_button }}</button>
          <p v-if="copiedHelp" role="status">{{ copiedHelp }}</p>
      </template>
      <details v-if="checkpointHistory.length || historyIncomplete" class="numeric-practice-history" @toggle="($event.target as HTMLDetailsElement).open && refreshPracticeHistory()">
        <summary>{{ numericLabels.history }} · {{ Math.min(20, historyTotal) }}</summary>
        <p>{{ numericLabels.history_recent }}</p>
        <p v-if="historyIncomplete" role="status">{{ numericLabels.history_incomplete }}</p>
        <ol><li v-for="item in checkpointHistory" :key="item.result.event_id">
          <p><time>{{ new Date(item.result.submitted_at).toLocaleString() }}</time> · {{ props.blocks.find(block => block.source_id === item.result.block_source_id)?.title ?? '之前的课内练习' }}<span v-if="item.content_version_id !== checkpointContext?.content_version_id"> · 之前学习时的记录</span></p>
          <p>{{ item.result.correct === true ? (item.result.independent ? numericLabels.history_unassisted : '这次答对，已记录使用过的帮助或同题重做') : item.result.correct === false ? '这次答错，作答已保留' : '已保留自己的判断' }}</p>
          <details><summary>查看自己的作答</summary><p>{{ historyAnswer(item.result) }}</p></details>
        </li></ol>
      </details>
    </section>
    <details v-if="(pathType === 'exam_408' || fusionSections) && sourceReferences.length" class="teaching-source-index" data-ui-key="lesson-sources">
      <summary>查看本课内容来源</summary>
      <ul><li v-for="source in sourceReferences" :key="source">{{ source }}</li></ul>
    </details>
  </section>
</template>
<style scoped>
.teaching-block[data-block-kind="checkpoint"] { --cp-accent:#2845ce; --cp-tint:#e6ebfe; --cp-line:#dfe3f0 }
.teaching-block .teaching-checkpoint-prompt,
.teaching-block :deep(.formative-checkpoint legend) { color:#1e233b }
.fusion-reading-section[role="tabpanel"] { scroll-margin-top: 140px; }
.remediation-return { display: inline-block; margin-bottom: 1rem; }
.lesson-end-note { padding: 1rem 0; font-size: .9em; line-height: 1.8; color: var(--muted); }
.numeric-practice-next { margin-block: 1rem 2rem; line-height: 1.75; }
.numeric-next-button { display: inline-block; min-height: 44px; padding: .65rem 1rem; border: 1px solid var(--line); border-radius: .5rem; background: var(--panel); font: inherit; cursor: pointer; }
.numeric-practice-history { margin-top: 1.5rem; border-top: 1px solid var(--line); padding-top: 1rem; }
.numeric-practice-history summary { cursor: pointer; }
.numeric-practice-history ol { padding-left: 1.5rem; }
.numeric-practice-history li { padding-block: .5rem; overflow-wrap: anywhere; }
.supplemental-html-demo { display: block; width: 100%; height: var(--demo-height); border: 0; }
@media (max-width: 640px) { .supplemental-html-demo { height: var(--demo-mobile-height); } }
.checkin-html-demo { display: block; width: 100%; height: 940px; border: 0; }
.pv-order-html-demo { display: block; width: 100%; height: 720px; border: 0; }
.dispatch-html-demo, .relocation-html-demo { display: block; width: 100%; height: 1100px; border: 0; }
.banker-html-demo { display: block; width: 100%; height: 900px; border: 0; }
@media (max-width: 600px) {
  .dispatch-html-demo, .relocation-html-demo { height: 1300px; }
}
@media (max-width: 640px) { .banker-html-demo { height: 1400px; } }
@media (max-width: 600px) { .pv-order-html-demo { height: 900px; } }
@media (max-width: 600px) { .checkin-html-demo { height: 1050px; } }
@media (max-width: 360px) { .checkin-html-demo { height: 1210px; } }
.teaching-input-table-wrap { max-width: 100%; overflow-x: auto; margin-block: 1rem; }
.teaching-input-table { border-collapse: collapse; width: 100%; color: var(--ink); background: var(--panel); }
.teaching-input-table caption { text-align: left; padding-block: .5rem; }
.teaching-input-table th, .teaching-input-table td { border: 1px solid var(--line); padding: .6rem; text-align: left; }
.teaching-input-table td { white-space: nowrap; }
.teaching-input-table th { background: var(--paper); font-size: .85em; }
.teaching-input-table th:first-child { white-space: nowrap; }
.practice-nudge{display:flex;gap:6px 12px;align-items:center;flex-wrap:wrap;border-radius:14px;padding:12px 16px;margin-top:14px;background:#eef5ff;color:#212842}
.practice-nudge strong{font-size:15px}
.practice-nudge button{font:600 14px/1.55 var(--ui-font);background:#fff;border:1px solid #c8d5ec;color:#2841b4;padding:9px 12px;min-height:44px;border-radius:12px}
.practice-nudge button+button{margin-left:auto;color:#535c73;background:transparent;border:0}
.practice-nudge small{flex-basis:100%;font-size:13px}
</style>
