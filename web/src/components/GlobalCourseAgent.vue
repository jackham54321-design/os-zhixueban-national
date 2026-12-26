<script setup lang="ts">
import { computed, defineAsyncComponent, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { RouterLink, useRoute, useRouter } from "vue-router";
import { ApiError } from "../api";
import { isCpuLesson } from "../scheduleLens";
import { readUiPreference, useFreshLayout, writeUiPreference } from "../uiPreferences";
import { ASSESSMENT_INTENT_EVENT, assessmentRoute, pendingAssessments, type AssessmentIntent } from "../assessmentIntent";
import recoveryCopy from "../data/assessmentRecoveryCopy.json";
import studyCopy from "../data/studyToolCopy.json";
import studentCopy from "../data/studentAssistantCopy.json";
import {
  agentAnswerHistory, agentAsk, askPicture, agentConsent, agentConversation, agentConversations,
  agentCourses, agentEditMemory, agentForgetConversation, agentForgetMemory, agentMemories, agentPolicy, agentRequestStatus,
  type AgentAskPayload, type AgentConversation, type AgentMemory, type AgentPolicy, type AgentReply, type AgentTurn
} from "../courseAgentApi";
import {provide} from "vue";
import {reviews,scopeFor,saveReview,isDue} from "../workLesson";
import {mergeReviews,workAccount} from "../workAccount";
import {changeWorkPlan,type Worksheet} from "../courseAgentApi";
import type {TraceSheet} from "../workTraces";
import {isProblem, type Problem} from "../coach";
import type { AgentLaunchMode, AgentLaunchOptions, AgentPage, AgentPageContribution } from "../courseAgentContext";
import { readAgentDraft, writeAgentDraft, type AgentDraft } from "../courseAgentDraft";
import QaAnswerText from "./QaAnswerText.vue";
import CourseCharacter from "./CourseCharacter.vue";
import AssistantChip from "./AssistantChip.vue";
import { usePanelViewport } from "../panelViewport";
import { studioEnabled, useMotionMode } from "../motionStudio";
import StudyToolsPanel from "./StudyToolsPanel.vue";
import StudyToolTrace from "./StudyToolTrace.vue";
import { studyToolNames, type StudyProblem } from "../studyTools";

const props = defineProps<{ accessToken: string; userId: string; suspended?: boolean; context: AgentPageContribution | null }>();
const emit = defineEmits<{ dock: [active: boolean] }>();
const route = useRoute();
const router = useRouter();
const open = ref(false), expanded = ref(false), available = ref<boolean | null>(null);
const courses = ref<{ id: string; title: string }[]>([]), chosenCourse = ref("");
const policy = ref<AgentPolicy | null>(null), loading = ref(false), busy = ref(false);
const error = ref(""), storageWarning = ref(false), pageChanged = ref(false);
const draft = ref(""), conversationId = ref<string | null>(null), pending = ref<AgentDraft["pending"]>();
const receipt = ref<AgentDraft["receipt"]>();
const turns = ref<AgentTurn[]>([]), conversationList = ref<AgentConversation[]>([]), memories = ref<AgentMemory[]>([]);
const nextConversations = ref<number | null>(null), nextMemories = ref<number | null>(null), nextTurns = ref<number | null>(null);
const CoachLab = defineAsyncComponent(()=>import("./CoachLab.vue"));
const TutorPractice=defineAsyncComponent(()=>import("./TutorPractice.vue"));
const LessonCheck=defineAsyncComponent(()=>import("./LessonCheck.vue"));
const WorkDesk=defineAsyncComponent(()=>import("./WorkDesk.vue"));
const TraceLesson=defineAsyncComponent(()=>import("./TraceLesson.vue"));
function isTraceSheet(sheet:Worksheet|TraceSheet):sheet is TraceSheet {
  return ["cpu","sync","disk"].includes(sheet.kind);
}
const WorkReview=defineAsyncComponent(()=>import("./WorkReview.vue"));
const TranscribeWork=defineAsyncComponent(()=>import("./TranscribeWork.vue"));
const manualPreview=ref("");
const photo=ref<{id:string;preview:string;reselect?:boolean}>();
const scanOnEntry=ref(false);
const PictureQuestion=defineAsyncComponent(()=>import("./PictureQuestion.vue"));
const view = ref<"chat" | "work" | "picture" | "coach" | "tools" | "history" | "memory" | "readback">("chat"), memoryEditId = ref<string | null>(null), memoryEditText = ref("");
const motionMode = useMotionMode();
const sendingId = ref("");
const answering = computed(() => busy.value && !!sendingId.value && pending.value?.id===sendingId.value
  && view.value === "chat" && !props.suspended && policy.value?.consented===true);
const latestReply = ref("");
watch([view,open,motionMode,loading],()=>{latestReply.value="";});
const toolProblem = ref<StudyProblem>();
const toolPanelGeneration = ref(0);
let lastToolRevision = "";
const toolsPanel = ref<InstanceType<typeof StudyToolsPanel> | null>(null);
const useMyAnswer = ref(false), historyIds = ref<string[]>([]);
const answerHistory = ref<{ id: string; question: string; attempted_at: string }[]>([]);
const explanation = ref<"hint" | "full">("hint");
const assessmentHistoryHidden = "正式测评期间，测评前保存的助教回答暂不显示；测评结束并离开测评页面后，重新打开对话即可查看，原内容仍保留。";
const trigger = ref<HTMLButtonElement | null>(null), panel = ref<HTMLElement | null>(null), input = ref<HTMLTextAreaElement | null>(null);
const threadBody = ref<HTMLElement | null>(null);
const media = typeof window.matchMedia === "function" ? window.matchMedia("(max-width: 1099px)") : null;
const compact = ref(media?.matches ?? false);
const {style:panelStyle,short:shortPanel} = usePanelViewport(computed(()=>studioEnabled && compact.value && open.value));
const navSlot = ref<HTMLElement | null>(null);
onMounted(() => { navSlot.value = document.getElementById("course-agent-nav"); });
const freshLayout = useFreshLayout();
const inHeader = computed(() => !!navSlot.value && (freshLayout || compact.value ||
  (route.name === "knowledge-point" && isCpuLesson(route.params.pointId))));
const onMedia = () => { compact.value = media?.matches ?? false; };
media?.addEventListener("change", onMedia);
let assessmentChannel: BroadcastChannel | null = null;
const assessmentRequestPending = ref(false);
const storedAssessments = ref<AssessmentIntent[]>([]);
let assessmentStorageUnavailable = false;
let legacyAssessmentPending = false;
let generation = 0;
let conversationReadSequence = 0, statusReadSequence = 0;
let controller: AbortController | null = null;
let visibilityController: AbortController | null = null;
let visibilityTimeout: number | null = null;
let draftScope = "";
let showEarlierTurns = false;
let dialogWasModal: boolean | null = null;
const courseId = computed(() => props.context?.page.course_id || (typeof route.query.courseId === "string" ? route.query.courseId : chosenCourse.value));
const page = computed<AgentPage | null>(() => {
  if (!courseId.value) return null;
  if (props.context?.page.course_id === courseId.value) return props.context.page;
  const name = String(route.name ?? "");
  const path = route.query.pathType === "exam_408" || name.startsWith("exam-408") ? "exam_408"
    : route.query.pathType === "final_review" || name.includes("final") ? "final_review" : "beginner";
  return { course_id: courseId.value, path_type: path,
    ...(name === "knowledge-point" ? { point_source_id: String(route.params.pointId), stage_source_id: String(route.query.stageId ?? "") } : {}),
    ...(name === "practice" ? { formal_assessment: true, stage_source_id: String(route.params.stageId) } : {}) };
});
const pageLabel = computed(() => props.context?.label || ({ beginner: "初学路线", exam_408: "408学习", final_review: "本校期末" }[page.value?.path_type ?? "beginner"]));
const signature = computed(() => JSON.stringify(page.value));
const cpuLesson = computed(() => route.name === "knowledge-point" && isCpuLesson(route.params.pointId));
const exampleQuestion = computed(() => {
  if (!cpuLesson.value || !open.value || view.value !== "chat" || !policy.value?.consented
    || props.suspended || busy.value || loading.value || pending.value || receipt.value
    || draft.value || toolProblem.value || useMyAnswer.value || assessmentRequestPending.value
    || isAssessmentPolicy(policy.value) || page.value?.formal_assessment || props.context?.page.point_source_id !== route.params.pointId
    || props.context.page.course_id !== courseId.value) return;
  return props.context.getExampleQuestion?.();
});
const modal = computed(() => compact.value || expanded.value);
const effectivePage = (): AgentPage => {
  if (!page.value) throw new Error("missing_course");
  return { ...page.value,
    content_version_id: page.value.content_version_id ?? policy.value?.content_version_id,
    course_path_binding_id: page.value.course_path_binding_id ?? policy.value?.binding_id };
};
const waitingForReceipt=ref(false);
let receiptTimer:number|undefined;
const canSend = computed(() => Boolean(!waitingForReceipt.value && policy.value?.consented && draft.value.trim() && !busy.value && !loading.value && !props.suspended && !assessmentRequestPending.value));
const memoryLabels: Record<string, string> = { work_review:"作业复练",preference: "讲解偏好", learning_goal: "学习目标", open_question: "待解疑问", conversation_summary: "讨论记录" };

function paragraphCitations(reply: AgentReply, ids: string[]) {
  return reply.citations.map((citation, index) => ({ ...citation, number: index + 1 }))
    .filter(citation => ids.includes(citation.id));
}
function citationTarget(turnId: string, citationId: string): string {
  return `agent-source-${encodeURIComponent(turnId)}-${encodeURIComponent(citationId)}`;
}
function revealCitation(turnId: string, citationId: string): void {
  const target = document.getElementById(citationTarget(turnId, citationId));
  if (!(target instanceof HTMLDetailsElement)) return;
  threadBody.value?.querySelectorAll<HTMLDetailsElement>(".agent-sources details[open]").forEach(source => {
    if (source !== target) source.open = false;
  });
  target.open = true;
  target.querySelector('summary')?.focus();
  target.scrollIntoView({ block: "nearest" });
}

const noStorage="当前对话会保留问答记录，本次未发送。可以改用不保存问答的程序推演。";
const manageMemory="请到「我的记忆」选择要遗忘的条目，本次未发送。";
function storageAction(text:string){
  const t=text.replace(/[\s，。！？、,.!?]/g,"");
  if(/(?:不要|别|不许|无需|请勿|禁止)(?:再|帮我|给我)?(?:保存|记录|留存|存储)(?:这次|这条|本次|本轮|此次|我的)?(?:聊天|对话|提问|消息|问题|问答|内容|记录)/.test(t))return noStorage;
  if(/(?:忘掉|忘记|遗忘|删除|清除)(?:我之前|我的记忆|之前的|已保存|这条记忆)/.test(t))return manageMemory;
  return "";
}
function message(error: unknown): string {
  if (error instanceof ApiError) {
    if(error.code==="global_qa_no_storage_unavailable")return noStorage;
    if(error.code==="global_qa_manage_memory")return manageMemory;
    if (error.status === 401) return "请先恢复登录。提问草稿已保留。";
    if (error.code === "global_qa_assessment_hints_only") return "这次正式测评只开放概念提示，请关闭完整解析和作答共享后继续。";
    if (error.code === "global_qa_budget_exhausted") return "当前助教调用额度不足，提问草稿已保留。";
    if (error.code === "global_qa_provider_not_configured") return studyCopy.provider_unavailable;
    if (error.code === "global_qa_memory_changed") return "记忆已更新，刚才的回答未采用。提问保留，请按当前记忆重新发送。";
    if (error.code === "global_qa_request_in_progress") return "刚才的问题仍在处理，提问已保留。稍后可恢复对话或重试。";
    if (error.status === 409) return "课程或对话状态已变化。提问已保留，请重新确认当前上下文后发送。";
    if (error.status === 403) return "当前账号或助教同意状态已变化，请重新确认后继续。提问已保留。";
  }
  return "暂时无法完成请求，提问草稿已保留。可以稍后重试。";
}
function saveDraft(): void {
  if (!draftScope || draftScope !== `${props.userId}:${courseId.value}`) return;
  storageWarning.value = !writeAgentDraft(props.userId, courseId.value, {
    text: storageAction(draft.value) ? "" : draft.value, conversationId: conversationId.value,
    pending: storageAction(pending.value?.payload.message??"") ? undefined : pending.value,
    receipt: receipt.value, toolProblem: toolProblem.value
  });
}
watch([draft, conversationId, pending, receipt, toolProblem], saveDraft, { deep: true });
watch(draft, value => { if (!value) pageChanged.value = false; });
// Only the pinned, pre-revision course service uses this contract. It still
// authorizes every read. Never substitute a made-up revision for its response.
function checkedPolicy(result: AgentPolicy, context: AgentPage): AgentPolicy {
  if (typeof result.visibility_revision === "string" && /^[0-9a-f]{64}$/.test(result.visibility_revision)) return result;
  const uuid = /^[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}$/;
  if (import.meta.env.VITE_OS_API_CONTRACT === "production-r16"
    && !("visibility_revision" in result) && !("tools_available" in result)
    && result.enabled === true && typeof result.consented === "boolean"
    && result.notice_version === "global-course-agent-v1"
    && result.notice_sha256 === "233facce3bbce2fb60bd599744864a6e29c1d9f89f94af899ba0ebd0778646f5"
    && typeof result.notice === "string" && result.notice.trim()
    && uuid.test(result.content_version_id) && uuid.test(result.binding_id)
    && (!context.content_version_id || context.content_version_id === result.content_version_id)
    && (!context.course_path_binding_id || context.course_path_binding_id === result.binding_id)) {
    return { ...result, tools_available:false };
  }
  throw new Error("missing_visibility_revision");
}
async function initialize(): Promise<void> {
  stopReceiptWatch();
  if (assessmentRequestPending.value) { turns.value = []; return; }
  const current = ++generation;
  controller?.abort(); controller = new AbortController();
  busy.value = false; loading.value = true; error.value = ""; policy.value = null;
  useMyAnswer.value = false; historyIds.value = []; answerHistory.value = [];
  if (pending.value?.payload.use_my_answer) { pending.value = undefined; saveDraft(); }
  if (!props.accessToken || props.userId === "anonymous") { available.value = false; loading.value = false; return; }
  const nextScope = `${props.userId}:${courseId.value}`;
  if (draftScope !== nextScope) {
    lastToolRevision = ""; toolPanelGeneration.value++;
    draftScope = ""; turns.value = []; memories.value = []; conversationList.value = [];
    const restored = readAgentDraft(props.userId, courseId.value);
    draft.value = restored.text; conversationId.value = restored.conversationId; pending.value = restored.pending; receipt.value = restored.receipt;
    toolProblem.value = restored.toolProblem;
    draftScope = nextScope; pageChanged.value = false;
  }
  try {
    if (!page.value) {
      const result = await agentCourses(props.accessToken);
      if (current !== generation) return;
      courses.value = result.items;
      available.value = result.items.length > 0;
      if (result.items.length === 1) chosenCourse.value = result.items[0].id;
      return;
    }
    const context = page.value;
    const response = await agentPolicy(props.accessToken, context, controller.signal);
    if (current !== generation) return;
    const result = checkedPolicy(response, context);
    policy.value = result; available.value = result.enabled;
    if (isAssessmentPolicy(result) || context.formal_assessment) explanation.value = "hint";
    if ((lastToolRevision && lastToolRevision !== result.visibility_revision)
        || result.tools_available === false) toolPanelGeneration.value++;
    lastToolRevision = result.visibility_revision ?? "";
    if (view.value === 'picture') view.value = 'chat';
    if (view.value === 'tools' && result.tools_available === false) view.value = 'chat';
    if (pending.value) error.value = '上次提问尚未完成，草稿已保留。可以重试原问题或读取上次进度。';
    if (open.value && result.consented && conversationId.value) await restoreConversation(conversationId.value);
    // Focus/background checks intentionally cancel the local wait. Once the
    // same student's authority has been verified, read the original receipt;
    // never turn that interruption into another model generation.
    if (current === generation && open.value && result.consented && receipt.value) await recoverRequest();
  } catch (failure) {
    if (current !== generation) return;
    if (failure instanceof ApiError && failure.code === "global_qa_not_enabled") available.value = false;
    else { available.value = true; error.value = message(failure); }
  } finally { if (current === generation) loading.value = false; }
}
watch(() => [props.userId, props.accessToken, signature.value] as const, (next, previous) => {
  if (previous && next[2] !== previous[2]) {
    turns.value = [];
    if (draft.value) pageChanged.value = true;
  }
  if (previous && (next[0] !== previous[0] || next[1] !== previous[1])) {
    legacyAssessmentPending = false;
    courses.value = [];
    chosenCourse.value = "";
  }
  if (refreshStoredAssessments(true)) return;
  void initialize();
}, { immediate: true });
function clearVisibleHistory(): void {
  stopReceiptWatch();
  photo.value=undefined;
  generation++; conversationReadSequence++; statusReadSequence++;
  controller?.abort(); busy.value = false; loading.value = false;
  turns.value = []; conversationList.value = []; memories.value = []; answerHistory.value = [];
  nextTurns.value = null; nextConversations.value = null; nextMemories.value = null;
  memoryEditId.value = null; memoryEditText.value = ""; useMyAnswer.value = false; historyIds.value = [];
  // Tool DOM is removed while authority is rechecked. An unchanged verified
  // revision can restore its in-memory step; changed authority uses a new key.
}
async function recheckVisibleState(): Promise<void> {
  if (visibilityController || !open.value || document.visibilityState === "hidden" || props.suspended
      || !page.value || !policy.value || assessmentRequestPending.value
      || !(assessmentLimited.value || policy.value.daily_plan || policy.value.practice || policy.value.revisit || policy.value.tutoring || waitingForReceipt.value || turns.value.length || conversationList.value.length || memories.value.length || answerHistory.value.length || busy.value || view.value === 'picture' || view.value === 'tools' || view.value === 'work' || view.value === 'coach')) return;
  const current = generation, currentSignature = signature.value, currentUser = props.userId, currentToken = props.accessToken;
  const previous = policy.value.visibility_revision;
  const previousPractice = policy.value.practice;
  const previousWork = workGeneration;
  const probe = new AbortController(); visibilityController = probe;
  const stillCurrent = () => current === generation && currentSignature === signature.value
    && currentUser === props.userId && currentToken === props.accessToken && open.value
    && document.visibilityState !== "hidden" && policy.value?.visibility_revision === previous;
  try {
    const deadline = new Promise<never>((_resolve, reject) => {
      visibilityTimeout = window.setTimeout(() => { probe.abort(); reject(new Error("visibility_timeout")); }, 5000);
    });
    const context = page.value;
    const response = await Promise.race([agentPolicy(currentToken, context, probe.signal), deadline]);
    if (!stillCurrent()) return;
    const latest = checkedPolicy(response, context);
    if(policy.value && latest.visibility_revision===previous){
      policy.value.revisit=latest.revisit;
      policy.value.tutoring=latest.tutoring;
      if(previousWork===workGeneration&&!syncingWork){
        policy.value.daily_plan=latest.daily_plan;
        policy.value.work_plan=latest.work_plan;
      }
      if(policy.value.practice===previousPractice)policy.value.practice=latest.practice;
    }
    if (latest.visibility_revision !== previous || !latest.enabled || latest.consented !== policy.value?.consented
      || (view.value === "picture" && (!latest.vision_available || !latest.tools_available))
      || (view.value === "work" && !latest.tools_available)
      || (view.value === "coach" && !latest.coach_available)
      || latest.binding_id !== policy.value?.binding_id || latest.content_version_id !== policy.value?.content_version_id) {
      clearVisibleHistory(); view.value = "chat";
      void initialize();
    } else if (!previous) {
      // R16 cannot vouch for cached history. Re-read authorized rows without
      // issuing a model request. Never assign a stale poll result to the UI.
      const live = turns.value, list = conversationList.value, memory = memories.value, answers = answerHistory.value;
      const id = conversationId.value;
      const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);
      const checks:Promise<boolean>[] = [];
      async function confirmed(rows: unknown[], read: (offset: number) => Promise<{items:unknown[]; next_offset?:number|null}>, reverse=false) {
        let offset=0, count=0;
        while (count<rows.length) {
          if (!stillCurrent() || probe.signal.aborted) return false;
          const result=await read(offset);
          const n=result.items.length;
          const start=reverse ? rows.length-count-n : count;
          if (!n || start<0 || !same(result.items,rows.slice(start,start+n))) return false;
          count+=n;
          if (count===rows.length) return true;
          if (!result.next_offset || result.next_offset<=offset) return false;
          offset=result.next_offset;
        }
        return false;
      }
      if (live.length) checks.push(id ? confirmed(live,async offset=>{
        const r=await agentConversation(currentToken,context,id,offset);
        return {items:r.id===id ? r.turns : [],next_offset:r.next_offset};
      },true) : Promise.resolve(false));
      if (list.length) checks.push(confirmed(list,offset=>agentConversations(currentToken,context,offset)));
      if (memory.length) checks.push(confirmed(memory,offset=>agentMemories(currentToken,context,offset)));
      if (answers.length) checks.push(agentAnswerHistory(currentToken,context).then(r=>same(r.items,answers)));
      const valid = await Promise.race([Promise.all(checks), deadline]);
      if (stillCurrent() && valid.includes(false)) {
        clearVisibleHistory(); view.value = "chat";
        void initialize();
      }
    }
  } catch (failure) {
    if (!stillCurrent()) return;
    clearVisibleHistory(); policy.value = null; view.value = "chat"; error.value = message(failure);
  } finally {
    if (visibilityTimeout !== null) window.clearTimeout(visibilityTimeout);
    visibilityTimeout = null;
    if (visibilityController === probe) visibilityController = null;
  }
}
const visibilityInterval = window.setInterval(() => { void recheckVisibleState(); }, 15000);
function refreshStoredAssessments(interrupted = false): boolean {
  if (!props.userId || props.userId === "anonymous") {
    storedAssessments.value = []; assessmentStorageUnavailable = false;
    assessmentRequestPending.value = false;
    return false;
  }
  try {
    storedAssessments.value = pendingAssessments(props.userId);
    assessmentStorageUnavailable = false;
  } catch {
    storedAssessments.value = [];
    assessmentStorageUnavailable = true;
  }
  if (storedAssessments.value.length || assessmentStorageUnavailable) {
    available.value = true;
    assessmentRequestPending.value = true;
    clearVisibleHistory();
    error.value = assessmentStorageUnavailable ? recoveryCopy.recovery_error
      : interrupted ? recoveryCopy.pending_message
      : "课程或对话状态已变化。提问已保留，请重新确认当前上下文后发送。";
    return true;
  }
  assessmentRequestPending.value = legacyAssessmentPending;
  return false;
}
function onAssessmentPending(): void {
  if (refreshStoredAssessments()) return;
  legacyAssessmentPending = true;
  assessmentRequestPending.value = true; clearVisibleHistory();
  error.value = "课程或对话状态已变化。提问已保留，请重新确认当前上下文后发送。";
}
function onAssessmentUncertain(): void {
  if (refreshStoredAssessments(true)) return;
  legacyAssessmentPending = true;
  assessmentRequestPending.value = true; clearVisibleHistory();
  error.value = "课程或对话状态已变化。提问已保留，请重新确认当前上下文后发送。";
}
function invalidateVisibleHistory(): void {
  if (refreshStoredAssessments()) return;
  legacyAssessmentPending = false;
  assessmentRequestPending.value = false; clearVisibleHistory();
  if (open.value && document.visibilityState !== "hidden") void initialize();
  else error.value = "";
}
function onVisibilityChange(): void {
  if (document.visibilityState === "hidden") {
    clearVisibleHistory();
    if(policy.value){policy.value.revisit=null;policy.value.practice=null;policy.value.daily_plan=null;policy.value.work_plan=null;}
  } else if (refreshStoredAssessments(true)) {
    return;
  } else if (open.value && (view.value==="work" || view.value==="coach" || view.value==="picture") && policy.value) {
    void recheckVisibleState();
  } else if (!assessmentRequestPending.value && (open.value||route.name==="learning-home"||route.path==="/learn")) {
    void initialize();
  }
}
function onWindowFocus(): void {
  if (refreshStoredAssessments(true)) return;
  if (open.value && (view.value==="work" || view.value==="coach" || view.value==="picture")) { void recheckVisibleState(); return; }
  if (!assessmentRequestPending.value && open.value) invalidateVisibleHistory();
}
function onAssessmentIntentChange(): void {
  if (refreshStoredAssessments()) return;
  if (legacyAssessmentPending) return;
  invalidateVisibleHistory();
}
function onAssessmentStorage(event: StorageEvent): void {
  if (event.key === null || event.key.startsWith("os-agent:assessment-intent:v1:")) onAssessmentIntentChange();
}
window.addEventListener("os-agent:assessment-started", invalidateVisibleHistory);
window.addEventListener("os-agent:assessment-pending", onAssessmentPending);
window.addEventListener("os-agent:assessment-uncertain", onAssessmentUncertain);
window.addEventListener("focus", onWindowFocus);
window.addEventListener(ASSESSMENT_INTENT_EVENT, onAssessmentIntentChange);
window.addEventListener("storage", onAssessmentStorage);
document.addEventListener("visibilitychange", onVisibilityChange);
try {
  if (typeof BroadcastChannel !== "undefined") {
    assessmentChannel = new BroadcastChannel("os-agent:assessment-started");
    assessmentChannel.onmessage = (event) => {
      if (event.data === "pending") onAssessmentPending();
      else if (event.data === "uncertain") onAssessmentUncertain();
      else if (event.data === "started") invalidateVisibleHistory();
    };
  }
} catch { assessmentChannel = null; }
watch(() => props.suspended, value => { if (value) { generation++; controller?.abort(); busy.value = false; saveDraft(); } else void initialize(); });
watch([open, modal, available], async () => {
  emit("dock", open.value && !modal.value && available.value === true);
  if (!open.value) { dialogWasModal = null; return; }
  await nextTick();
  const element = panel.value;
  if (element instanceof HTMLDialogElement) {
    // Switching sidebar/fullscreen must not rebuild the student's current step.
    if (element.open && dialogWasModal !== null && dialogWasModal !== modal.value) {
      if (typeof element.close === "function") element.close(); else element.removeAttribute("open");
    }
    if (!element.open) {
      if (modal.value && typeof element.showModal === "function") element.showModal();
      else if (!modal.value && typeof element.show === "function") element.show();
      else element.setAttribute("open", "");
    }
    dialogWasModal = modal.value;
  }
});
watch([turns, view, open, modal, loading], async () => {
  await nextTick();
  const thread=threadBody.value;
  if (thread) {
    const reply=latestReply.value && turns.value.at(-1)?.id===latestReply.value
      ? thread.querySelector<HTMLElement>(".reply-arrived") : null;
    if (reply && !showEarlierTurns) {
      // Keep the beginning of a long reply in view, without moving the lesson.
      thread.scrollTop += reply.getBoundingClientRect().top - thread.getBoundingClientRect().top - 12;
    } else thread.scrollTop = showEarlierTurns || !turns.value.length ? 0 : thread.scrollHeight;
  }
  showEarlierTurns = false;
});
watch(answering, async active=>{
  if(!studioEnabled || !active) return;
  await nextTick();
  if(answering.value && threadBody.value) threadBody.value.scrollTop=threadBody.value.scrollHeight;
});
async function openPanel(): Promise<void> {
  open.value = true; clearVisibleHistory(); view.value = "chat";
  if (assessmentRequestPending.value) return;
  await initialize();
  await nextTick(); input.value?.focus();
}
function stopReceiptWatch(){
  if(receiptTimer!==undefined)window.clearTimeout(receiptTimer);
  receiptTimer=undefined;
  waitingForReceipt.value=false;
  statusReadSequence++;
}
watch([open,()=>props.suspended,()=>receipt.value?.id],([visible,suspended,id],[,,previous])=>{
  if(!visible||suspended||id!==previous)stopReceiptWatch();
});
async function recoverRequest(poll=0): Promise<void> {
  if (!receipt.value || !page.value || busy.value || !open.value || props.suspended ||
    !policy.value?.consented || assessmentRequestPending.value || document.visibilityState==="hidden"){
    stopReceiptWatch();return;
  }
  if(receiptTimer!==undefined)window.clearTimeout(receiptTimer);
  waitingForReceipt.value=true;
  const current = generation; const sequence = ++statusReadSequence; const remembered = receipt.value;
  try {
    const result = await agentRequestStatus(props.accessToken, page.value, remembered.id);
    if (current !== generation || sequence !== statusReadSequence || receipt.value?.id !== remembered.id) return;
    waitingForReceipt.value=false;
    if (result.conversation_id) conversationId.value = result.conversation_id;
    if (result.turn?.response) {
      turns.value = [...turns.value.filter(t => t.id !== result.turn!.id), result.turn];
      if (draft.value.trim() === result.turn.question) draft.value = '';
      pending.value = undefined; receipt.value = undefined; error.value = '';
    } else if (result.status === 'assessment_restricted') {
      error.value = assessmentHistoryHidden;
    } else if (result.status === 'processing') {
      if(poll<20){
        waitingForReceipt.value=true;
        error.value="";
        receiptTimer=window.setTimeout(()=>{
          if(current===generation && sequence===statusReadSequence && remembered.id===receipt.value?.id)
            void recoverRequest(poll+1);
        },Math.min(10000,2000*(poll+1)));
      }else error.value="上次提问仍在处理，请稍后读取进度，无需重新发送。";
    } else if (!pending.value) {
      error.value = '上次提问尚未完成，问题已保留。作答共享已关闭；如需参考原作答，请重新勾选后发送。';
      receipt.value = undefined;
    }
    saveDraft();
  } catch (failure) {
    if (current === generation && sequence === statusReadSequence){
      waitingForReceipt.value=false;
      error.value=message(failure);
    }
  }
}
function closePanel(): void { photo.value=undefined; saveDraft(); open.value = false; void nextTick(() => trigger.value?.focus()); }
function confirmStatus(): void {
  if (refreshStoredAssessments(true)) return;
  legacyAssessmentPending = false; assessmentRequestPending.value = false; void initialize();
}
function resumeAssessment(): void {
  const intent = storedAssessments.value[0];
  if (!intent) return;
  const destination = assessmentRoute(intent);
  if (router.resolve(destination).fullPath === route.fullPath)
    window.dispatchEvent(new Event("os-agent:resume-assessment"));
  else void router.push(destination);
}
function followResource(): void { if (modal.value) closePanel(); }
function cancelPanel(event: Event): void { event.preventDefault(); if (expanded.value) expanded.value = false; else closePanel(); }
async function consent(granted: boolean): Promise<void> {
  if (!page.value || !policy.value || busy.value || props.suspended) return;
  const current = generation; busy.value = true; error.value = "";
  try {
    await agentConsent(props.accessToken, page.value, policy.value.notice_sha256, granted);
    if (current !== generation) return;
    if(!granted&&page.value){
      const scope=scopeFor(props.userId,effectivePage());
      for(const item of reviews(scope,Date.now()))saveReview(scope,item.skill,0);
    }
    // Consent changes the server's visibility revision. Rebind before accepting a new send.
    clearVisibleHistory();
    view.value="chat";
    await initialize();
  } catch (failure) { if (current === generation) error.value = message(failure); }
  finally { if (current === generation) busy.value = false; }
}
// Only the current policy identifies an assessment. The legacy fallback also
// disables tools, but has no revision and cannot explain why.
function isAssessmentPolicy(current: AgentPolicy | null): boolean {
  return Boolean(current?.enabled && current.consented && current.visibility_revision &&
    current.tools_available === false && current.vision_available === false);
}
const assessmentLimited = computed(() => (page.value?.formal_assessment || isAssessmentPolicy(policy.value)) &&
  !loading.value && !props.suspended && !assessmentRequestPending.value);
