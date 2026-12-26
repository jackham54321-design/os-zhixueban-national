<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from "vue";
import { isSameUserTokenRotation } from "../authSession";
import { useCourseAgentContext } from "../courseAgentContext";
import { onBeforeRouteLeave, onBeforeRouteUpdate, useRoute, useRouter } from "vue-router";
import { registerAppLeaveGuard } from "../appLeaveGuard";
import { studioEnabled, useMotionMode } from "../motionStudio";
import {
  ApiError, createExamTrainingAttempt, listExamTrainingAttempts,
  loadExamTrainingAttempt, loadExamTrainingCatalog, loadExamTrainingFeedback,
  loadExamProgramVerification,
  markExamTrainingReferenceViewed,
  requestExamTrainingFeedback, saveExamTrainingDraft, selfReviewExamTraining,
  submitExamTraining,
  type ExamPartResponse, type ExamTrainingAttempt, type ExamTrainingAttemptSummary,
  type ExamTrainingCatalog, type ExamTrainingFeedback, type ExamTrainingResponse,
  type ExamProgramVerification
} from "../api";
import ExamTrainingPrompt from "./ExamTrainingPrompt.vue";
import ExamProgramVerificationView from "./ExamProgramVerification.vue";
import "../exam408Learning.css";
import "../exam408Training.css";

const props = defineProps<{ accessToken: string; refreshKey?: number }>();
const route = useRoute(); const router = useRouter();
const courseId = computed(() => typeof route.query.courseId === "string" ? route.query.courseId : "");
const requestedAttempt = computed(() => typeof route.query.attempt === "string" ? route.query.attempt : "");
const requestedQuestion = computed(() => typeof route.query.question === "string" ? route.query.question : "");
const requestedRetry = computed(() => typeof route.query.retryOf === "string" ? route.query.retryOf : "");
const catalog = ref<ExamTrainingCatalog | null>(null);
const savedAttempts = ref<ExamTrainingAttemptSummary[]>([]);
const historyUnavailable = ref(false);
let historyRequest = 0;
const attempt = ref<ExamTrainingAttempt | null>(null);
const selectedSourceId = ref("");
const selectedMode = ref<"year" | "topic">("year");
const selectedYear = ref(2026); const selectedTopic = ref("");
const selectedType = ref<"all" | "single_choice" | "comprehensive">("all");
const selectedAnswerStatus = ref<"all" | "verified" | "disputed">("all");
const loading = ref(false); const busy = ref(false);
const error = ref<string | null>(null); const notice = ref("");
const conflict = ref(false); const heading = ref<HTMLElement | null>(null);
const motionMode=useMotionMode();
async function revealTrainingQuestion() {
  await nextTick();
  const title=heading.value;
  if (!title || !studioEnabled) return;
  title.focus({preventScroll:true});
  const layout=title.closest<HTMLElement>(".exam-training-layout");
  const active=layout?.querySelector<HTMLElement>('[aria-current="step"]');
  active?.scrollIntoView?.({inline:"nearest",block:"nearest",behavior:"auto"});
  layout?.scrollIntoView?.({block:"start",behavior:motionMode.value==="immersive"?"smooth":"auto"});
}
const forms = ref<Record<string, { response: ExamTrainingResponse; skipped: boolean }>>({});
const dirty = ref<Record<string, boolean>>({});
const selectedSubmissionId = ref(""); const referenceOpen = ref(false);
type SelfReview = { note: string; marked_comp: boolean };
// Keep edits in this attempt only. One submission can cover several questions.
const reviewDrafts = ref(new Map<string, SelfReview>());
const reviewNotice = ref("");
const reviewKey = (submissionId: string, sourceId: string) => JSON.stringify([submissionId, sourceId]);
const feedback = ref<ExamTrainingFeedback | null>(null);
const verification = ref<ExamProgramVerification | null>(null);
const verifying = ref(false);
let verificationSequence = 0;
const feedbackRequestIds = new Map<string, string>();
const submitRequestIds = new Map<string, string>();
let generation = 0;
const years = computed(() => [...new Set(catalog.value?.questions.map(q => q.year) ?? [])].sort((a, b) => b - a));
const topics = computed(() => [...new Set(catalog.value?.questions.map(q => q.topic).filter((t): t is string => Boolean(t)) ?? [])]);
const frequencyTopics = computed(() => [...new Set(catalog.value?.frequency_windows?.flatMap(window => window.topic_counts.map(item => item.topic)) ?? [])]);
const selectedQuestionCount = computed(() => catalog.value?.questions.filter(q =>
  (selectedMode.value === "year" ? q.year === selectedYear.value : q.topic === selectedTopic.value) &&
  (selectedType.value === "all" || q.question_type === selectedType.value) &&
  (selectedAnswerStatus.value === "all" || q.answer_status === selectedAnswerStatus.value)
).length ?? 0);
const question = computed(() => attempt.value?.questions.find(q => q.source_id === selectedSourceId.value) ?? null);
const historical = computed(() => attempt.value?.is_historical === true || attempt.value?.read_only === true ||
  Boolean(attempt.value && catalog.value && attempt.value.content_version_id !== catalog.value.content_version_id));
const hasDirty = computed(() => reviewDrafts.value.size > 0 || Object.values(dirty.value).some(Boolean));
const form = computed(() => forms.value[selectedSourceId.value]);
const submissions = computed(() => attempt.value?.submissions.filter(s => s.result.questions.some(q => q.source_id === selectedSourceId.value)) ?? []);
const submission = computed(() => submissions.value.find(s => s.id === selectedSubmissionId.value) ?? submissions.value.at(-1) ?? null);
const currentReviewKey = computed(() => reviewKey(submission.value?.id ?? "", selectedSourceId.value));
const savedReview = computed(() => submission.value?.self_reviews?.[selectedSourceId.value] ?? { note: "", marked_comp: false });
const review = computed(() => reviewDrafts.value.get(currentReviewKey.value) ?? savedReview.value);
function editReview(change: Partial<SelfReview>) {
  if (!submission.value || busy.value || historical.value) return;
  reviewNotice.value = "";
  const next = { ...review.value, ...change };
  if (next.note === savedReview.value.note && next.marked_comp === savedReview.value.marked_comp) {
    reviewDrafts.value.delete(currentReviewKey.value);
  } else reviewDrafts.value.set(currentReviewKey.value, next);
}
function hasReviewDraft(sourceId: string) {
  return reviewDrafts.value.size > 0 && attempt.value?.submissions.some(s => reviewDrafts.value.has(reviewKey(s.id, sourceId)));
}
const result = computed(() => submission.value?.result.questions.find(q => q.source_id === selectedSourceId.value) ?? null);
const canSubmit = computed(() => {
  const q = question.value; const f = form.value;
  if (!q || !f || historical.value) return false;
  if (f.skipped) return true;
  if (q.question_type === "single_choice") return typeof f.response === "string" && Boolean(q.options?.[f.response]);
  if (!f.response || typeof f.response !== "object" || !q.parts.length) return false;
  const answers = f.response;
  return q.parts.every(p => answers[String(p.number)]?.skipped || Boolean(answers[String(p.number)]?.response?.trim()));
});
const aiEnabled = computed(() => catalog.value?.exam_feedback_enabled === true && !historical.value && question.value?.answer_status !== "disputed");
const verificationParts = computed(() => question.value?.verification_parts ?? []);
const aiPoint = computed(() => feedback.value?.result?.publication_policy === "exam-program-verification-v1" &&
  feedback.value.result.model_text_published === false
  ? feedback.value.result.points.find(p => p.source_id === selectedSourceId.value) : undefined);
const verifiedQuestion = computed(() => verification.value?.submission_id === submission.value?.id
  ? verification.value?.questions.find(q => q.source_id === selectedSourceId.value) : undefined);
useCourseAgentContext(() => courseId.value ? {
  label: historical.value ? '408历史作答 · 只读回看' : '408真题训练',
  page: { course_id: courseId.value, path_type: 'exam_408',
    content_version_id: catalog.value?.content_version_id,
    ...(!historical.value && question.value ? { exam_question_id: question.value.source_id } : {}) },
  ...(!historical.value && question.value ? { getSharedAnswer: () => {
    const response = form.value?.response;
    return typeof response === 'string' ? response : Object.entries(response ?? {}).map(([n, part]) =>
      `第${n}问：${part.skipped ? '跳过' : part.response}`).join('\n');
  } } : {})
} : null);
const storedFeedback = computed(() => submission.value?.feedback_interactions?.find(item => item.status === "completed" && item.source_ids.includes(selectedSourceId.value)));