const pictureReady=computed(()=>open.value && policy.value?.vision_available===true && policy.value.tools_available===true
  && policy.value.consented && page.value && !page.value.formal_assessment && !props.suspended && !assessmentRequestPending.value
  && !pending.value && !receipt.value && !toolProblem.value && !useMyAnswer.value);
watch([open,view,signature,()=>props.accessToken,conversationId],()=>{
  if(!open.value || view.value!=="chat" || !turns.value.some(t=>t.id===photo.value?.id))photo.value=undefined;
});
watch([open,view,signature,()=>props.accessToken,conversationId,pictureReady],()=>{
  manualPreview.value="";
  if(!pictureReady.value)photo.value=undefined;
  if(!pictureReady.value&&view.value==="picture")view.value="chat";
});
const workReady=computed(()=>!!(policy.value?.enabled&&policy.value.consented&&policy.value.tools_available&&
  page.value&&!page.value.formal_assessment&&
  !props.suspended&&!assessmentRequestPending.value&&!loading.value));
const turnToolsAllowed = computed(() => !page.value?.formal_assessment && !assessmentRequestPending.value && !props.suspended);
const canShowContrast = computed(() => view.value === "chat" && policy.value?.tools_available && turnToolsAllowed.value);
function matchesCurrentVersion(response: AgentReply) {
  return policy.value && response.binding_id === policy.value.binding_id &&
    response.content_version_id === policy.value.content_version_id;
}
function canShowSteps(response: AgentReply) {
  return policy.value?.tools_available && turnToolsAllowed.value && matchesCurrentVersion(response);
}
function canShowLessonCheck(response: AgentReply) {
  return view.value === "chat" && page.value && policy.value?.tools_available && turnToolsAllowed.value && matchesCurrentVersion(response);
}
function canShowWorksheet(response: AgentReply) {
  return workReady.value && policy.value?.vision_available && view.value === "chat" && matchesCurrentVersion(response);
}
const reviewTime=ref(Date.now());
const askFromWork=computed(()=>workReady.value&&!busy.value&&!draft.value&&!pending.value&&!receipt.value&&!toolProblem.value&&!useMyAnswer.value);
function prepareLesson(text:string){
  if(!askFromWork.value)return;
  photo.value=undefined;
  view.value="chat";
  suggest(text);
  void nextTick(()=>input.value?.focus());
}
let workGeneration=0,syncingWork=false;
const accountPlan=computed(()=>workReady.value?policy.value?.work_plan??null:null);
provide(workAccount,{
  plan:accountPlan,
  async change(skill,key,action){
    if(!workReady.value||syncingWork||accountPlan.value?.keys[skill]!==key)throw Error();
    const current=generation,previous=policy.value,context=effectivePage();
    syncingWork=true; workGeneration++;
    try{
      const latest=checkedPolicy(await changeWorkPlan(props.accessToken,context,skill,key,action),context);
      if(current!==generation||!workReady.value||!previous||previous!==policy.value||
          latest.visibility_revision!==previous.visibility_revision||!latest.consented||
          !latest.tools_available||!latest.work_plan)throw Error();
      previous.work_plan=latest.work_plan;previous.daily_plan=latest.daily_plan;
      if(action==="start")saveReview(scopeFor(props.userId,context),skill,0);
    }finally{syncingWork=false;workGeneration++}
  }
});
const workItems=computed(()=>workReady.value?mergeReviews(reviews(scopeFor(props.userId,effectivePage()),reviewTime.value),accountPlan.value):[]);
const dueWork=computed(()=>!paused.value&&workItems.value.some(item=>isDue(item,reviewTime.value)));
watch(workReady,ready=>{if(!ready&&view.value==="work")view.value="chat"});
// Deep links only open a surface. They never supply an image, issue consent, or send a question.
let entryHandled=false;
watch(()=>route.fullPath,()=>{entryHandled=false});
watch([()=>route.query.tutor,()=>props.context?.page.course_id,loading,available,()=>policy.value?.consented,()=>route.query.review],async([entry,course])=>{
  if(entryHandled || (entry!=="scan" && entry!=="ask" && entry!=="work") || !course || course!==courseId.value ||
     loading.value || !available.value || !policy.value?.enabled || props.suspended || busy.value ||
     page.value?.formal_assessment || assessmentRequestPending.value)return;
  if(!open.value){
    if(entry==="ask")entryHandled=true;
    open.value=true;
    view.value="chat";
    if(entry==="ask" && policy.value.consented && conversationId.value)await restoreConversation(conversationId.value);
  }
  if(entry==="work"&&workReady.value){entryHandled=true;view.value="work"}
  if(entry==="scan" && pictureReady.value){
    entryHandled=true;
    scanOnEntry.value=true;
    view.value="picture";
  }
},{flush:"post"});
watch(open,visible=>{if(!visible)entryHandled=true});
async function sendPicture(question:string,picture:import("../agentPicture").Picture,preview:string,scan=false){
  if(!pictureReady.value || view.value!=="picture" || busy.value || loading.value)return;
  const current=generation,sendController=new AbortController();
  controller=sendController;busy.value=true;error.value="";
  try {
    const result=await askPicture(props.accessToken,effectivePage(),question,picture,`gqa:${crypto.randomUUID()}`,sendController.signal,scan);
    if(current!==generation || !pictureReady.value || view.value!=="picture")return;
    conversationId.value=result.conversation_id;
    photo.value=scan||result.worksheet ? {id:result.turn_id,preview} : undefined;
    turns.value=[{id:result.turn_id,question,status:"completed",response:result}];
    if(draft.value.trim()===question)draft.value="";
    nextTurns.value=null;pageChanged.value=false;view.value="chat";saveDraft();
  }catch(e){
    if(current!==generation)return;
    if(e instanceof ApiError && e.code==="global_qa_image_confirmation_required")
      error.value="这次图文确认已失效。请检查问题和预览，重新确认。";
    else if(e instanceof ApiError && (e.status===413 || e.code==="global_qa_image_invalid"))
      error.value="图片太大或无法识别，请裁到题目区域再试。";
    else if(e instanceof ApiError && e.code==="global_qa_budget_exhausted")
      error.value="当前助教调用额度不足，本次读图未发出。";
    else error.value="未能确认读图结果。请先查历史对话，避免重复发送。图片只在本页临时保留。";
  }finally{if(current===generation)busy.value=false}
}
async function send(retry = false, prepareProblem = false, interpret=false): Promise<void> {
  if (waitingForReceipt.value || assessmentRequestPending.value || (!canSend.value && !retry) || busy.value || props.suspended || !policy.value?.consented) return;
  if (policy.value.tools_available === false && (prepareProblem || toolProblem.value ||
      (retry && (pending.value?.payload.tool_problem || pending.value?.payload.prepare_problem)))) {
    error.value = "本次不能附带推演条件，请移除条件后再提问。"; return;
  }
  if (retry && pending.value?.payload.use_my_answer && !useMyAnswer.value) {
    pending.value = undefined; error.value = '作答共享已关闭。问题仍保留，请按当前共享范围重新发送。'; saveDraft(); return;
  }
  const action=storageAction(retry && pending.value ? pending.value.payload.message : draft.value);
  if(action){error.value=action;return}
  let payload: AgentAskPayload;
  let requestId: string;
  if (retry && pending.value) { payload = pending.value.payload; requestId = pending.value.id; }
  else {
    payload = { page: effectivePage(), conversation_id: conversationId.value, message: draft.value.trim(),
      explanation: explanation.value, use_my_answer: useMyAnswer.value,
      shared_answer: useMyAnswer.value ? props.context?.getSharedAnswer?.() || null : null,
      history_attempt_ids: useMyAnswer.value ? [...historyIds.value] : [] };
    if(interpret){
      if(!policy.value.interpret_available || useMyAnswer.value || toolProblem.value || prepareProblem ||
          page.value?.formal_assessment || draft.value.trim().length>600)return;
      payload.interpret_only=true;
      payload.explanation="hint";
    }
    if (toolProblem.value) payload.tool_problem = toolProblem.value;
    if (prepareProblem && !toolProblem.value) payload.prepare_problem = true;
    requestId = pending.value && JSON.stringify(pending.value.payload) === JSON.stringify(payload)
      ? pending.value.id : `gqa:${crypto.randomUUID()}`;
  }
  const current = generation; busy.value = true; error.value = ""; view.value = "chat";
  pending.value = { id: requestId, payload }; receipt.value = { id: requestId, page: payload.page }; saveDraft();
  sendingId.value = requestId;
  const controllerForAsk = new AbortController(); controller = controllerForAsk;
  try {
    const result = await agentAsk(props.accessToken, payload, requestId, controllerForAsk.signal);
    if (current !== generation) return;
    conversationId.value = result.conversation_id;
    const turn = { id: result.turn_id, question: payload.message, status: "completed", response: result };
    turns.value = [...turns.value.filter(t => t.id !== turn.id), turn];
    if (studioEnabled && motionMode.value==="immersive" && open.value) latestReply.value = turn.id;
    if (draft.value.trim() === payload.message) draft.value = "";
    toolProblem.value = undefined;
    pending.value = undefined; receipt.value = undefined; pageChanged.value = false; saveDraft();
  } catch (failure) {
    if (current !== generation) return;
    error.value = message(failure);
    if (failure instanceof ApiError && ["global_qa_memory_changed", "content_generation_changed", "content_version_changed", "client_request_id_conflict", "global_qa_retry_limit"].includes(failure.code)) pending.value = undefined;
    saveDraft();
  } finally {
    if(controller===controllerForAsk) sendingId.value="";
    if (current === generation) busy.value = false;
  }
}
async function restoreConversation(id: string, earlier = false): Promise<void> {
  if (!page.value || assessmentRequestPending.value) return;
  const current = generation; const sequence = ++conversationReadSequence;
  try {
    const result = await agentConversation(props.accessToken, page.value, id, earlier ? nextTurns.value ?? 0 : 0);
    if (current !== generation || sequence !== conversationReadSequence) return;
    showEarlierTurns = earlier;
    conversationId.value = result.id; turns.value = earlier ? [...result.turns, ...turns.value] : result.turns;
    toolProblem.value = undefined;
    nextTurns.value = result.next_offset ?? null;
    view.value = policy.value?.consented ? "chat" : "readback"; saveDraft();
  } catch (failure) {
    if (current !== generation || sequence !== conversationReadSequence) return;
    if (failure instanceof ApiError && failure.code === "global_qa_item_not_found") {
      conversationId.value = null; nextTurns.value = null;
      error.value = "课程或对话状态已变化。提问已保留，请重新确认当前上下文后发送。";
      saveDraft();
    } else error.value = message(failure);
  }
}
function newConversation(): void {
  if (busy.value || assessmentRequestPending.value) return;
  conversationId.value = null; turns.value = []; pending.value = undefined; receipt.value = undefined; view.value = "chat"; error.value = ""; saveDraft();
  toolProblem.value = undefined;
}
async function showView(target: "history" | "memory", more = false): Promise<void> {
  if (!page.value || busy.value) return;
  const current = generation; view.value = target;
  if (!assessmentRequestPending.value) error.value = "";
  try {
    if (target === "history") {
      const result = await agentConversations(props.accessToken, page.value, more ? nextConversations.value ?? 0 : 0);
      if (current === generation) { conversationList.value = more ? [...conversationList.value, ...result.items] : result.items; nextConversations.value = result.next_offset ?? null; }
    } else {
      const result = await agentMemories(props.accessToken, page.value, more ? nextMemories.value ?? 0 : 0);
      if (current === generation) { memories.value = more ? [...memories.value, ...result.items] : result.items; nextMemories.value = result.next_offset ?? null; }
    }
  } catch (failure) { if (current === generation) error.value = message(failure); }
}
async function shareChanged(): Promise<void> {
  historyIds.value = [];
  if (pending.value?.payload.use_my_answer) { pending.value = undefined; saveDraft(); }
  if (!useMyAnswer.value || !page.value) return;
  const current = generation;
  try { const result = await agentAnswerHistory(props.accessToken, page.value); if (current === generation && useMyAnswer.value) answerHistory.value = result.items; }
  catch (failure) { if (current === generation) error.value = message(failure); }
}
watch(historyIds, ids => {
  if (pending.value?.payload.use_my_answer && JSON.stringify(ids) !== JSON.stringify(pending.value.payload.history_attempt_ids)) {
    pending.value = undefined; saveDraft();
  }
}, { deep: true });
const moveLabel={
  prerequisite:"先补一个前置概念",contrast:"把容易混淆的两步分开",transfer:"换个条件再试",
  independent:"独立完成一题",recall:"先回想，再看讲义",quiet:""
};
const paused=ref(false);
const pauseKey=()=>"tutor-pause:"+courseId.value;
function syncPause(){
  reviewTime.value=Date.now();
  paused.value=[pauseKey(),"coach-dismiss:"+courseId.value].some(k=>{
    const until=readUiPreference(props.userId,k);return typeof until==="number"&&until>Date.now();
  });
}
window.addEventListener("os-coach-change",syncPause);
const pauseTimer=window.setInterval(syncPause,60000);
onBeforeUnmount(()=>{window.clearInterval(pauseTimer);window.removeEventListener("os-coach-change",syncPause)});
watch([open,signature,()=>props.userId],()=>{
  syncPause();
},{immediate:true});
function pauseAdvice(){
  writeUiPreference(props.userId,pauseKey(),Date.now()+86400000);
  paused.value=true;
  window.dispatchEvent(new Event("os-coach-change"));
}
const tutoring=computed(()=>{
  const current=policy.value;
  const advice=current?.tutoring;
  return !paused.value && current?.consented && current.tools_available && !assessmentRequestPending.value &&
    !props.suspended && !page.value?.formal_assessment && page.value?.point_source_id &&
    advice && advice.mode!=="quiet" && !receipt.value && !pending.value && !toolProblem.value &&
    !useMyAnswer.value && !draft.value && !busy.value ? advice : null;
});
const today=computed(()=> !paused.value && policy.value?.consented && policy.value.tools_available &&
  !assessmentRequestPending.value && !props.suspended && !page.value?.formal_assessment &&
  !page.value?.point_source_id && !page.value?.school_topic ? policy.value.daily_plan : null);
const revisit=computed(()=>policy.value?.consented && policy.value.tools_available && !assessmentRequestPending.value
  && !props.suspended && !page.value?.formal_assessment ? policy.value.revisit : null);
async function finishRevisit(){
  if(!revisit.value || !page.value || busy.value)return;
  const current=generation;busy.value=true;
  try{
    await agentForgetMemory(props.accessToken,page.value,revisit.value.id);
    if(current===generation && policy.value)policy.value.revisit=null;
  }catch(e){if(current===generation)error.value=message(e)}
  finally{if(current===generation)busy.value=false}
}
async function changeMemory(item: AgentMemory, forget = false): Promise<void> {
  if (!page.value || busy.value) return;
  if (forget && !window.confirm("遗忘这条记忆后，助教不会再引用它。原对话仍可单独回看。继续遗忘？")) return;
  const current = generation; busy.value = true;
  try {
    if (forget) await agentForgetMemory(props.accessToken, page.value, item.id);
    else await agentEditMemory(props.accessToken, page.value, item.id, memoryEditText.value.trim());
    if (current !== generation) return;
    if(policy.value?.revisit?.id===item.id)policy.value.revisit=null;
    if(policy.value && item.kind==="tutor_practice"){policy.value.practice=null;policy.value.daily_plan=null;}
    if(policy.value && item.kind==="work_review"){policy.value.work_plan=null;policy.value.daily_plan=null;}
    memoryEditId.value = null; pending.value = undefined;
    const refreshed = await agentMemories(props.accessToken, page.value);
    if (current === generation) { memories.value = refreshed.items; nextMemories.value = refreshed.next_offset ?? null; }
  } catch (failure) { if (current === generation) error.value = message(failure); }
  finally { if (current === generation) busy.value = false; }
}
async function forgetConversation(item: AgentConversation): Promise<void> {
  if (!page.value || busy.value || !window.confirm("删除这段对话及由它生成的记忆？课程作答不会改变。")) return;
  const current = generation; busy.value = true;
  try {
    await agentForgetConversation(props.accessToken, page.value, item.id);
    if (current !== generation) return;
    if(policy.value)policy.value.revisit=null;
    conversationList.value = conversationList.value.filter(c => c.id !== item.id);
    if (conversationId.value === item.id) { conversationId.value = null; turns.value = []; pending.value = undefined; saveDraft(); }
  } catch (failure) { if (current === generation) error.value = message(failure); }
  finally { if (current === generation) busy.value = false; }
}
function agendaHref(url:string):string|null{
  if(!url.startsWith("/learn?"))return safeHref(url);
  const params=new URLSearchParams(url.slice(7));
  const skill=params.get("review");
  if(!accountPlan.value?.items.some(r=>r.ready&&r.skill===skill)||
    params.get("courseId")!==courseId.value||params.get("pathType")!==page.value?.path_type||
    params.get("tutor")!=="work"||!skill)return null;
  return "/learn?"+new URLSearchParams({courseId:courseId.value,pathType:page.value!.path_type,tutor:"work",review:skill});
}
function safeHref(url: string): string | null {
  try {
    const parsed = new URL(url, window.location.origin);
    return url.startsWith("/learn/") && !url.includes("\\") && parsed.origin === window.location.origin
      ? parsed.pathname + parsed.search + parsed.hash : null;
  } catch { return null; }
}
function suggest(text: string): void {
  // A suggestion never replaces an unsent question and never initiates sending.
  if (draft.value || props.suspended || pending.value || receipt.value || busy.value || assessmentRequestPending.value) return;
  draft.value = text;
  input.value?.focus();
}
function askWithTool(problem: StudyProblem, question: string): void {
  if (busy.value || props.suspended || assessmentRequestPending.value || policy.value?.tools_available === false) return;
  useMyAnswer.value = false; historyIds.value = []; toolProblem.value = problem;
  draft.value = question; view.value = "chat";
  void nextTick(() => input.value?.focus());
}
const coachReady = computed(()=>studioEnabled && policy.value?.enabled && policy.value.consented &&
  !isAssessmentPolicy(policy.value) && policy.value.coach_available === true &&
  !page.value?.formal_assessment && !props.suspended && !assessmentRequestPending.value && !loading.value);