function message(caught: unknown): string {
  if (caught instanceof ApiError) {
    if (caught.code === "draft_revision_conflict") return "另一处已经更新这份草稿。本页文字仍保留，请先核对服务器版本，不能直接覆盖。";
    if (caught.code === "content_generation_changed") return "课程已切换版本。旧记录可回看，请返回目录创建当前版本练习。";
    if (caught.code === "exam_feedback_disabled") return "点评暂不可用；你的作答已保留，可继续查看解析和自评。";
    if (caught.code === "exam_feedback_quota_exceeded") return "今日点评额度已用完。已保存的点评仍可回看，请稍后再试。";
    if (caught.code === "feedback_material_unavailable") return "这次提交的图示语义或参考材料尚未核准，不能请求点评。旧作答仍保留，可继续自行复盘。";
    if (caught.code === "feedback_request_superseded") return "这次点评请求已被后续请求接替。请读取已保存的状态，不会用旧响应覆盖新结果。";
    if (["pilot_consent_required", "pilot_consent_withdrawn", "invalid_access_token"].includes(caught.code)) return "当前登录或同意状态已失效，请重新登录并确认学习权限。";
    if (caught.status === 422) return "请完成每个分问，或明确勾选“不会／跳过”，再提交当前题。";
  }
  return "请求未完成，文字仍在本页。请检查网络后重试；重复提交使用同一请求标识。";
}
function requestId(map: Map<string, string>, key: string): string {
  const existing = map.get(key); if (existing) return existing;
  const value = crypto.randomUUID(); map.set(key, value); return value;
}
function initialize(loaded: ExamTrainingAttempt, requestedId?: string): void {
  if (loaded.course_id !== courseId.value || (requestedId && loaded.id !== requestedId)) {
    throw new Error("练习与当前课程或练习编号不一致。");
  }
  reviewDrafts.value.clear();
  attempt.value = loaded; forms.value = {}; dirty.value = {};
  for (const q of loaded.questions) {
    const draft = loaded.drafts.find(d => d.source_id === q.source_id);
    const response = q.question_type === "comprehensive"
      ? Object.fromEntries(q.parts.map(p => {
        const item = draft?.response && typeof draft.response === "object" ? draft.response[String(p.number)] : undefined;
        return [String(p.number), { response: typeof item?.response === "string" ? item.response : "", skipped: item?.skipped === true }];
      })) : typeof draft?.response === "string" ? draft.response : "";
    forms.value[q.source_id] = { response, skipped: draft?.skipped === true };
  }
  const target = typeof route.query.question === "string" ? route.query.question : selectedSourceId.value;
  selectedSourceId.value = loaded.questions.some(q => q.source_id === target) ? target : loaded.questions[0]?.source_id ?? "";
  selectedSubmissionId.value = ""; referenceOpen.value = false; feedback.value = null; conflict.value = false;
}
function partResponse(number: number): ExamPartResponse {
  const response = form.value?.response;
  return response && typeof response === "object" ? response[String(number)] ?? { response: "", skipped: false } : { response: "", skipped: false };
}
function editPart(number: number, property: "response" | "skipped", value: string | boolean): void {
  if (!form.value || historical.value || busy.value) return;
  const previous = form.value.response && typeof form.value.response === "object" ? form.value.response : {};
  form.value.response = { ...previous, [String(number)]: { ...partResponse(number), [property]: value } };
  dirty.value[selectedSourceId.value] = true;
}
function editChoice(value: string): void {
  if (!form.value) return;
  form.value.response = value; form.value.skipped = false; dirty.value[selectedSourceId.value] = true;
}
function editSkip(value: boolean): void {
  if (!form.value) return;
  form.value.skipped = value; dirty.value[selectedSourceId.value] = true;
}
async function chooseQuestion(sourceId: string): Promise<void> {
  if (sourceId === selectedSourceId.value && studioEnabled) {
    await revealTrainingQuestion();
    return;
  }
  selectedSourceId.value = sourceId; selectedSubmissionId.value = "";
  referenceOpen.value = false; feedback.value = null;
  notice.value = "";
  await router.replace({ query: { ...route.query, question: sourceId }, hash: "" });
  if(studioEnabled) await revealTrainingQuestion();
  else { await nextTick(); heading.value?.focus(); }
}
async function refresh(): Promise<void> {
  historyRequest++;
  reviewDrafts.value.clear();
  const current = ++generation; loading.value = true; error.value = null;
  busy.value = false; notice.value = ""; feedback.value = null; referenceOpen.value = false;
  catalog.value = null; savedAttempts.value = []; attempt.value = null; forms.value = {}; dirty.value = {};
  try {
    historyUnavailable.value = false;
    if (!courseId.value) { error.value = "缺少课程信息，请从 408 课程目录进入。"; return; }
    const [loaded, history] = await Promise.all([
      loadExamTrainingCatalog(props.accessToken, courseId.value),
      listExamTrainingAttempts(props.accessToken, courseId.value).catch(caught => {
        if (caught instanceof ApiError && caught.status > 0 && caught.status < 500) throw caught;
        return null;
      })
    ]);
    if (generation !== current) return;
    catalog.value = loaded; savedAttempts.value = history?.items ?? [];
    historyUnavailable.value = !history;
    selectedYear.value = years.value[0] ?? 2026; selectedTopic.value = topics.value[0] ?? "";
    const id = requestedAttempt.value;
    if (id) {
      const loadedAttempt = await loadExamTrainingAttempt(props.accessToken, id);
      if (generation === current) initialize(loadedAttempt, id);
    }
  } catch (caught) {
    if (generation === current) error.value = caught instanceof ApiError && [401,403].includes(caught.status)
      ? "暂时无法访问这份练习，请核对登录状态和课程权限。"
      : "练习暂时无法读取，请检查网络后重试。";
  }
  finally { if (generation === current) loading.value = false; }
}
async function synchronizeAttempt(id: string): Promise<void> {
  if (!catalog.value || attempt.value?.id === id) return;
  reviewDrafts.value.clear();
  const current = ++generation;
  busy.value = false;
  attempt.value = null; forms.value = {}; dirty.value = {}; selectedSourceId.value = "";
  selectedSubmissionId.value = ""; referenceOpen.value = false; feedback.value = null;
  if (!id) {
    loading.value = false;
    return;
  }
  loading.value = true; error.value = null;
  try {
    const loaded = await loadExamTrainingAttempt(props.accessToken, id);
    if (current !== generation) return;
    initialize(loaded, id);
  } catch (caught) {
    if (current === generation) {
      attempt.value = null; forms.value = {}; dirty.value = {}; selectedSourceId.value = "";
      error.value = message(caught);
    }
  } finally {
    if (current === generation) loading.value = false;
  }
}
async function begin(sourceId?: string): Promise<void> {
  if (!catalog.value || busy.value || hasDirty.value) return;
  const current = generation; busy.value = true; error.value = null;
  try {
    const previousSubmissionId = sourceId && submission.value?.result.questions.some(q => q.source_id === sourceId)
      ? submission.value.id : sourceId ? requestedRetry.value : "";
    const loaded = await createExamTrainingAttempt(props.accessToken, {
      course_id: courseId.value, content_version_id: catalog.value.content_version_id,
      mode: sourceId ? "question" : selectedMode.value,
      ...(sourceId ? { question_source_id: sourceId } : selectedMode.value === "year" ? { year: selectedYear.value } : { topic: selectedTopic.value }),
      ...(previousSubmissionId ? { retry_of_submission_id: previousSubmissionId } : {}),
      ...(!sourceId && selectedType.value !== "all" ? { question_type: selectedType.value } : {}),
      ...(!sourceId && selectedAnswerStatus.value !== "all" ? { answer_status: selectedAnswerStatus.value } : {})
    });
    if (current !== generation) return;
    initialize(loaded); selectedSourceId.value = sourceId ?? loaded.questions[0]?.source_id ?? "";
    notice.value = "新练习已创建。部分作答可先保存，不会提前释放解析。";
    await router.replace({ query: { ...route.query, attempt: loaded.id, question: selectedSourceId.value || undefined, retryOf: undefined }, hash: "" });
    if(current===generation && studioEnabled) await revealTrainingQuestion();
    if(current===generation) void reloadHistory();
  } catch (caught) { if (current === generation) error.value = message(caught); }
  finally { if (current === generation) busy.value = false; }
}
async function reloadHistory(): Promise<void> {
  const current = ++historyRequest;
  const course = courseId.value, token = props.accessToken;
  const relevant = () => current === historyRequest && course === courseId.value && token === props.accessToken;
  try {
    const history = await listExamTrainingAttempts(token, course);
    if (!relevant()) return;
    savedAttempts.value = history.items;
    historyUnavailable.value = false;
  } catch {
    if (!relevant()) return;
    savedAttempts.value = [];
    historyUnavailable.value = true;
  }
}
async function restore(id: string): Promise<void> {
  if (busy.value || hasDirty.value) return;
  const current = generation; busy.value = true; error.value = null;
  try {
    const loaded = await loadExamTrainingAttempt(props.accessToken, id);
    if (current !== generation) return;
    initialize(loaded, id); notice.value = "已恢复服务器保存的草稿与提交记录。";
    await router.replace({ query: { ...route.query, attempt: id, question: selectedSourceId.value || undefined }, hash: "" });
    if(current===generation && studioEnabled) await revealTrainingQuestion();
  } catch (caught) { if (current === generation) error.value = message(caught); }
  finally { if (current === generation) busy.value = false; }
}
async function save(): Promise<boolean> {
  const a = attempt.value; const q = question.value; const f = form.value;
  if (!a || !q || !f || historical.value || conflict.value) return false;
  const current = generation;
  const response = await saveExamTrainingDraft(props.accessToken, a.id, q.source_id, {
    expected_revision: a.revision, response: f.response, skipped: f.skipped
  });
  if (current !== generation) return false;
  a.revision = response.revision; dirty.value[q.source_id] = false;
  const draft = { source_id: q.source_id, revision: response.revision, response: JSON.parse(JSON.stringify(f.response)) as ExamTrainingResponse, skipped: f.skipped };
  a.drafts = [...a.drafts.filter(d => d.source_id !== q.source_id), draft];
  notice.value = `草稿已保存到账号 · 修订 ${response.revision}。未提交前不会显示解析。`;
  return true;
}
async function saveCurrent(): Promise<void> {
  if (busy.value) return; const current = generation; busy.value = true; error.value = null;
  try { await save(); }
  catch (caught) { if (current === generation) { error.value = message(caught); conflict.value = caught instanceof ApiError && caught.code === "draft_revision_conflict"; } }
  finally { if (current === generation) busy.value = false; }
}
async function submitCurrent(): Promise<void> {
  const a = attempt.value; const q = question.value;
  if (!a || !q || !canSubmit.value || busy.value || conflict.value) return;
  const current = generation; busy.value = true; error.value = null;
  try {
    if ((dirty.value[q.source_id] || !a.drafts.some(d => d.source_id === q.source_id)) && !await save()) return;
    if (current !== generation) return;
    const key = `${a.id}:${a.revision}:${q.source_id}`;
    const submitted = await submitExamTraining(props.accessToken, a.id, {
      expected_revision: a.revision, question_source_ids: [q.source_id]
    }, requestId(submitRequestIds, key));
    if (current !== generation) return;
    const loaded = await loadExamTrainingAttempt(props.accessToken, a.id);
    if (current !== generation) return;
    // Keep other questions' unsaved work; only the server revision/history is authoritative.
    attempt.value = loaded; selectedSubmissionId.value = submitted.submission_id;
    referenceOpen.value = false; feedback.value = null;
    notice.value = "当前题已提交，快照已保留。修改答案可产生新修订；其他未提交题的解析仍锁定。";
  } catch (caught) { if (current === generation) { error.value = message(caught); conflict.value = caught instanceof ApiError && caught.code === "draft_revision_conflict"; } }
  finally { if (current === generation) busy.value = false; }
}
async function inspectConflict(): Promise<void> {
  if (!attempt.value || busy.value) return;
  const currentGeneration = generation; busy.value = true;
  try {
    const current = await loadExamTrainingAttempt(props.accessToken, attempt.value.id);
    if (currentGeneration !== generation) return;
    // Do not silently discard the local draft or overwrite the server.
    notice.value = `服务器现为修订 ${current.revision}；本页停留在修订 ${attempt.value.revision}。请复制需要保留的本页文字，再重新打开此练习。`;
  } catch (caught) { if (currentGeneration === generation) error.value = message(caught); }
  finally { if (currentGeneration === generation) busy.value = false; }
}
async function recordSelfReview(): Promise<void> {
  if (!submission.value || !question.value || busy.value || historical.value) return;
  const target = submission.value;
  const sourceId = question.value.source_id;
  const key = currentReviewKey.value;
  const sent = { note:review.value.note, marked_comp:review.value.marked_comp };
  const current = generation; busy.value = true; error.value = null;
  try {
    await selfReviewExamTraining(props.accessToken, target.id, { question_source_id: sourceId, ...sent });
    if (current === generation) {
      target.self_reviews = { ...target.self_reviews, [sourceId]: sent };
      reviewDrafts.value.delete(key);
      if (key === currentReviewKey.value) reviewNotice.value = sent.marked_comp ? "自评已保存，并加入真题复习列表。" : "自评已保存。";
    }
  } catch (caught) { if (current === generation) error.value = message(caught); }
  finally { if (current === generation) busy.value = false; }
}
async function askFeedback(): Promise<void> {
  if (!submission.value || !question.value || busy.value || !aiEnabled.value) return;
  const key = `${submission.value.id}:${question.value.source_id}`;
  const current = generation; busy.value = true; error.value = null;
  try {
    const received = await requestExamTrainingFeedback(props.accessToken, submission.value.id,
      question.value.source_id, requestId(feedbackRequestIds, key));
    if (current !== generation) return;
    feedback.value = received;
    notice.value = feedback.value.status === "completed" ? "点评已绑定这次提交；不改变正式成绩或掌握度。" : "请求已登记，可点击读取状态；不会因刷新自动再次调用模型。";
  } catch (caught) { if (current === generation) error.value = message(caught); }
  finally { if (current === generation) busy.value = false; }
}
async function verifySubmitted(): Promise<void> {
  const selected = submission.value; const q = question.value; const a = attempt.value;
  if (!selected || !q || !a || !verificationParts.value.length || busy.value || verifying.value || historical.value || q.answer_status === "disputed") return;
  const current = generation; const sequence = ++verificationSequence;
  const sourceId = q.source_id; verifying.value = true; error.value = null;
  try {
    const received = await loadExamProgramVerification(props.accessToken, selected.id, sourceId);
    if (current !== generation || sequence !== verificationSequence || selected.id !== submission.value?.id || sourceId !== selectedSourceId.value) return;
    if (received.schema_version !== "exam-program-verification-v1" || received.submission_id !== selected.id || received.content_version_id !== a.content_version_id || received.model_called !== false) throw new Error("verification scope mismatch");
    verification.value = received;
    notice.value = "已核验本次提交快照，不包含之后编辑的草稿；未调用模型，不改变成绩或掌握度。";
  } catch (caught) { if (current === generation && sequence === verificationSequence) error.value = message(caught); }
  finally { if (current === generation && sequence === verificationSequence) verifying.value = false; }
}
async function readFeedback(): Promise<void> {
  const id = feedback.value?.interaction_id ?? storedFeedback.value?.id;
  if (!id || busy.value) return;
  const current = generation; busy.value = true;
  try { const received = await loadExamTrainingFeedback(props.accessToken, id); if (current === generation) feedback.value = received; }
  catch (caught) { if (current === generation) error.value = message(caught); }
  finally { if (current === generation) busy.value = false; }
}
async function toggleReference(): Promise<void> {
  if (referenceOpen.value) { referenceOpen.value = false; return; }
  const selected = submission.value; if (!selected || busy.value) return;
  if (historical.value || selected.reference_viewed?.[selectedSourceId.value]) { referenceOpen.value = true; return; }
  const current = generation; busy.value = true;
  try {
    await markExamTrainingReferenceViewed(props.accessToken, selected.id, selectedSourceId.value);
    if (current !== generation) return;
    selected.reference_viewed = { ...selected.reference_viewed, [selectedSourceId.value]: true };
    referenceOpen.value = true;
  } catch (caught) { if (current === generation) error.value = message(caught); }
  finally { if (current === generation) busy.value = false; }
}
function resultLabel(status: string): string {
  return ({ correct: "选择正确", incorrect: "选择有误 · 已加入复习", skipped: "已标记不会／跳过", disputed: "答案待核 · 不判对错", needs_review: "综合题待自评", not_scored: "未作确定性判分" } as Record<string, string>)[status] ?? "已提交";
}
function confirmLeave(): boolean {
  return !hasDirty.value || window.confirm("还有作答或自评没有保存，离开后会丢失。确定离开吗？");
}
registerAppLeaveGuard(confirmLeave);
onBeforeRouteLeave(confirmLeave);
onBeforeRouteUpdate((to, from) => {
  const courseChanged = to.query.courseId !== from.query.courseId;
  const attemptChanged = to.query.attempt !== from.query.attempt;
  return !courseChanged && !attemptChanged ? true : confirmLeave();
});
function warnBeforeUnload(event: BeforeUnloadEvent): void {
  if (!hasDirty.value) return;
  event.preventDefault();
  event.returnValue = "";
}
window.addEventListener("beforeunload", warnBeforeUnload);
onBeforeUnmount(() => {
  generation++;
  historyRequest++;
  window.removeEventListener("beforeunload", warnBeforeUnload);
});
watch(() => [props.accessToken, props.refreshKey, courseId.value] as const, (current, previous) => {
  if (previous && current[1] === previous[1] && current[2] === previous[2] && isSameUserTokenRotation(previous[0], current[0])) {
    generation++;
    verificationSequence++;
    loading.value = false;
    busy.value = false;
    verifying.value = false;
    error.value = null;
    return;
  }
  void refresh();
}, { immediate: true });
watch(requestedAttempt, (id) => { void synchronizeAttempt(id); });
watch(requestedQuestion, (sourceId) => {
  if (attempt.value?.questions.some((question) => question.source_id === sourceId)) {
    selectedSourceId.value = sourceId;
  }
});
watch(() => [submission.value?.id, selectedSourceId.value], () => {
  referenceOpen.value = false; feedback.value = null;
  verification.value = null; verifying.value = false; verificationSequence++;
  reviewNotice.value = "";
});
</script>