const coachSeed=ref<Problem>();
function startCoaching(problem?:StudyProblem){
  if(!coachReady.value||busy.value)return;
  if(problem && (problem.kind!=="replacement"||!isProblem(problem)))return;
  coachSeed.value=problem;
  view.value="coach";
}
watch(view,v=>{if(v!=="coach")coachSeed.value=undefined;});
async function openCoach(course:string,seed?:Problem) {
  if (course !== courseId.value || busy.value || !coachReady.value) return false;
  if (!open.value) await openPanel();
  if (!coachReady.value || course !== courseId.value || !open.value) return false;
  startCoaching(seed);
  return view.value==="coach";
}
async function openLessonHelp(scope:import("../api").CheckpointContext,prompt:string){
  const here=signature.value,actor=props.userId;
  const matches=()=>page.value && signature.value===here && actor===props.userId &&
    scope.course_id===page.value.course_id && scope.path_type===page.value.path_type &&
    scope.knowledge_point_source_id===page.value.point_source_id &&
    scope.content_version_id===policy.value?.content_version_id &&
    scope.course_path_binding_id===policy.value?.binding_id && !busy.value &&
    !props.suspended && !assessmentRequestPending.value && !page.value.formal_assessment &&
    policy.value?.tools_available===true;
  if(!matches())return false;
  if(!open.value)await openPanel();
  if(!matches() || !open.value || !policy.value?.consented || draft.value || pending.value ||
      receipt.value || toolProblem.value || useMyAnswer.value || view.value!=="chat")return false;
  suggest(prompt);
  return draft.value===prompt;
}
function readAgenda(course:string,version:string){
  if(!today.value||courseId.value!==course||version!==policy.value?.content_version_id||page.value?.path_type!=="beginner"||loading.value)return null;
  return {...today.value,tasks:today.value.tasks.flatMap(t=>{
    const url=agendaHref(t.url);
    return url?[{...t,url}]:[];
  })};
}
async function openAgentMode(course: string, mode: AgentLaunchMode, options?: AgentLaunchOptions): Promise<boolean> {
  const blocked = () => course !== courseId.value || busy.value || props.suspended ||
    assessmentRequestPending.value || loading.value;
  if (blocked()) return false;
  if (!open.value) await openPanel();
  if (blocked() || !open.value || !policy.value?.enabled) return false;

  if (!policy.value.consented || page.value?.formal_assessment || isAssessmentPolicy(policy.value)) {
    view.value = "chat";
    return true;
  }
  if ((mode === "picture" && !pictureReady.value) || (mode === "work" && !workReady.value) ||
      (mode === "tools" && policy.value.tools_available === false) || (mode === "coach" && !coachReady.value)) {
    view.value = "chat";
    error.value = "当前课程暂未开放该模式，已为你打开课程对话。";
    return true;
  }
  error.value = "";
  if (view.value === mode && mode !== "chat") return true;
  switch (mode) {
    case "picture":
      scanOnEntry.value = options?.scan !== false;
      view.value = "picture";
      break;
    case "work":
      view.value = "work";
      break;
    case "tools":
      openTools();
      break;
    case "coach":
      startCoaching();
      break;
    case "memory":
      await showView("memory");
      break;
    case "chat":
      view.value = "chat";
      if (options?.prompt && !draft.value && !pending.value && !receipt.value && !toolProblem.value && !useMyAnswer.value) {
        suggest(options.prompt);
      } else {
        await nextTick();
        input.value?.focus();
      }
  }
  return true;
}
defineExpose({ openCoach, openLessonHelp, openAgentMode, readAgenda });
watch(coachReady, ready=>{ if (!ready && view.value==="coach") view.value="chat"; });
function openTools(): void { view.value = 'tools'; error.value = ''; }
async function checkSuggestedProblem(problem: StudyProblem): Promise<void> {
  if (busy.value || props.suspended || assessmentRequestPending.value || policy.value?.tools_available === false) return;
  openTools(); await nextTick(); toolsPanel.value?.loadProblem(problem);
}
onBeforeUnmount(() => {
  stopReceiptWatch();
  saveDraft(); generation++; controller?.abort(); media?.removeEventListener("change", onMedia);
  window.clearInterval(visibilityInterval); visibilityController?.abort();
  if (visibilityTimeout !== null) window.clearTimeout(visibilityTimeout);
  window.removeEventListener("os-agent:assessment-started", invalidateVisibleHistory);
  window.removeEventListener("os-agent:assessment-pending", onAssessmentPending);
  window.removeEventListener("os-agent:assessment-uncertain", onAssessmentUncertain);
  window.removeEventListener("focus", onWindowFocus);
  window.removeEventListener(ASSESSMENT_INTENT_EVENT, onAssessmentIntentChange);
  window.removeEventListener("storage", onAssessmentStorage);
  document.removeEventListener("visibilitychange", onVisibilityChange);
  assessmentChannel?.close(); emit("dock", false);
});
</script>