<template>
  <main class="learning-page exam408-catalog exam408-training">
    <header class="learning-page-heading">
      <div><h1>408 真题训练</h1>
        <p>按年或专题练习，保存到账号。选择题核验判分；综合题逐问作答、自评，不产生自动总分。</p></div>
      <nav class="learning-actions" aria-label="训练导航">
        <RouterLink :to="{ path: '/learn/408', query: { courseId } }">课程目录</RouterLink>
        <RouterLink :to="{ path: '/learn/mistakes', query: { courseId, pathType: 'exam_408', category: 'true_exam' } }">真题复习</RouterLink>
      </nav>
    </header>
    <p v-if="loading" role="status">正在读取题库与账号草稿…</p>
    <p v-if="error" class="exam-training-error" role="alert">{{ error }}
      <button v-if="courseId && !attempt && !busy && !loading" type="button" @click="refresh">重新读取练习</button>
    </p>
    <p v-if="notice" class="exam-training-notice" role="status" aria-live="polite">{{ notice }}</p>
    <section v-if="catalog && !loading" class="exam-training-picker" aria-labelledby="exam-training-picker-title">
      <h2 id="exam-training-picker-title">选择一组练习</h2>
      <div class="exam-training-controls">
        <label>训练方式<select v-model="selectedMode" :disabled="busy"><option value="year">按年份</option><option value="topic">跨年专题</option></select></label>
        <label v-if="selectedMode === 'year'">年份<select v-model="selectedYear" :disabled="busy"><option v-for="year in years" :key="year" :value="year">{{ year }} 年</option></select></label>
        <label v-else>专题<select v-model="selectedTopic" :disabled="busy"><option v-for="topic in topics" :key="topic">{{ topic }}</option></select></label>
        <label>题型<select v-model="selectedType" :disabled="busy"><option value="all">全部题型</option><option value="single_choice">选择题</option><option value="comprehensive">综合题</option></select></label>
        <label>答案状态<select v-model="selectedAnswerStatus" :disabled="busy"><option value="all">不限</option><option value="verified">已核验参考</option><option value="disputed">争议讨论（不判分）</option></select></label>
        <button type="button" :disabled="busy || hasDirty || !selectedQuestionCount" @click="begin()">开始新练习</button>
        <span class="selected-total" role="status">当前筛选 {{ selectedQuestionCount }} 题</span>
      </div>
      <p v-if="!catalog.questions.length">当前版本暂无可用真题，不能以模拟题替代。</p>
      <p v-if="hasDirty">还有作答或自评未保存，请按题号和修订标记保存后再切换练习。</p>
      <details v-if="catalog.frequency_windows?.length" class="exam-training-frequency">
        <summary>查看18／10／5年历史题次（不是命题预测）</summary>
        <p>{{ catalog.frequency_windows[0]?.scope_note }}</p>
        <p v-for="window in catalog.frequency_windows" :key="window.start_year">
          {{ window.label }}（{{ window.start_year }}–{{ window.end_year }}）：{{ window.question_count }}题，选择{{ window.single_choice_count }}／综合{{ window.comprehensive_count }}。
        </p>
        <div class="exam-training-table"><table>
          <caption>按主课程专题计数；同一原题身份不重复累计</caption>
          <thead><tr><th scope="col">专题</th><th v-for="window in catalog.frequency_windows" :key="window.start_year" scope="col">{{ window.label }}</th></tr></thead>
          <tbody><tr v-for="topic in frequencyTopics" :key="topic"><th scope="row">{{ topic }}</th><td v-for="window in catalog.frequency_windows" :key="window.start_year">{{ window.topic_counts.find(item => item.topic === topic)?.count ?? 0 }}</td></tr></tbody>
        </table></div>
      </details>
      <button v-if="!attempt && requestedQuestion && catalog.questions.some(q => q.source_id === requestedQuestion)" type="button" :disabled="busy" @click="begin(requestedQuestion)">开始这道题的当前版本重练</button>
      <p v-if="historyUnavailable" role="status">练习历史暂时无法读取。
        <button type="button" :disabled="busy" @click="reloadHistory">重试读取历史</button>
      </p>
      <details v-if="savedAttempts.length" class="exam-training-history">
        <summary>恢复已有练习（{{ savedAttempts.length }}）</summary>
        <ol><li v-for="saved in savedAttempts" :key="saved.id"><button type="button" :disabled="busy || hasDirty" @click="restore(saved.id)">
          {{ saved.mode === 'year' ? `${saved.year} 年` : saved.topic ?? '单题练习' }} · 修订 {{ saved.revision }} · {{ saved.status === 'submitted' ? '已有提交' : '草稿' }}{{ saved.is_historical ? ' · 历史版本' : '' }}
        </button></li></ol>
      </details>
    </section>
    <p v-if="historical" class="exam-training-notice">历史版本 · 只读回看。旧提交及旧点评保持原绑定；重练使用当前课程版本。</p>
    <div v-if="attempt && question && form" class="exam-training-layout">
      <nav class="exam-training-questions" aria-label="本组题目">
        <button v-for="item in attempt.questions" :key="item.source_id" type="button" :aria-current="item.source_id === selectedSourceId ? 'step' : undefined" :disabled="busy" @click="chooseQuestion(item.source_id)">
          {{ item.year }} · {{ item.number }} <small>{{ dirty[item.source_id] ? '未保存' : attempt.submissions.some(s => s.result.questions.some(q => q.source_id === item.source_id)) ? '已提交' : attempt.drafts.some(d => d.source_id === item.source_id) ? '草稿' : '未作答' }}</small>
          <small v-if="hasReviewDraft(item.source_id)">自评未保存</small>
        </button>
      </nav>
      <article class="exam-training-paper">
        <header><p class="eyebrow">{{ question.topic }} · {{ question.question_type === 'comprehensive' ? '综合题' : '选择题' }}</p>
          <h2 ref="heading" tabindex="-1">{{ question.year }} 年第 {{ question.number }} 题</h2>
          <p v-if="question.answer_status === 'disputed'" class="exam-training-error">答案存在争议，保留讨论，但不判对错、不请求 AI 裁决。</p>
        </header>
        <ExamTrainingPrompt :question="question" :access-token="accessToken" />
        <fieldset v-if="question.question_type === 'single_choice'" class="exam-training-options" :disabled="busy || historical">
          <legend>你的选择</legend><label v-for="(text, key) in question.options" :key="key"><input type="radio" :name="`answer-${question.source_id}`" :checked="form.response === key && !form.skipped" :value="key" @change="editChoice(String(key))" /><span>{{ key }}. {{ text }}</span></label>
        </fieldset>
        <section v-else aria-label="逐问作答" class="exam-training-parts">
          <div v-for="part in question.parts" :key="part.number">
            <label :for="`training-part-${part.number}`">{{ part.label || `（${part.number}）` }} {{ part.prompt }}</label>
            <textarea :id="`training-part-${part.number}`" :value="partResponse(part.number).response" rows="5" :disabled="busy || historical || partResponse(part.number).skipped || form.skipped" placeholder="写出条件、推导、计算或代码；合理异解不必逐字匹配参考" @input="editPart(part.number, 'response', ($event.target as HTMLTextAreaElement).value)" />
            <label class="exam-training-skip"><input type="checkbox" :checked="partResponse(part.number).skipped" :disabled="busy || historical || form.skipped" @change="editPart(part.number, 'skipped', ($event.target as HTMLInputElement).checked)" />这一问不会／跳过</label>
          </div>
        </section>
        <label class="exam-training-skip"><input type="checkbox" :checked="form.skipped" :disabled="busy || historical" @change="editSkip(($event.target as HTMLInputElement).checked)" />整题不会／跳过</label>
        <div class="exam-training-actions">
          <button type="button" :disabled="busy || historical || conflict" @click="saveCurrent">{{ busy ? '正在处理…' : '保存草稿' }}</button>
          <button type="button" class="exam-training-primary" :disabled="busy || !canSubmit || conflict" @click="submitCurrent">提交当前题</button>
          <button v-if="conflict" type="button" :disabled="busy" @click="inspectConflict">核对服务器修订</button>
          <span role="status">{{ dirty[selectedSourceId] ? '本页有未保存文字' : '服务器已保存的文字可恢复' }} · 修订 {{ attempt.revision }}</span>
        </div>
        <p class="exam-training-footnote">部分作答可以先保存；每问作答或明确跳过后才可提交。提交保留快照，只释放本题解析，不影响正式课程成绩。</p>
        <section v-if="submission && result" class="exam-training-result" aria-labelledby="exam-training-result-title">
          <h3 id="exam-training-result-title">提交与复盘</h3>
          <label v-if="submissions.length > 1">查看作答修订<select :value="submission.id" :disabled="busy" @change="selectedSubmissionId = ($event.target as HTMLSelectElement).value"><option v-for="item in submissions" :key="item.id" :value="item.id">修订 {{ item.revision }}{{ reviewDrafts.has(reviewKey(item.id,selectedSourceId)) ? ' · 自评未保存' : '' }} · {{ item.submitted_at }}</option></select></label>
          <p>{{ resultLabel(result.status) }} · 此处绑定修订 {{ submission.revision }}，不是尚未提交的新文字。</p>
          <details class="exam-training-submitted-answer"><summary>查看本次提交的作答</summary><p v-if="typeof result.response === 'string'">{{ result.response }}</p><template v-else-if="result.response"><div v-for="(answer, key) in result.response" :key="key"><strong>（{{ key }}）</strong><p>{{ answer.skipped ? '不会／跳过' : answer.response }}</p></div></template><p v-else>整题跳过</p></details>
          <p v-if="submission.reference_viewed?.[selectedSourceId] || submission.ai_assisted" class="exam-training-footnote">{{ submission.reference_viewed?.[selectedSourceId] ? '本修订已查看参考' : '' }}{{ submission.ai_assisted ? ' · 本次提交使用过 AI 辅助' : '' }}</p>
          <button type="button" :disabled="busy" :aria-expanded="referenceOpen" aria-controls="exam-training-reference" @click="toggleReference">{{ referenceOpen ? '收起解析' : '查看参考推导与自查要点' }}</button>
          <div v-if="referenceOpen" id="exam-training-reference" class="exam-training-reference">
            <p v-if="result.standard_answer && question.question_type === 'single_choice'">核验答案：{{ result.standard_answer }}</p>
            <p v-if="result.status === 'disputed'">争议未闭合，不提供确定性评分答案。</p>
            <div v-for="part in result.subquestions ?? []" :key="part.number" :id="`exam-training-reference-part-${part.number}`"><h4>{{ part.label || `第 ${part.number} 问` }}</h4><p>{{ part.reference_answer }}</p><ul><li v-for="check in part.checkpoints" :key="check">{{ check }}</li></ul></div>
            <template v-if="result.reference_explanation"><h4>推导思路</h4><p>{{ result.reference_explanation.answer_logic }}</p><h4>解题方法</h4><p>{{ result.reference_explanation.decision_rule }}</p></template>
            <RouterLink v-if="question.point_url ?? question.learning_url" :to="(question.point_url ?? question.learning_url)!">返回相关课程补学</RouterLink>
            <section v-if="result.review_positions?.length && !historical" aria-label="按分问补学">
              <h4>按分问补学，再回到本题重练</h4>
              <ul><li v-for="position in result.review_positions" :key="position.url">
                <a v-if="position.kind === 'reference'" :href="position.url" data-remediation-reference>第 {{ position.parts.join('、') }} 问 · {{ position.lesson_title }}</a>
                <RouterLink v-else :to="position.url">第 {{ position.parts.join('、') }} 问 · {{ position.lesson_title }}</RouterLink>
                <p>{{ position.method }} · 复习位置：{{ position.focus }}</p>
              </li></ul>
            </section>
          </div>
          <div v-if="question.question_type === 'comprehensive'" class="exam-training-self-review">
            <label for="exam-training-self-note">自评：哪一步需要补学？</label><textarea id="exam-training-self-note" :value="review.note" @input="editReview({note:($event.target as HTMLTextAreaElement).value})" :disabled="busy || historical" rows="3" maxlength="2000" />
            <label class="exam-training-skip"><input :checked="review.marked_comp" @change="editReview({marked_comp:($event.target as HTMLInputElement).checked})" type="checkbox" :disabled="busy || historical" />加入真题复习列表</label>
            <button type="button" :disabled="busy || historical" @click="recordSelfReview">保存自评</button>
            <small v-if="reviewDrafts.has(currentReviewKey)" role="status">自评只保留在当前页面，离开前请保存。</small>
            <small v-else-if="reviewNotice" role="status">{{reviewNotice}}</small>
          </div>
          <aside v-if="question.question_type === 'comprehensive' && verificationParts.length" class="exam-training-ai" aria-label="不调用模型的程序核验">
            <h4>程序核验 · 不调用模型</h4>
            <p>本题支持第 {{ verificationParts.join('、') }} 问的限定片段，结果会说明适用条件。未识别的写法不判对错，整题仍需自评。</p>
            <p v-if="dirty[selectedSourceId]">草稿已修改，下方核验仍绑定旧提交；提交新修订后再核验新作答。</p>
            <button type="button" :disabled="busy || verifying || historical || question.answer_status === 'disputed'" @click="verifySubmitted">{{ verifying ? '正在核验提交快照…' : '程序核验本次作答（不调用模型）' }}</button>
            <ExamProgramVerificationView v-if="verifiedQuestion" :verification="verifiedQuestion" />
          </aside>
          <aside v-if="aiEnabled || feedback || storedFeedback" class="exam-training-ai" aria-label="AI 辅助点评">
            <h4>AI 辅助点评</h4><p>{{ aiEnabled ? '只点评这次已提交作答，重复请求复用结果；不产生自动总分。' : '这里仅回看本次提交已保存的复盘，不会重新发起点评。' }}</p>
            <button v-if="aiEnabled" type="button" :disabled="busy" @click="askFeedback">{{ feedback?.status === 'retryable_failed' ? '重试本次点评' : '主动请求本次作答点评' }}</button>
            <button v-if="feedback && feedback.status !== 'completed'" type="button" :disabled="busy" @click="readFeedback">读取已登记点评状态</button>
            <button v-else-if="storedFeedback && !feedback" type="button" :disabled="busy" @click="readFeedback">读取本修订已保存的点评</button>
            <p v-if="feedback?.status === 'completed' && !aiPoint">旧点评缺少当前发布核验信息，原模型文字不展示；可使用程序核验或参考推导自行复盘。</p>
            <section v-if="aiPoint"><h5>程序核验事实 · 非模型判分</h5><ul><li v-for="point in aiPoint.completed_points" :key="point">{{ point }}</li></ul><h5>可验证的问题</h5><ul><li v-for="issue in aiPoint.missing_problems" :key="issue">{{ issue }}</li></ul><h5>范围说明</h5><ul><li v-for="reason in aiPoint.reasons" :key="reason">{{ reason }}</li></ul><h5>下一步</h5><p>{{ aiPoint.next_step }}</p><p>依据：{{ aiPoint.evidence_refs.join('、') }}</p><p v-if="aiPoint.uncertainty">不确定性：{{ aiPoint.uncertainty }}</p><ExamProgramVerificationView v-if="aiPoint.verification" :verification="aiPoint.verification" /></section>
          </aside>
          <button type="button" :disabled="busy || hasDirty || !catalog?.questions.some(q => q.source_id === question!.source_id)" @click="begin(question.source_id)">新建本题重练（保留旧提交）</button>
        </section>
      </article>
    </div>
  </main>
</template>