<template>
  <template v-if="available !== false">
    <Teleport :to="navSlot ?? 'body'" :disabled="!inHeader">
      <button v-if="available && (!open || inHeader)" ref="trigger" class="agent-trigger" :class="{ 'agent-in-nav': inHeader }"
        type="button" :disabled="suspended" :aria-expanded="open" @click="open ? closePanel() : openPanel()">
        <template v-if="inHeader">
          <AssistantChip v-if="studioEnabled" small :working="answering" />
          <svg v-else viewBox="0 0 20 20" width="17" height="17" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.65">
            <path d="M17.5 9.4a7.4 7.4 0 0 1-9.8 7L2 18l1.3-5a7.5 7.5 0 1 1 14.2-3.6Z" stroke-linejoin="round" />
          </svg>{{ open ? "收起助教" : revisit || dueWork || today?.tasks.some(t=>t.due) ? "有复习" : "问助教" }}
        </template>
        <template v-else><CourseCharacter mini />{{revisit||dueWork?"有复习":"课程助教"}} <span aria-hidden="true">↗</span></template>
      </button>
    </Teleport>
    <dialog v-if="open" ref="panel" class="agent-panel" :class="{ 'agent-expanded': modal, 'cpu-agent':cpuLesson || freshLayout, 'short-panel':shortPanel }" :style="panelStyle" aria-labelledby="agent-title" @cancel="cancelPanel" @keydown.esc="!modal && closePanel()">
      <header class="agent-header"><div class="agent-identity">
        <AssistantChip v-if="studioEnabled" :working="answering" />
        <CourseCharacter v-else mini />
        <h2 id="agent-title">课程助教</h2></div><div><button v-if="!compact" type="button" @click="expanded = !expanded">{{ expanded ? '收起' : '展开' }}</button><button type="button" aria-label="关闭课程助教" @click="closePanel">关闭</button></div></header>
      <div class="agent-context"><strong>{{ pageLabel }}</strong><span v-if="view==='picture'">单次读图 · 不带入历史对话和个人记忆</span><span v-else-if="view==='work'||(view==='chat'&&photo)">逐步核算 · 表格不进入个人记忆，不计成绩</span><template v-else><span>当前课程资料{{ policy?.consented ? ' · 默认结合相关学习摘要' : '' }}</span><span>{{ useMyAnswer ? '本次已启用作答参考' : '作答正文未共享' }}</span></template></div>
      <div v-if="courses.length > 1 && !context && !route.query.courseId" class="agent-course"><label>课程 <select v-model="chosenCourse"><option value="" disabled>请选择当前课程</option><option v-for="course in courses" :key="course.id" :value="course.id">{{ course.title }}</option></select></label></div>
      <p v-if="suspended" class="agent-notice" role="status">请先恢复登录状态，提问草稿仍保留。</p>
      <div v-if="error && (view !== 'tools' || !policy?.consented || assessmentRequestPending || suspended)" class="agent-notice" role="alert"><p>{{ error }}</p><button v-if="storedAssessments.length && !busy" type="button" :disabled="suspended" @click="resumeAssessment">{{ recoveryCopy.resume_label }}</button><button v-else-if="pending && !busy && policy?.consented && !assessmentRequestPending" type="button" :disabled="suspended" @click="send(true)">重试刚才的问题</button><button v-else-if="!busy" type="button" :disabled="suspended" @click="confirmStatus">重新确认状态</button></div>
      <p v-if="waitingForReceipt && view==='chat'" class="agent-status" role="status">回答仍在生成，完成后会自动显示。</p>
      <button v-else-if="receipt && !busy && policy?.consented && view === 'chat'" type="button" :disabled="suspended" @click="recoverRequest()">读取上次提问进度</button>
      <p v-if="loading" class="agent-status" role="status">正在确认课程与助教状态…</p>
      <nav v-if="policy && !loading" class="agent-tabs" aria-label="助教功能"><button type="button" :aria-current="view === 'chat' ? 'page' : undefined" @click="view = 'chat'">对话</button><button v-if="workReady" :aria-current="view==='work'?'page':undefined" :disabled="busy" @click="view='work'">{{dueWork?'作业复练':'核对作业'}}</button><button v-if="coachReady" :aria-current="view==='coach'?'page':undefined" :disabled="busy" type="button" @click="startCoaching()">陪练</button><button v-if="!page?.formal_assessment && policy.tools_available !== false" type="button" :disabled="busy || assessmentRequestPending || suspended" :aria-current="view === 'tools' ? 'page' : undefined" @click="openTools">一起推演</button><button type="button" :disabled="busy" :aria-current="view === 'history' ? 'page' : undefined" @click="showView('history')">历史对话</button><button type="button" :disabled="busy" :aria-current="view === 'memory' ? 'page' : undefined" @click="showView('memory')">我的记忆</button><button v-if="policy.consented" type="button" :disabled="busy || assessmentRequestPending" @click="newConversation">新对话</button></nav>
      <section v-if="!loading && policy && !policy.consented && view === 'chat'" class="agent-consent"><h3>启用前了解一下</h3><p>{{ policy.recipient_summary || (policy.tools_available === false ? studentCopy.chat_intro : studentCopy.assistant_intro) }}</p><details class="agent-full-notice"><summary>{{ studentCopy.full_notice_label }}</summary><QaAnswerText :text="policy.notice"/></details><button class="agent-primary" type="button" :disabled="busy || suspended" @click="consent(true)">{{ studentCopy.enable_label }}</button><button type="button" @click="closePanel">暂不开启</button><div v-if="toolProblem && draft"><strong>你的问题</strong><p>{{ draft }}</p></div></section>
      <template v-else-if="!loading && policy && (policy.consented || view !== 'chat')">
        <template v-if="view==='picture' && pictureReady">
        <section v-if="manualPreview" class="agent-transcription">
          <button type="button" @click="manualPreview=''">返回选图</button>
          <TranscribeWork :preview="manualPreview" :owner="userId" :page="effectivePage()" :token="accessToken" :can-ask="askFromWork" @ask="prepareLesson"/>
        </section>
        <PictureQuestion :key="signature" v-show="!manualPreview" @manual="manualPreview=$event" :initial-text="draft" :initial-scan="scanOnEntry" :busy="busy" @cancel="view='chat'" @send="sendPicture" />
        </template>
        <WorkDesk v-else-if="view==='work' && workReady" :key="signature+policy.visibility_revision" :token="accessToken"
          :owner="userId" :page="effectivePage()" :items="workItems" :now="reviewTime" :target="route.query.review" :scan="!!pictureReady" :can-ask="askFromWork" @ask="prepareLesson"
          @photo="scanOnEntry=true;view='picture'"/>
        <CoachLab v-else-if="view==='coach' && coachReady && page" :key="signature+policy.visibility_revision"
          :token="accessToken" :page="effectivePage()" :owner="userId" :seed="coachSeed"
          :ask-enabled="!!policy.consented && policy.tools_available===true && !busy && !draft && !pending && !receipt && !toolProblem"
          @ask="askWithTool" @navigate="closePanel" />
        <section v-else-if="view === 'history'" class="agent-history"><p v-if="!conversationList.length">还没有保存的对话。</p><article v-for="item in conversationList" :key="item.id"><button type="button" :disabled="busy || suspended" @click="restoreConversation(item.id)">{{ item.title }}</button><button type="button" class="agent-subtle" :disabled="busy || suspended" @click="forgetConversation(item)">删除</button></article></section>
        <section v-else-if="view === 'memory'" class="agent-memory"><p>记忆帮助衔接疑问和调整讲法，不代表正式掌握度。</p><p v-if="!memories.length">目前没有可用记忆。助教会从你明确表达的偏好、目标和疑问中逐步整理。</p><article v-for="item in memories" :key="item.id"><span class="agent-tag">{{ memoryLabels[item.kind] ?? '讨论记录' }}{{ item.due ? ' · '+new Date(item.due*1000).toLocaleDateString('zh-CN')+' 复习' : item.manual ? ' · 你已纠正' : '' }}</span><template v-if="memoryEditId === item.id"><label :for="`memory-${item.id}`">修改记忆</label><textarea :id="`memory-${item.id}`" v-model="memoryEditText" maxlength="240"/><button type="button" :disabled="busy || suspended || !memoryEditText.trim()" @click="changeMemory(item)">保存修改</button><button type="button" @click="memoryEditId = null">取消</button></template><template v-else><p>{{ item.text }}</p><button v-if="!item.due && item.kind!=='tutor_practice' && item.kind!=='work_review'" type="button" :disabled="busy || suspended" @click="memoryEditId = item.id; memoryEditText = item.text">纠正</button><button type="button" :disabled="busy || suspended" @click="changeMemory(item, true)">{{item.due?"取消提醒并遗忘":"遗忘"}}</button></template></article><details><summary>关闭助教</summary><p>停止使用个人答疑上下文。对话与记忆可单独删除，课程作答保持原样。</p><button type="button" :disabled="busy || suspended" @click="consent(false)">关闭课程助教</button></details></section>
        <section v-else-if="view !== 'tools'" ref="threadBody" class="agent-thread" aria-label="答疑对话" aria-live="polite">
          <aside v-if="assessmentLimited && view === 'chat'" class="assessment-note" aria-label="测评期间的助教功能">
            <div role="status">
              <strong>{{ page?.formal_assessment ? '正式测评中：拍照上传与验算工具已暂停' : '拍照上传、手写批改与验算已暂停（有未交卷的测评）' }}</strong>
              <span>{{ page?.formal_assessment ? '为防泄题，正式测评期间仅开放概念提示（受限接口由服务端拦截并返回 HTTP 403）。交卷并离开测评后，拍照识别、手写作业批改与程序验算立即恢复。' : '当前账号有未交卷的正式测评，系统已按防泄题护栏自动隐藏拍照上传、手写批改、陪练与程序验算，仅开放概念提示。交卷退出后立即恢复。' }}</span>
            </div>
            <button v-if="page?.formal_assessment" type="button" @click="closePanel">返回作答</button>
            <RouterLink v-else-if="courseId && !busy" :to="{
              path: route.path === '/learn/record' ? '/learn/history' : '/learn/record',
              query: { courseId }
            }" @click="closePanel">{{ route.path === '/learn/record' ? '查看进行中的作答' : '去学习记录交卷以解锁拍照与工具' }} →</RouterLink>
          </aside>
          <button v-if="dueWork && view==='chat' && !busy && !draft && !receipt && !pending" type="button" class="agent-primary" @click="view='work'">已到时间的作业复练 · 换题再试 →</button>
          <aside v-if="today && view==='chat' && !revisit && !turns.length && !draft && !busy && !receipt && !pending && !toolProblem && !useMyAnswer" class="today" aria-label="今日安排">
            <header><strong>今天这样学</strong><span>已练 {{today.completed}} 项</span></header>
            <p v-if="!today.tasks.length">今天先到这里。{{today.next_due?"下次回想时间到了，我会在这里提醒你。":""}}</p>
            <template v-for="(task,i) in today.tasks" :key="task.url">
              <RouterLink v-if="agendaHref(task.url)" :to="agendaHref(task.url)!">
                <b>{{i+1}}</b><span>{{task.title}}<small>{{task.reason}} · 约 {{task.minutes}} 分钟</small></span><span aria-hidden="true">↗</span>
              </RouterLink>
            </template>
            <button type="button" @click="pauseAdvice">暂停建议 24 小时</button>
          </aside>
          <TutorPractice v-if="!today && view==='chat' && !paused && !revisit && !turns.length && !draft && !busy && !pending && !receipt && !toolProblem && !useMyAnswer && page && !page.formal_assessment && !suspended && !assessmentRequestPending && policy.consented && policy.tools_available && policy.practice"
            :key="signature+policy.visibility_revision+policy.practice.concept" :plan="policy.practice" :page="effectivePage()" :token="accessToken"
            @advance="policy.practice=$event" @pause="pauseAdvice" @ask="suggest" />
          <aside v-if="view==='chat' && revisit && !draft && !busy && !pending && !receipt && !toolProblem" class="revisit">
            <strong>到你约好的复习时间了</strong>
            <p>{{revisit.question}}</p>
            <button type="button" @click="suggest(revisit.question+' 我的想法是')">写下思路再问</button>
            <button type="button" @click="finishRevisit">结束提醒并遗忘</button>
          </aside>
          <aside v-if="view==='chat' && tutoring && !turns.length && !revisit" class="lesson-advice" aria-label="本课下一步">
            <span>根据本课练习</span>
            <h3>{{moveLabel[tutoring.mode]}}</h3>
            <p>{{tutoring.reason}}</p>
            <small v-if="tutoring.evidence">{{tutoring.evidence}}</small>
            <RouterLink v-if="tutoring.url && safeHref(tutoring.url)" :to="safeHref(tutoring.url)!" @click="closePanel">回看「{{tutoring.title}}」 →</RouterLink>
            <div><button type="button" @click="suggest(tutoring.prompt)">准备一个问题</button>
              <button type="button" @click="pauseAdvice">暂停 24 小时</button></div>
            <small>问题会放入草稿，由你决定是否发送。</small>
          </aside>
          <div v-else-if="!turns.length && !revisit && !(studioEnabled && answering)" class="agent-empty">
            <h3>{{ cpuLesson ? '哪一步还没想明白？' : '今天想弄懂什么？' }}</h3>
            <p>可以问概念、追问当前步骤，也可以让我带你回到相关图解。</p>
            <button type="button" :disabled="!!draft || !!pending || !!receipt || busy || suspended || assessmentRequestPending" @click="suggest('请用一个具体例子解释当前知识点。')">先用例子讲一遍</button>
            <button v-if="page?.point_source_id==='KP-03-050' && !page.formal_assessment && policy.tools_available"
              type="button" :disabled="!!draft || !!pending || !!receipt || busy || suspended || assessmentRequestPending"
              @click="suggest('银行家算法中，不安全就意味着已经死锁吗？请用一个反例解释。')">不安全就一定死锁吗？</button>
          </div>
          <article v-for="turn in turns" :key="turn.id" class="agent-turn" :class="{ 'reply-arrived': latestReply && turn.id===latestReply }">
            <p class="agent-question">{{ turn.question }}</p>
            <template v-if="turn.response">
              <div class="agent-evidence-bar" data-agent-evidence-bar role="group" aria-label="本次回答核验摘要">
                <span v-if="turn.response.citations.length" class="ev-chip ev-cited">引用课程原文 {{ turn.response.citations.length }} 条</span>
                <span v-else class="ev-chip ev-uncited">本次未引用课程原文</span>
                <span v-if="turn.response.tool_result" class="ev-chip ev-tool">程序逐步验算</span>
                <span v-if="turn.response.problem_suggestion && policy.tools_available !== false && turnToolsAllowed" class="ev-chip ev-tool">已整理可编辑题设</span>
                <span v-if="turn.response.worksheet && canShowWorksheet(turn.response)" class="ev-chip ev-work">作业步骤核对</span>
                <span v-if="turn.response.contrast && canShowContrast" class="ev-chip ev-contrast">反例变式对照</span>
                <span v-if="turn.response.conditional_steps?.length && canShowSteps(turn.response)" class="ev-chip ev-tool">条件推演 {{ turn.response.conditional_steps.length }} 步</span>
                <span v-if="turn.response.lesson_check && canShowLessonCheck(turn.response)" class="ev-chip ev-check">随堂迁移检验</span>
              </div>
              <details v-if="turn.response.conditional_steps?.length && canShowSteps(turn.response)" class="tutor-steps">
                <summary>按题设推演 · {{turn.response.conditional_steps.length}} 步</summary>
                <ol><li v-for="step in turn.response.conditional_steps" :key="step">{{step}}</li></ol>
                <small>按同一情境下的课程简化规则推导。</small>
              </details>
              <StudyToolTrace v-if="turn.response.tool_result" :result="turn.response.tool_result" />
              <div v-for="(part,index) in turn.response.paragraphs" :key="index" class="agent-paragraph">
                <span class="agent-tag">{{ part.kind === 'course' ? '课程资料解读' : part.kind === 'supplement' ? '通用补充 / 自行推导' : turn.response.worksheet?.kind === 'paging' ? '核对方式' : '需要确认' }}</span>
                <QaAnswerText :text="part.text" tables/>
                <div v-if="part.evidence_ids.length" class="agent-citation-refs" aria-label="本段引用">
                  <button v-for="citation in paragraphCitations(turn.response, part.evidence_ids)" :key="citation.id"
                    type="button" :aria-label="`查看资料 ${citation.number}：${citation.label}`"
                    :aria-controls="citationTarget(turn.id, citation.id)" @click="revealCitation(turn.id, citation.id)">[{{ citation.number }}]</button>
                </div>
              </div>
              <details v-if="turn.response.contrast && canShowContrast" class="case-pair">
                <summary>换个条件看 · {{turn.response.contrast.contrast}}</summary>
                <strong>{{turn.response.contrast.condition}}</strong>
                <p>{{turn.response.contrast.left}}</p>
                <p>{{turn.response.contrast.right}}</p>
                <div v-if="turn.response.contrast.calculation">程序复算 · {{turn.response.contrast.calculation}}</div>
                <button type="button" :disabled="!!draft || !!pending || !!receipt || busy || !!toolProblem"
                  @click="suggest(turn.response.contrast.test+' 我的判断是')">{{turn.response.contrast.test}} →</button>
              </details>
              <template v-if="(turn.response.worksheet || photo?.id===turn.id) && canShowWorksheet(turn.response)">
              <button v-if="turn.response.worksheet && photo?.id===turn.id" type="button" class="agent-reclassify"
                :aria-expanded="!!photo.reselect" @click="photo.reselect=!photo.reselect">
                {{photo.reselect?'返回识别表，放弃手填内容':'题型不对？对照原图改填'}}
              </button>
              <TranscribeWork v-if="photo?.id===turn.id && (!turn.response.worksheet || photo.reselect)" :preview="photo.preview" :owner="userId" :page="effectivePage()" :token="accessToken" :can-ask="askFromWork" @ask="prepareLesson"/>
              <div v-if="turn.response.worksheet" v-show="!(photo?.id===turn.id && photo.reselect)">
              <TraceLesson v-if="isTraceSheet(turn.response.worksheet)" :owner="userId" :page="effectivePage()" :sheet="turn.response.worksheet"
                 :preview="photo?.id===turn.id ? photo.preview : undefined" :can-ask="askFromWork" @ask="prepareLesson"/>
              <WorkReview v-else :owner="userId"
                :token="accessToken" :page="effectivePage()" :sheet="turn.response.worksheet" :preview="photo?.id===turn.id ? photo.preview : undefined"
                :can-ask="askFromWork" @ask="prepareLesson" />
              </div>
              </template>
              <section v-if="turn.response.problem_suggestion" class="agent-prepared-problem"><h4>{{ studyToolNames[turn.response.problem_suggestion.kind] }} · {{ studyCopy.prepared_title }}</h4><p>{{ studyCopy.prepared_help }}</p><button data-action="check-study-problem" type="button" :disabled="busy || suspended || assessmentRequestPending || policy.tools_available === false" @click="checkSuggestedProblem(turn.response!.problem_suggestion!)">{{ studyCopy.prepared_title }} →</button>
                <button v-if="coachReady && turn.response.problem_suggestion.kind==='replacement'" type="button"
                  :disabled="busy" @click="startCoaching(turn.response.problem_suggestion)">带着这道题先预测 →</button>
              </section>
              <div v-if="turn.response.citations.length" class="agent-sources">
                <p>参考课程资料 · {{ turn.response.citations.length }} 条</p>
                <p>可对照原文核查讲解；引用关联不代表逐句正确性已验证。</p>
                <details v-for="(citation,index) in turn.response.citations" :id="citationTarget(turn.id, citation.id)" :key="citation.id" :open="index === 0">
                  <summary>[{{ index + 1 }}] {{ citation.label }}</summary>
                  <blockquote v-if="citation.excerpt" class="agent-source-excerpt" data-math-literal>{{ citation.excerpt }}</blockquote>
                  <p v-else>这条回答当前不提供原文摘录，可打开对应课程核对。</p>
                  <RouterLink v-if="safeHref(citation.url)" :to="safeHref(citation.url)!" @click="followResource">打开对应课程</RouterLink>
                  <small>{{ citation.source }} · {{ citation.version }}</small>
                </details>
              </div>
              <div class="agent-links"><template v-for="resource in turn.response.resources" :key="resource.id"><RouterLink v-if="safeHref(resource.url)" :to="safeHref(resource.url)!" @click="followResource">{{ resource.kind === "interactive" ? "图解 · " : resource.kind === "image" ? "图片 · " : "" }}{{ resource.title }} ↗</RouterLink></template></div>
              <LessonCheck v-if="turn.response.lesson_check && canShowLessonCheck(turn.response)"
                :check="turn.response.lesson_check" :turn="turn.id" :token="accessToken" :page="effectivePage()"
                :disabled="busy || !!draft || !!pending || !!receipt || !!toolProblem" @ask="suggest" />
              <div class="agent-suggestions"><button v-for="text in turn.response.suggestions" :key="text" type="button" @click="suggest(text)">{{ text }}</button></div>
              <p v-if="turn.excluded_from_memory" class="agent-muted">此段已从后续答疑记忆中排除。</p>
            </template>
            <p v-else class="agent-muted">{{ turn.status === 'assessment_restricted' ? assessmentHistoryHidden : turn.status === 'processing' ? '这次提问仍在处理。' : '这次回答未完成，提问已保留。' }}</p>
          </article>
          <p v-if="studioEnabled && answering" class="agent-question">{{ pending?.payload.message }}</p>
          <p v-if="busy" class="agent-status" :class="{ 'reply-wait': studioEnabled && answering && motionMode==='immersive' }" role="status">{{ answering || !studioEnabled ? '正在参考课程资料并整理回答…' : '正在处理…' }}</p>
        </section>
        <div v-if="view==='chat' && photo" class="return-typing"><button type="button" @click="photo=undefined">收起原图，继续提问</button></div>
        <form v-else-if="view === 'chat'" class="agent-composer" @submit.prevent="send()">
          <p v-if="toolProblem" class="agent-tool-attached">已附{{ studyToolNames[toolProblem.kind] }}的本次条件 <button type="button" :disabled="busy" @click="toolProblem = undefined">移除</button></p>
          <p v-if="pageChanged" class="agent-muted">页面上下文已更新，保留的提问会参考当前页面；“重试刚才的问题”沿用原上下文。</p>
          <p v-if="storageWarning" class="agent-notice">此浏览器暂时无法保存本地草稿，刷新前请先复制提问。</p>
          <button v-if="exampleQuestion" class="cpu-example-action" type="button" @click="suggest(exampleQuestion)">
            将当前图解条件填入草稿 <span aria-hidden="true">↓</span>
          </button>
          <div class="agent-compose-heading"><label for="global-agent-question">你的问题</label><button v-if="pictureReady" type="button" class="picture-action" :disabled="busy" @click="scanOnEntry=false;view='picture'">＋ 拍照 / 看图</button><span id="agent-draft-count">{{ draft.length }}/2000 · 草稿随账号保留</span></div>
          <div class="agent-compose-entry">
            <textarea id="global-agent-question" ref="input" v-model="draft" maxlength="2000" rows="2" aria-describedby="agent-draft-count"/>
            <button class="agent-primary" type="submit" :disabled="!canSend">{{ busy ? '正在回答' : '发送' }}</button>
          </div>
          <div v-if="!assessmentLimited" class="agent-options"><label><input v-model="useMyAnswer" type="checkbox" :disabled="busy || suspended || !!page?.formal_assessment" @change="shareChanged">结合我的作答</label><label><input v-model="explanation" type="checkbox" true-value="full" false-value="hint" :disabled="busy || suspended || !!page?.formal_assessment">完整解析</label></div>
          <button v-if="policy.interpret_available && !toolProblem && !useMyAnswer && !page?.formal_assessment && !page?.school_question_id && !page?.exam_question_id && draft.trim().length>0 && draft.trim().length<=600" class="agent-prepare-action interpret" type="button" :disabled="!canSend" @click="send(false,false,true)">帮我理清题意</button>
          <button v-if="!toolProblem && !page?.formal_assessment && policy.tools_available !== false" data-action="prepare-study-problem" class="agent-prepare-action" type="button" :disabled="!canSend" @click="send(false, true)">{{ studyCopy.prepare_button }}</button>
          <details v-if="useMyAnswer" class="agent-sharing"><summary>本次共享的范围</summary><p>{{ context?.getSharedAnswer ? '会只读参考当前题的草稿。' : '此页面没有可共享的当前草稿，可选择下面的历史作答。' }}作答正文不会自动写入长期记忆。</p><label v-for="item in answerHistory" :key="item.id"><input v-model="historyIds" type="checkbox" :value="item.id" :disabled="!historyIds.includes(item.id) && historyIds.length >= 3">{{ item.question }} · {{ item.attempted_at.slice(0,10) }}</label></details>
        </form>
        <button v-if="view === 'history' && nextConversations !== null" type="button" :disabled="busy || suspended" @click="showView('history', true)">读取更早的对话</button>
        <button v-if="view === 'memory' && nextMemories !== null" type="button" :disabled="busy || suspended" @click="showView('memory', true)">读取更多记忆</button>
        <button v-if="(view === 'chat' || view === 'readback') && nextTurns !== null && conversationId" type="button" :disabled="busy || suspended" @click="restoreConversation(conversationId, true)">读取更早的对话内容</button>
      </template>
      <KeepAlive :max="1"><StudyToolsPanel v-if="view === 'tools' && page && !loading && policy?.enabled && !suspended && !assessmentRequestPending && policy.tools_available !== false" ref="toolsPanel" :key="`${userId}:${courseId}:${toolPanelGeneration}`" :access-token="accessToken" :page="effectivePage()" :owner="userId" @ask="askWithTool" /></KeepAlive>
    </dialog>
  </template>
</template>

<style scoped>
.agent-reclassify{min-height:44px;margin-top:8px;font-size:14px}
.agent-transcription{min-height:0;overflow:auto;overscroll-behavior:contain;padding:16px}
.agent-prepared-problem{padding:14px;border:1px solid var(--control-line);border-radius:12px;background:var(--lime-soft);margin:12px 0}.agent-prepared-problem h4{margin:0;font-size:15px}.agent-prepared-problem p{font-size:13px;margin:6px 0 12px}.agent-tool-attached{font-size:12px;display:flex;align-items:center;justify-content:space-between;gap:8px;background:var(--lavender-soft);padding:6px 10px;border-radius:8px;margin:0 0 10px}.agent-panel .agent-prepare-action{margin-top:8px;border-color:transparent;background:transparent;font-size:12px;min-height:36px;padding:4px 0;text-decoration:underline;text-underline-offset:3px}
.agent-trigger { position: fixed; right: 22px; bottom: 24px; z-index: 45; display: flex; align-items: center; gap: 10px; padding: 7px 16px 7px 8px; border: 1px solid var(--ink); border-radius: 15px; color: var(--panel); background: var(--accent); box-shadow: var(--brand-shadow); font: 700 14px/1.5 var(--ui-font); cursor: pointer; }
.agent-trigger > span:last-child { margin-left: 8px; font-size: 20px; }
.agent-trigger:disabled { color: var(--muted); background: var(--tint); box-shadow: none; cursor: default; }
.agent-trigger.agent-in-nav {
  position: static;
  z-index: auto;
  gap: 6px;
  min-height: 44px;
  padding: 6px 11px;
  white-space: nowrap;
  color: var(--accent);
  font: 600 14px/1.3 var(--ui-font);
  background: var(--panel);
  border: 1px solid var(--line);
  border-radius: 10px;
  box-shadow: none;
}
.agent-trigger.agent-in-nav:hover { background: var(--tint); }
@media(max-width: 520px) {
  .agent-trigger.agent-in-nav { padding: 4px 6px; gap: 3px; font-size: 13px; }
}
@media(max-width:354px){
  .agent-in-nav .assistant-chip.small{display:none}
}
.agent-panel { position: fixed; z-index: 70; inset: 14px 14px 14px auto; width: 420px; max-width: calc(100vw - 28px); height: calc(100dvh - 28px); display: flex; flex-direction: column; background: var(--panel); border: 1px solid var(--ink); border-radius: 20px; box-shadow: 5px 6px 0 var(--ink); color: var(--ink); padding: 0; margin: 0; font: 15px/1.75 var(--ui-font); overflow: clip; }
.agent-panel.agent-expanded { inset: 3dvh auto auto 50%; transform: translateX(-50%); width: min(900px,96vw); height: 94dvh; max-height: 94dvh; margin: 0; }
.agent-panel::backdrop { background: #22233370; }
.agent-header { display: flex; flex-shrink: 0; align-items: center; justify-content: space-between; gap: 12px; padding: 8px 16px; border-bottom: 1px solid var(--ink); background: var(--lavender); }
.agent-header h2 { font-size: 21px; margin: 0; }
.agent-header > div { display: flex; align-items: center; gap: 6px; }
.agent-header .agent-identity { gap: 10px; }
.agent-panel button, .agent-panel select { font: 600 13px/1.5 var(--ui-font); border: 1px solid var(--control-line); border-radius: 9px; background: var(--panel); color: var(--ink); padding: 8px 12px; min-height: 44px; cursor: pointer; }
.agent-panel button:hover:not(:disabled) { background: var(--lime-soft); border-color: var(--ink); }
.agent-panel button:disabled { color: var(--muted); background: var(--tint); border-color: var(--line); border-style: dashed; cursor: default; }
.agent-panel button:focus-visible, .agent-panel textarea:focus-visible, .agent-panel select:focus-visible, .agent-trigger:focus-visible { outline: 3px solid var(--accent); outline-offset: 3px; }
.agent-panel .agent-primary { background: var(--accent); border-color: var(--ink); color: var(--panel); box-shadow: 2px 3px 0 var(--ink); }
.agent-panel .agent-primary:hover:not(:disabled) { background: var(--ink); color: var(--panel); }
.agent-panel .agent-primary:disabled { color: var(--muted); background: var(--tint); border-color: var(--line); box-shadow: none; }
.agent-context { display: flex; flex-wrap: wrap; flex-shrink: 0; align-items: baseline; gap: 2px 12px; background: var(--lavender-soft); padding: 8px 16px; font-size: 12px; color: var(--muted); border-bottom: 1px solid var(--line); }
.agent-context strong { display: block; color: var(--ink); font-size: 14px; }
.agent-context span { display: block; }
.agent-course { padding: 8px 20px; }
.agent-tabs { display: flex; flex-shrink: 0; gap: 6px; flex-wrap: wrap; border-bottom: 1px solid var(--line); padding: 6px 12px; }
.agent-tabs button { border-color: transparent; background: transparent; padding-inline: 10px; }
.agent-tabs button[aria-current] { background: var(--lime); color: var(--ink); border-color: var(--ink); box-shadow: 2px 2px 0 var(--ink); }
.agent-thread, .agent-history, .agent-memory, .agent-consent { padding: 22px; overflow: auto; flex: 1; min-height: 0; min-width: 0; overscroll-behavior: contain; }
.agent-consent h3 { margin-top: 0; }
.agent-consent button { margin: 12px 8px 0 0; }
.lesson-advice{background:#f3f5ff;border:1px solid #d7dcfe;color:#212842;padding:16px;border-radius:16px;font-size:14px;line-height:1.65}
.lesson-advice span{color:#3445a5;font-size:13px;font-weight:650}
.lesson-advice h3{font-size:19px;margin:6px 0}
.lesson-advice p{margin:6px 0 10px}
.lesson-advice div{display:flex;gap:8px;flex-wrap:wrap;margin:10px 0}
.agent-panel .lesson-advice button:first-child{color:white;background:#344bcd;border-color:#344bcd}
.lesson-advice small{display:block;font-size:12px;color:#535970}
.agent-empty button+button{margin-left:6px}
.agent-empty { border: 1px solid var(--ink); border-radius: 15px; background: var(--lime-soft); padding: 20px; }
.agent-empty h3 { font-size: 21px; margin: 0 0 10px; line-height: 1.5; }
.agent-empty p, .agent-muted { color: var(--muted); font-size: 13px; }
.agent-empty button { margin-top: 12px; background: var(--panel); }
.agent-panel.cpu-agent { border-color: var(--line); box-shadow: 0 12px 60px -18px #17244144; }
.cpu-agent .agent-header { background: var(--paper); border-color: var(--line); }
.cpu-agent .agent-header h2 { font-size: 18px; }
.cpu-agent .agent-context { background: #f1f4ff; padding-block: 10px; }
.cpu-agent .agent-tabs button { padding-inline: 8px; }
.cpu-agent .agent-tabs button[aria-current] { color: var(--accent); background: #e8eeff; border-color: transparent; box-shadow: none; }
.cpu-agent .agent-empty { background: white; border-color: var(--line); border-radius: 14px; padding: 16px; }
.cpu-agent .agent-empty h3 { font-size: 18px; }
.cpu-agent .agent-empty p { margin-block: 7px; }
.cpu-agent .agent-primary { border-color: var(--accent); box-shadow: none; }
.cpu-agent button.cpu-example-action { width: 100%; color: var(--accent); border: 1px solid #ced7f5; background: #f2f5ff; text-align: left; margin: 0 0 6px; }
.cpu-agent button.cpu-example-action > span { float: right; }
.agent-question { margin: 6px 0 20px 24px; padding: 13px 16px; border: 1px solid var(--ink); border-radius: 14px 14px 3px 14px; background: var(--accent); color: var(--panel); white-space: pre-wrap; overflow-wrap: anywhere; }
.agent-turn + .agent-turn { margin-top: 30px; }
.agent-evidence-bar { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 12px; }
.ev-chip { padding: 4px 9px; border-radius: 7px; font-size: 12px; font-weight: 600; line-height: 1.5; color: var(--accent); background: #f3f5ff; }
.ev-cited { background: var(--lime-soft); color: var(--success-ink); }
.ev-uncited { background: var(--paper); color: var(--muted); }
.ev-contrast, .ev-check { background: var(--lavender-soft); color: #543ba4; }
@media(prefers-reduced-motion:no-preference){
  .reply-arrived .agent-paragraph:first-of-type {animation:reply-in .34s ease-out}
  .agent-thread .reply-wait { position:relative; overflow:hidden; background:#f1efff; }
  .reply-wait::after { content:""; position:absolute; left:0; bottom:0; width:42%; height:3px; background:linear-gradient(90deg,transparent,#8265f7,#2f56d8,transparent);animation:waiting 1.35s ease-in-out infinite }
  @keyframes waiting { from{transform:translateX(-105%)} to{transform:translateX(245%)} }
  @keyframes reply-in {from{opacity:.55;transform:translateY(7px)}}
}
.agent-tag { font-size: 12px; color: var(--ink); background: var(--lavender); padding: 4px 8px; border: 1px solid var(--ink); border-radius: 6px; }
.agent-paragraph + .agent-paragraph { margin-top: 14px; }
.agent-citation-refs { display: flex; flex-wrap: wrap; gap: 6px; }
.agent-citation-refs button { color: var(--accent); min-width: 44px; }
.agent-source-excerpt { margin: 8px 0; padding: 10px 12px; border-left: 3px solid var(--accent); background: var(--tint); white-space: pre-wrap; overflow-wrap: anywhere; color: var(--ink); }
.agent-sources { border-top: 1px solid var(--line); padding-top: 12px; margin-top: 20px; font-size: 12px; color: var(--muted); }
.agent-sources summary { cursor: pointer; min-height: 44px; color: var(--accent); }
.agent-sources p { margin: 10px 0; }
.agent-sources small { display: block; margin-top: 3px; overflow-wrap: anywhere; }
.agent-panel a { color: var(--accent); text-underline-offset: 3px; }
.agent-links, .agent-suggestions { display: flex; gap: 8px; flex-wrap: wrap; margin-top: 12px; font-size: 13px; }
.agent-suggestions button { max-width: 100%; white-space: normal; overflow-wrap: anywhere; text-align: left; }
.agent-composer { border-top: 1px solid var(--ink); padding: 10px 16px 6px; overflow: auto; max-height: 45%; flex-shrink: 0; background: var(--paper); }
.assessment-note {
  display: flex; flex-wrap: wrap; align-items: center; gap: 6px 12px;
  margin-bottom: 14px; padding: 12px 14px; border-radius: 13px; background: #fff4cf;
  border: 1px solid #e2bc54;
  color: #544318; font-size: 13px; line-height: 1.6;
}
.assessment-note div { flex: 1 1 16em; }
.assessment-note strong { display: block; margin-bottom: 3px; color: #49350a; font-size: 14px; }
.assessment-note a, .assessment-note button {
  display: inline-flex; align-items: center; min-height: 38px; font-weight: 650; color: #293eb3;
}
.agent-compose-heading { display: flex; justify-content: space-between; align-items: baseline; flex-wrap: wrap; gap: 2px 12px; margin-bottom: 6px; color: var(--muted); font-size: 11px; }
.return-typing{padding:8px 14px max(8px,env(safe-area-inset-bottom));border-top:1px solid var(--line);text-align:right}
.case-pair{background:#f2f0ff;color:#292443;border:1px solid #ddd5fc;line-height:1.6;border-radius:14px;padding:0 14px 4px;margin-block:14px}
.case-pair summary{cursor:pointer;padding:12px 0;font-weight:700}
.case-pair p,.case-pair div{font-size:14px;margin:10px 0;padding:8px 10px;border-radius:10px;background:white}
.case-pair div{background:#e3f7bd}
.agent-panel .case-pair button{color:#3442a3;text-align:left;border:0;background:transparent;padding-left:0}
.today{background:white;border:1px solid #e4e1da;border-radius:18px;padding:16px;margin-bottom:14px}
.today header,.today a{display:flex;align-items:center;justify-content:space-between;gap:12px}
.today header{margin-bottom:10px}.today header span,.today small{color:#656374;font-size:13px}
.today a{color:#26243b;text-decoration:none;padding:12px 0;border-top:1px solid #efedf4;line-height:1.6}
.today a:hover,.today a:focus-visible{color:#2c47c7}.today b{background:#e2f58a;border-radius:11px;min-width:32px;text-align:center;line-height:32px}
.today a:nth-of-type(2) b{background:#ffbea5}.today a:nth-of-type(3) b{background:#cec4ff}
.today a span:first-of-type{flex:1}.today small{display:block}.today button{font-size:12px;color:#544c76;min-height:40px;background:#f5f3fb;border:0;border-radius:12px;padding:0 12px}
.agent-composer .interpret{margin-right:10px;min-height:38px;padding:4px 10px}
.tutor-steps{padding:12px 16px;margin-bottom:16px;background:#eff8dc;border-radius:14px;line-height:1.7;overflow-wrap:anywhere}
.tutor-steps summary{cursor:pointer;font-weight:650}.tutor-steps ol{padding-left:1.4em}.tutor-steps li+li{margin-top:.45em}
.revisit{background:#f0ecff;padding:16px;margin:0 0 18px;border-radius:14px;line-height:1.6}
.revisit button{background:white;border:1px solid #d8d2ec;border-radius:10px;padding:8px;min-height:42px;margin:4px}
.agent-compose-heading .picture-action {min-height:38px;padding:5px 12px;border-radius:12px;background:#e5f6ba;color:#20391b;font-weight:650}
.agent-compose-heading label, .agent-memory label { display: block; font-size: 12px; color: var(--muted); }
.agent-memory label { margin-bottom: 6px; }
.agent-compose-entry { display: flex; align-items: flex-end; gap: 8px; }
.agent-compose-entry textarea { flex: 1; min-width: 0; }
.agent-compose-entry button { flex-shrink: 0; }
.agent-panel textarea { width: 100%; box-sizing: border-box; resize: vertical; min-height: 56px; max-height: 128px; border: 1px solid var(--control-line); border-radius: 10px; padding: 8px 10px; background: var(--panel); color: var(--ink); font: inherit; }
.agent-panel textarea::placeholder { color: var(--muted); opacity: 1; }
.agent-options { display: flex; gap: 4px 12px; flex-wrap: wrap; font-size: 12px; margin-top: 2px; }
.agent-options label, .agent-sharing label { display: flex; align-items: center; gap: 6px; min-height: 44px; }
.agent-options input, .agent-sharing input { accent-color: var(--accent); }
.agent-sharing { font-size: 12px; margin: 8px 0; }
.agent-sharing label { margin: 6px 0; }
.agent-notice { padding: 12px 15px; margin: 10px 14px; background: var(--coral-soft); color: var(--danger-ink); border: 1px solid var(--danger-ink); border-radius: 10px; font-size: 13px; }
.agent-notice p { margin: 0 0 8px; }
.agent-status { padding: 14px 18px; margin: 12px; border-radius: 10px; color: var(--ink); background: var(--lime-soft); font-size: 13px; }
.agent-history article { display: flex; justify-content: space-between; gap: 10px; border-bottom: 1px solid var(--line); padding: 12px 0; }
.agent-history article > button:first-child { text-align: left; border: 0; flex: 1; }
.agent-memory article { padding: 18px 0; border-bottom: 1px solid var(--line); }
.agent-memory p { font-size: 14px; }
.agent-memory article button { margin-right: 6px; }
.agent-memory details { margin-top: 24px; font-size: 13px; }
.agent-panel .agent-subtle { border-color: transparent; color: var(--danger-ink); background: transparent; }
@media (max-width: 1099px) {
  .agent-panel.agent-expanded { inset: 0; transform: none; width: 100vw; max-width: 100vw; height: 100dvh; max-height: 100dvh; border-radius: 0; border: 0; }
  .agent-header { padding: 8px 14px; }
  .agent-composer { padding-bottom: max(6px,env(safe-area-inset-bottom)); }
  .agent-compose-entry textarea { font-size: 16px; }
  .agent-trigger { right: 14px; bottom: 18px; }
  .agent-thread { padding: 18px; }
  .agent-context { padding: 6px 16px; }
}
@media (max-width: 440px) {
  .cpu-agent .agent-context { padding: 6px 12px; line-height: 1.55; }
  .cpu-agent .agent-tabs { padding: 4px 6px; gap: 0; justify-content: space-between; }
  @media(max-width:370px){.cpu-agent .agent-tabs{display:grid;grid-template-columns:repeat(4,minmax(0,1fr))}}
  .cpu-agent .agent-tabs button { padding: 5px 4px; font-size: 12px; }
  .cpu-agent .agent-thread { padding: 12px; }
  .cpu-agent .agent-composer { padding: 8px 12px max(6px,env(safe-area-inset-bottom)); }
  .cpu-agent .agent-empty { padding: 12px; }
  .cpu-agent .agent-empty button { margin-top: 3px; }
  .cpu-agent .agent-empty h3 { margin: 0; font-size: 16px; }
}
@media(max-width:1099px) {
  .agent-panel.agent-expanded { top:var(--panel-top,0px);bottom:auto;height:var(--panel-height,100dvh);max-height:var(--panel-height,100dvh) }
  .agent-panel.short-panel {overflow-y:auto;overscroll-behavior:contain}
  .short-panel .agent-header {position:sticky;top:0;z-index:2;padding:2px 10px;background:#fff}
  .short-panel .agent-header h2 {font-size:16px}
  .short-panel .agent-context {padding:3px 10px;font-size:12px;line-height:1.45}
  .short-panel .agent-context strong{font-size:13px}
  .short-panel .agent-tabs{padding-block:2px;flex-wrap:nowrap;overflow-x:auto}
  .short-panel .agent-tabs button{flex:none}
  .short-panel .agent-thread,.short-panel .agent-memory,.short-panel .agent-history,.short-panel .agent-consent{min-height:140px;padding:8px 12px}
  .short-panel .agent-empty {padding:10px}
  .short-panel .agent-empty h3{font-size:16px}
  .short-panel .agent-empty p {margin:4px 0}
  .short-panel .agent-composer {padding:5px 12px max(3px,env(safe-area-inset-bottom));max-height:none;overflow:visible}
  .short-panel .agent-compose-heading {margin:0 0 3px}
  .short-panel .agent-compose-entry textarea {height:46px;min-height:46px;padding:7px 10px}
}
@media(max-width:1099px) and (min-width:650px) {
  .short-panel:has(.agent-thread+.agent-composer) {
    display:grid;grid-template-columns:minmax(0,1.25fr) minmax(0,1fr);grid-template-rows:auto auto auto;
    align-content:start;align-items:start;
  }
  .short-panel:has(.agent-thread+.agent-composer)>*{grid-column:1/-1}
  .short-panel:has(.agent-thread+.agent-composer) .agent-thread{grid-column:1;max-height:calc(var(--panel-height,100dvh) - 140px)}
  .short-panel:has(.agent-thread+.agent-composer) .agent-composer{grid-column:2;border-top:0;border-left:1px solid var(--line)}
  .short-panel .agent-compose-entry textarea{height:80px}
}
@media (prefers-reduced-motion: reduce) { .agent-panel { scroll-behavior: auto; } }
</style>
