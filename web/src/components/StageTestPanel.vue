<script setup lang="ts">
import { topicLabel } from "../learningLabels";
import { studioEnabled, useMotionMode } from "../motionStudio";
import QuestionNavigator from "./QuestionNavigator.vue";
import { finalScopeReviewPending } from "../finalReviewScope";
import { captureSessionRequest, isSameUserTokenRotation } from "../authSession";
import {
  AssessmentIntentError, assessmentRoute, assessmentSession, assessmentSnapshot, cancelAssessment, existingAssessment, finishAssessment,
  reserveAssessment, resolveAssessment, type AssessmentIntent, type AssessmentScope
} from "../assessmentIntent";
import recoveryCopy from "../data/assessmentRecoveryCopy.json";
import { computed, nextTick, onBeforeUnmount, ref, useId, watch } from "vue";
import {
  ApiError,
  assembleStage,
  completeRemediation,
  createLearningSession,
  evaluateStage,
  fenceStageAssembly,
  loadQuestionAsset,
  loadRemediationPlan,
  loadStageAttempt,
  saveLearningPosition,
  submitQuestionAttempt,
  type LearningOverview,
  type LearningStageOverview,
  type RemediationPlan,
  type StageAssembly,
  type StageAttemptDetail,
  type StageEvaluation,
  type StageQuestion
} from "../api";
import {
  clearRemediationRecoveryHint,
  loadRemediationRecoveryHint,
  saveRemediationRecoveryHint,
  type RemediationRecoveryHint
} from "./remediationRecovery";
import {
  stageEvaluationState,
  type StageTestTarget
} from "./stageTest";

const props = defineProps<{
  accessToken: string;
  target: StageTestTarget | null;
}>();
const questionIdPrefix = useId();
const mode = useMotionMode();
function jumpToQuestion(index:number) {
  const target = document.getElementById(`${questionIdPrefix}-question-${index}-number`);
  if (!target || !panelRoot.value?.contains(target)) return;
  target.focus({preventScroll:true});
  target.scrollIntoView?.({block:"start",behavior:mode.value==="immersive"?"smooth":"auto"});
}

const emit = defineEmits<{
  closed: [];
  overviewChanged: [];
}>();

const CONFIDENCE_CHOICES = [
  { value: 0.2, label: "不太确定" },
  { value: 0.5, label: "一般确定" },
  { value: 0.8, label: "比较有把握" }
] as const;
const currentCourse = ref<LearningOverview | null>(null);
const currentStage = ref<LearningStageOverview | null>(null);
const currentMode = ref<"stage" | "final_review" | "chapter_practice">("stage");
const currentPathType = ref<"beginner" | "final_review" | "exam_408">(
  "beginner"
);
const sessionId = ref<string | null>(null);
const attempt = ref<StageAttemptDetail | null>(null);
const answers = ref<Record<string, string>>({});
const confidences = ref<Record<string, number>>({});
const evaluation = ref<StageEvaluation | null>(null);
const remediation = ref<RemediationPlan | null>(null);
const assembly = ref<StageAssembly | null>(null);
const assetPreviews = ref<
  Record<string, { url: string; contentType: string }>
>({});
const loading = ref(false);
const error = ref<string | null>(null);
const bindingGenerationChanged = ref(false);
const message = ref<string | null>(null);
const pendingRecovery = ref<RemediationRecoveryHint | null>(
  loadRemediationRecoveryHint()
);
const currentIntent = ref<AssessmentIntent | null>(null);
const retryAssembly = ref<"start" | "retest" | null>(null);
const recoveryHref = ref<string | null>(null);
const storageUnavailableMessage = `${recoveryCopy.storage_unavailable.split("，")[0]}。`;
const panelRoot = ref<HTMLElement | null>(null);
let startGeneration = 0;
let actionGeneration = 0;
const pendingQuestionSubmissions = new Map<
  string,
  { response: string; confidence: number | undefined; clientEventId: string }
>();

const allSubmitted = computed(
  () =>
    attempt.value !== null &&
    attempt.value.questions.every((question) => question.response !== null)
);
const awaitingTeacher = computed(
  () =>
    attempt.value?.questions.some(
      (question) => question.review_status === "pending_teacher"
    ) ?? false
);
const evaluationState = computed(() =>
  evaluation.value === null ? null : stageEvaluationState(evaluation.value)
);
const finalReviewMode = computed(() => currentMode.value === "final_review");
const chapterPracticeMode = computed(
  () => currentMode.value === "chapter_practice"
);
const v3Attempt = computed(
  () =>
    attempt.value?.blueprint_source_id === "FINAL-REVIEW-V3" ||
    attempt.value?.blueprint_source_id === "FINAL-REVIEW-CHAPTER-V3"
);
const displayedStageOrder = computed(
  () => currentStage.value?.stage_order ?? pendingRecovery.value?.stage.stageOrder
);
const displayedStageChapter = computed(
  () => currentStage.value?.chapter ?? pendingRecovery.value?.stage.chapter
);

function errorText(caught: unknown): string {
  if (caught instanceof ApiError) {
    if (caught.status === 401) return "登录状态已失效，请重新登录后继续。";
    if (caught.status === 403) return "当前账号暂时无法使用此功能，请返回学习首页检查权限。";
    if (caught.status >= 500) return "服务暂时不可用，请稍后重试当前操作。";
    const labels: Record<string, string> = {
      stage_already_passed: "该阶段已经通过，无需重复作答。",
      stage_retest_opportunities_exhausted: "该阶段的重测机会已经用完。",
      insufficient_no_repeat_pool: "当前阶段没有足量的合规题目，已安全停止组卷。",
      retest_weak_point_coverage_missing: "本次组卷未能覆盖全部薄弱点，已停止生成重测。请先继续补学。",
      stage_attempt_contains_unreviewed_question: "简答题正在等待教师复核。",
      remediation_completion_required: "请先完成并确认补弱学习。",
      content_version_not_published: "课程内容尚未通过发布门禁。",
      school_final_legacy_pool_isolated: "旧期末题库已隔离，不能新建练习。已有作答记录仍保留。",
      content_under_review: "课程正在审核，请返回学习首页查看当前状态。",
      content_generation_changed: "课程或验收权限已更新，请回到学习首页重新进入。",
      teacher_review_read_only: "当前账号用于只读审核，不能提交作答。",
      review_qa_delta_limit_reached: "本次验收额度已用完，请联系课程负责人安排下一轮验收。",
      review_qa_delta_not_allowed: "本次验收未开放这项操作，请联系课程负责人。",
      review_qa_ledger_missing: "验收授权尚未准备完成，请联系课程负责人后再试。",
      review_qa_authorization_inactive: "本次验收授权已结束，请返回学习首页。",
      review_qa_ledger_expired: "本次验收授权已到期，请联系课程负责人。",
      final_review_diagnostic_snapshot_invalid:
        "课程内容或本卷校验已变化，已收起旧题面，请回到期末复习重新开始。",
      final_review_v3_blueprint_invalid:
        "课程内容或本卷校验已变化，已收起旧题面，请回到期末复习重新开始。",
      content_version_mismatch:
        "课程内容已变化，已收起旧题面，请回到期末复习重新开始。",
      content_version_not_current:
        "课程内容已变化，已收起旧题面，请回到期末复习重新开始。",
      final_review_diagnosis_already_completed:
        "教师复核已完成，期末诊断已经更新；正在刷新正式复习计划。",
      exam_408_session_generation_changed:
        "408 内容批次已经更新，旧答题页已安全收起；请回到当前路径重新进入。"
    };
    return labels[caught.code] ?? "操作暂未完成，请检查当前状态后重试。";
  }
  return "暂时无法连接服务，请稍后重试当前操作。";
}

// R16 has no fence endpoint. Only an explicit domain rejection can conclude
// a local intent. A lost response or an unknown status must remain recoverable.
async function reconcileRejection(error: ApiError, ...args: Parameters<typeof fenceStageAssembly>) {
  if (import.meta.env.VITE_OS_API_CONTRACT !== "production-r16") return fenceStageAssembly(...args);
  if (error.status === 409 && [
    "stage_already_passed", "stage_retest_opportunities_exhausted",
    "final_review_diagnosis_already_completed", "insufficient_no_repeat_pool",
    "retest_weak_point_coverage_missing", "school_final_legacy_pool_isolated"
  ].includes(error.code)) return {status:"cancelled"} as const;
  throw error;
}

function canRetryAssembly(code: string): boolean {
  return !["stage_already_passed", "stage_retest_opportunities_exhausted",
    "final_review_diagnosis_already_completed"].includes(code);
}

function setActionError(caught: unknown): void {
  // Invalidating the session below can make the caller's finally guard false.
  loading.value = false;
  bindingGenerationChanged.value =
    caught instanceof ApiError &&
    caught.code === "exam_408_session_generation_changed";
  if (bindingGenerationChanged.value) {
    clearAssetPreviews();
    sessionId.value = null;
    attempt.value = null;
    answers.value = {};
    confidences.value = {};
    evaluation.value = null;
    remediation.value = null;
    clearRecovery();
  }
  if (
    caught instanceof ApiError &&
    [
      "final_review_diagnostic_snapshot_invalid",
      "final_review_v3_blueprint_invalid",
      "content_version_mismatch",
      "content_version_not_current",
      "content_generation_changed",
      "content_under_review",
      "teacher_review_read_only",
      "review_qa_authorization_inactive",
      "review_qa_ledger_expired",
      "final_review_diagnosis_already_completed"
    ].includes(caught.code)
  ) {
    clearAssetPreviews();
    sessionId.value = null;
    attempt.value = null;
    answers.value = {};
    confidences.value = {};
    evaluation.value = null;
    remediation.value = null;
    assembly.value = null;
    clearRecovery();
    emit("overviewChanged");
  }
  error.value = errorText(caught);
}

async function moveToRenderedPanel(
  isCurrent: () => boolean
): Promise<void> {
  await nextTick();
  if (!isCurrent()) return;
  panelRoot.value?.scrollIntoView?.({ block: "start" });
  panelRoot.value?.focus({ preventScroll: true });
}

async function realignRenderedAttempt(isCurrent: () => boolean): Promise<void> {
  await nextTick();
  if (!isCurrent()) return;
  panelRoot.value?.scrollIntoView?.({ block: "start" });
}

function optionEntries(options: unknown, questionType = ""): Array<[string, string]> {
  if (["判断题", "判断", "true_false", "boolean"].includes(questionType.trim().toLowerCase())) {
    return [["T", "正确"], ["F", "错误"]];
  }
  if (typeof options === "string") {
    // 生产题库 options 为 "A. xx B. yy C. zz" 文本形态; 解析失败时整串兜底展示。
    const trimmed = options.trim();
    if (!trimmed) return [];
    const matches = [
      ...trimmed.matchAll(/([A-Ha-h])\s*[.、．]\s*([\s\S]*?)(?=\s+[A-Ha-h]\s*[.、．]|$)/g)
    ];
    if (matches.length >= 2) {
      return matches.map((m) => [m[1].toUpperCase(), m[2].trim()]);
    }
    return [["", trimmed]];
  }
  if (Array.isArray(options)) {
    return options.map((value, index) => [
      String(index + 1),
      typeof value === "string" ? value : JSON.stringify(value)
    ]);
  }
  if (typeof options === "object" && options !== null) {
    return Object.entries(options).map(([key, value]) => [
      key,
      typeof value === "string" ? value : JSON.stringify(value)
    ]);
  }
  return [];
}

function responseText(value: unknown): string {
  if (value === null || value === undefined) return "";
  return typeof value === "string" ? value : JSON.stringify(value);
}

function assetKey(
  questionSourceId: string,
  assetSourceId: string,
  variant: "primary" | "supplemental"
): string {
  return `${questionSourceId}:${assetSourceId}:${variant}`;
}

function visibleAssetVariants(
  question: StageQuestion,
  asset: StageQuestion["assets"][number]
): Array<"primary" | "supplemental"> {
  if (
    question.response === null &&
    /(?:答案|解析)/.test(asset.asset_type)
  ) {
    return [];
  }
  return question.response === null
    ? asset.variants.filter((variant) => variant === "primary")
    : asset.variants;
}

function clearAssetPreviews(): void {
  for (const preview of Object.values(assetPreviews.value)) {
    URL.revokeObjectURL(preview.url);
  }
  assetPreviews.value = {};
}

function closeStageResult(): void {
  startGeneration += 1;
  actionGeneration += 1;
  clearAssetPreviews();
  currentCourse.value = null;
  currentStage.value = null;
  currentMode.value = "stage";
  currentPathType.value = "beginner";
  sessionId.value = null;
  attempt.value = null;
  answers.value = {};
  confidences.value = {};
  evaluation.value = null;
  remediation.value = null;
  assembly.value = null;
  error.value = null;
  bindingGenerationChanged.value = false;
  message.value = null;
  clearRecovery();
  emit("closed");
}

async function hydrateAssets(
  detail: StageAttemptDetail,
  targetSessionId: string | null = sessionId.value,
  expectedStartGeneration?: number,
  isExpectedCurrent?: () => boolean
): Promise<boolean> {
  if (!targetSessionId) return false;
  if (
    expectedStartGeneration !== undefined &&
    expectedStartGeneration !== startGeneration
  ) {
    return false;
  }
  if (isExpectedCurrent && !isExpectedCurrent()) return false;
  if (expectedStartGeneration === undefined) clearAssetPreviews();
  const previews: Record<string, { url: string; contentType: string }> = {};
  try {
    await Promise.all(
      detail.questions.flatMap((question) =>
        question.assets.flatMap((asset) =>
          visibleAssetVariants(question, asset).map(async (variant) => {
            const loaded = await loadQuestionAsset(
              props.accessToken,
              targetSessionId,
              detail.stage_attempt_id,
              question.source_id,
              asset.source_id,
              variant
            );
            previews[assetKey(question.source_id, asset.source_id, variant)] = {
              url: URL.createObjectURL(loaded.blob),
              contentType: loaded.contentType
            };
          })
        )
      )
    );
  } catch (caught) {
    for (const preview of Object.values(previews)) {
      URL.revokeObjectURL(preview.url);
    }
    throw caught;
  }
  if (
    expectedStartGeneration !== undefined &&
    expectedStartGeneration !== startGeneration
  ) {
    for (const preview of Object.values(previews)) {
      URL.revokeObjectURL(preview.url);
    }
    return false;
  }
  if (isExpectedCurrent && !isExpectedCurrent()) {
    for (const preview of Object.values(previews)) {
      URL.revokeObjectURL(preview.url);
    }
    return false;
  }
  clearAssetPreviews();
  assetPreviews.value = previews;
  return true;
}

async function reloadAttempt(
  stageAttemptId: string,
  targetSessionId: string,
  expectedStartGeneration: number,
  isExpectedCurrent: () => boolean
): Promise<StageAttemptDetail | null> {
  const detail = await loadStageAttempt(
    props.accessToken,
    targetSessionId,
    stageAttemptId
  );
  if (!isExpectedCurrent()) return null;
  if (
    !(await hydrateAssets(
      detail,
      targetSessionId,
      expectedStartGeneration,
      isExpectedCurrent
    ))
  ) {
    return null;
  }
  if (!isExpectedCurrent()) return null;
  attempt.value = detail;
  return detail;
}

function setAnswersFromAttempt(detail: StageAttemptDetail): void {
  answers.value = Object.fromEntries(
    detail.questions.map((question) => [
      question.source_id,
      responseText(question.response)
    ])
  );
  try {
    const raw = sessionStorage.getItem(`os-agent:practice-draft:${sessionId.value}:${detail.stage_attempt_id}`);
    if (!raw) return;
    const draft = JSON.parse(raw) as { answers?: Record<string, string>; confidences?: Record<string, number> };
    for (const question of detail.questions) {
      if (question.response !== null) continue;
      const answer = draft.answers?.[question.source_id];
      if (typeof answer === "string") answers.value[question.source_id] = answer;
      const confidence = draft.confidences?.[question.source_id];
      if (typeof confidence === "number" && confidence >= 0 && confidence <= 1) {
        confidences.value[question.source_id] = confidence;
      }
    }
  } catch {
    // Server-submitted answers remain authoritative when storage is unavailable.
  }
}

watch([answers, confidences, attempt], () => {
  if (!sessionId.value || !attempt.value) return;
  const draftAnswers: Record<string, string> = {};
  const draftConfidences: Record<string, number> = {};
  for (const question of attempt.value.questions) {
    if (question.response !== null) continue;
    const answer = answers.value[question.source_id];
    if (answer) draftAnswers[question.source_id] = answer;
    const confidence = confidences.value[question.source_id];
    if (confidence !== undefined) draftConfidences[question.source_id] = confidence;
  }
  try {
    const key = `os-agent:practice-draft:${sessionId.value}:${attempt.value.stage_attempt_id}`;
    if (Object.keys(draftAnswers).length || Object.keys(draftConfidences).length) {
      sessionStorage.setItem(key, JSON.stringify({ answers: draftAnswers, confidences: draftConfidences }));
    } else {
      sessionStorage.removeItem(key);
    }
  } catch {
    // Draft caching is optional; server-submitted work is durable.
  }
}, { deep: true });

function currentRecoveryHint(
  stageAttemptId: string
): RemediationRecoveryHint | null {
  if (!currentCourse.value || !currentStage.value || !sessionId.value) {
    return null;
  }
  return {
    version: 1,
    ...(currentPathType.value !== "beginner"
      ? { pathType: currentPathType.value }
      : {}),
    course: {
      courseId: currentCourse.value.course_id,
      courseTitle: currentCourse.value.course_title,
      contentVersionId: currentCourse.value.content_version_id
    },
    stage: {
      sourceId: currentStage.value.source_id,
      stageOrder: currentStage.value.stage_order,
      chapter: currentStage.value.chapter,
      objective: currentStage.value.objective
    },
    sessionId: sessionId.value,
    stageAttemptId
  };
}

function rememberRecovery(hint: RemediationRecoveryHint): void {
  pendingRecovery.value = hint;
  saveRemediationRecoveryHint(hint);
}

function clearRecovery(): void {
  pendingRecovery.value = null;
  clearRemediationRecoveryHint();
}

function remediationPointUrl(pointSourceId: string): string {
  const courseId =
    currentCourse.value?.course_id ?? pendingRecovery.value?.course.courseId ?? "";
  const stageSourceId =
    currentStage.value?.source_id ?? pendingRecovery.value?.stage.sourceId ?? "";
  const version = currentCourse.value?.content_version_id ?? pendingRecovery.value?.course.contentVersionId ?? "";
  const returnTo = `/learn/practice/${encodeURIComponent(stageSourceId)}?${new URLSearchParams({
    courseId,
    version,
    mode: "stage",
    pathType: currentPathType.value
  }).toString()}`;
  const base =
    `/learn/points/${encodeURIComponent(pointSourceId)}` +
    `?courseId=${encodeURIComponent(courseId)}` +
    `&stageId=${encodeURIComponent(stageSourceId)}` +
    `&from=remediation&returnTo=${encodeURIComponent(returnTo)}`;
  return currentPathType.value === "exam_408"
    ? `${base}&pathType=exam_408`
    : base;
}

function studentFacingRemediationText(value: string): string {
  let result = value;
  for (const route of remediation.value?.routes ?? []) {
    result = result
      .split(route.knowledge_point_source_id)
      .join(`“${route.knowledge_point_name}”`)
      .split(route.source_id)
      .join("这条补弱路线");
  }
  if (remediation.value) {
    result = result
      .split(remediation.value.stage_source_id)
      .join("当前阶段");
  }
  return result.replace(/\s+“/g, "“").replace(/\s+的/g, "的");
}

async function restoreFailedAttempt(
  hint: RemediationRecoveryHint,
  expectedStartGeneration?: number,
  expectedActionGeneration?: number
): Promise<void> {
  const isCurrent = () =>
    (expectedStartGeneration === undefined ||
      expectedStartGeneration === startGeneration) &&
    (expectedActionGeneration === undefined ||
      expectedActionGeneration === actionGeneration);
  if (!isCurrent()) return;
  currentPathType.value = hint.pathType ?? "beginner";
  sessionId.value = hint.sessionId;
  const detail = await loadStageAttempt(
    props.accessToken,
    hint.sessionId,
    hint.stageAttemptId
  );
  if (!isCurrent()) return;
  if (detail.stage_source_id !== hint.stage.sourceId) {
    throw new Error("recovery_context_mismatch");
  }
  if (
    !(await hydrateAssets(
      detail,
      hint.sessionId,
      expectedStartGeneration,
      isCurrent
    ))
  ) {
    return;
  }
  const replayedEvaluation = await evaluateStage(
    props.accessToken,
    hint.sessionId,
    hint.stageAttemptId
  );
  if (!isCurrent()) return;

  if (replayedEvaluation.passed) {
    attempt.value = detail;
    setAnswersFromAttempt(detail);
    evaluation.value = replayedEvaluation;
    remediation.value = null;
    clearRecovery();
    message.value = "阶段已通过，掌握度证据已经更新。";
    emit("overviewChanged");
    return;
  }

  const plan = await loadRemediationPlan(
    props.accessToken,
    hint.sessionId,
    hint.stageAttemptId
  );
  if (!isCurrent()) return;
  attempt.value = detail;
  setAnswersFromAttempt(detail);
  evaluation.value = replayedEvaluation;
  remediation.value = plan;
  if (stageEvaluationState(replayedEvaluation) === "retryable") {
    rememberRecovery(hint);
    message.value = "已恢复上次补弱，请继续完成下方学习步骤。";
  } else {
    clearRecovery();
    message.value = "本阶段重测机会已用完，你仍可复习下方薄弱知识点。";
  }
  emit("overviewChanged");
}

async function continuePreviousRemediation(): Promise<void> {
  if (!pendingRecovery.value) return;
  const generation = startGeneration;
  const action = ++actionGeneration;
  const hint = pendingRecovery.value;
  const isCurrent = () =>
    generation === startGeneration && action === actionGeneration;
  loading.value = true;
  error.value = null;
  message.value = null;
  try {
    await restoreFailedAttempt(hint, generation, action);
  } catch (caught) {
    if (isCurrent()) setActionError(caught);
  } finally {
    if (isCurrent()) loading.value = false;
  }
}

function questionAssetsReady(question: StageQuestion): boolean {
  return question.assets.every((asset) =>
    visibleAssetVariants(question, asset).every(
      (variant) =>
        assetPreviews.value[
          assetKey(question.source_id, asset.source_id, variant)
        ] !== undefined
    )
  );
}

async function startStage(
  course: LearningOverview,
  stage: LearningStageOverview,
  mode: "stage" | "final_review" | "chapter_practice" = "stage",
  chapterOrder?: number,
  questionCount?: number,
  pathType: "beginner" | "final_review" | "exam_408" = "beginner",
  firstPointSourceId?: string,
  coursePathBindingId?: string | null,
  resume?: { requestId: string; retryCancelled: boolean }
): Promise<void> {
  const generation = ++startGeneration;
  actionGeneration += 1;
  pendingQuestionSubmissions.clear();
  const isCurrent = () => generation === startGeneration;
  loading.value = true;
  error.value = null;
  bindingGenerationChanged.value = false;
  message.value = null;
  evaluation.value = null;
  remediation.value = null;
  assembly.value = null;
  attempt.value = null;
  sessionId.value = null;
  clearAssetPreviews();
  currentCourse.value = course;
  currentStage.value = stage;
  currentMode.value = mode;
  currentPathType.value = pathType;
  currentIntent.value = null;
  retryAssembly.value = null;
  recoveryHref.value = null;
  void moveToRenderedPanel(isCurrent);
  let launchScope: AssessmentScope | null = null;
  try {
    if (finalScopeReviewPending(course.course_id, course.content_version_id) &&
        (pathType === "final_review" || mode === "final_review" || mode === "chapter_practice" || stage.source_id.startsWith("FINAL-REVIEW"))) {
      error.value = "旧期末题库正在按本校范围核对，请返回期末复习，使用已核实的本校讲解与习题。";
      return;
    }
    const token = props.accessToken;
    const owner = captureSessionRequest(token);
    if (!owner || owner.expired) throw new ApiError(401, "invalid_access_token", {});
    const scope: AssessmentScope = {
      userId: owner.userId, courseId: course.course_id, versionId: course.content_version_id,
      stageId: stage.source_id, pathType, mode, chapterOrder, questionCount,
      bindingId: coursePathBindingId
    };
    launchScope = scope;
    // Capture before any await, including session creation or waiting for another tab.
    const explicitNewRound = !resume && props.target?.explicitNewRound === true;
    const snapshot = resume ? assessmentSnapshot(scope)
      : explicitNewRound ? (props.target?.startSnapshot ?? null) : assessmentSnapshot(scope);
    let intent = await reserveAssessment(scope, snapshot, null, explicitNewRound, resume);
    const isOwner = () => captureSessionRequest(token) === owner && !owner.expired;
    if (!isCurrent() || !isOwner()) return;
    currentIntent.value = intent;
    intent = await assessmentSession(intent, async () => {
      if (!isCurrent() || !isOwner()) throw new AssessmentIntentError("changed");
      let learningPathId: string | undefined;
      if (pathType === "exam_408") {
        if (!firstPointSourceId) throw new Error("exam_408_stage_point_unavailable");
        const position = await saveLearningPosition(token, {
          course_id: course.course_id, content_version_id: course.content_version_id,
          path_type: "exam_408", course_path_binding_id: coursePathBindingId,
          stage_source_id: stage.source_id, knowledge_point_source_id: firstPointSourceId,
          client_event_id: `web:exam-408-test:${crypto.randomUUID()}`
        });
        if (!isCurrent() || !isOwner()) throw new AssessmentIntentError("changed");
        learningPathId = position.path_id;
      }
      const created = await createLearningSession(token, course, stage, learningPathId);
      if (!isCurrent() || !isOwner()) throw new AssessmentIntentError("changed");
      return created.id;
    });
    if (!isCurrent() || !isOwner() || !intent.sessionId) return;
    currentIntent.value = intent;
    const activeSessionId = intent.sessionId;
    sessionId.value = activeSessionId;
    if (intent.state === "cancelled") {
      if (intent.parentAttemptId) {
        const hint = currentRecoveryHint(intent.parentAttemptId);
        if (hint) await restoreFailedAttempt(hint, generation);
      }
      if (!isCurrent()) return;
      error.value = errorText(new ApiError(409, intent.terminalCode ?? "", {}));
      retryAssembly.value = canRetryAssembly(intent.terminalCode ?? "")
        ? intent.parentAttemptId ? "retest" : "start" : null;
      return;
    }
    let stageAttemptId: string;
    if (intent.state !== "pending" && intent.attemptId) {
      stageAttemptId = intent.attemptId;
    } else {
      try {
        const assembled = await assembleStage(
          token, activeSessionId, stage.source_id,
          mode === "chapter_practice" && chapterOrder && questionCount
            ? { chapterOrder, questionCount } : undefined,
          intent.requestId
        );
        stageAttemptId = assembled.stage_attempt_id;
        intent = await resolveAssessment(intent, stageAttemptId);
        if (!isCurrent() || !isOwner()) return;
        assembly.value = assembled;
      } catch (caught) {
        if (
          caught instanceof ApiError &&
          ["stage_attempt_in_progress", "stage_request_already_assembled", "remediation_completion_required"].includes(caught.code) &&
          typeof caught.detail.stage_attempt_id === "string"
        ) {
          stageAttemptId = caught.detail.stage_attempt_id;
          intent = await resolveAssessment(intent, stageAttemptId);
        } else if (caught instanceof ApiError && caught.status >= 400 && caught.status < 500 &&
                   caught.status !== 401 && caught.status !== 403) {
          const fenced = await reconcileRejection(caught, token, activeSessionId, stage.source_id,
            mode === "chapter_practice" && chapterOrder && questionCount
              ? { chapterOrder, questionCount } : undefined, intent.requestId);
          if (fenced.status === "assembled" && typeof fenced.stage_attempt_id === "string") {
            stageAttemptId = fenced.stage_attempt_id;
            intent = await resolveAssessment(intent, stageAttemptId);
          } else if (fenced.status === "cancelled") {
            intent = await cancelAssessment(intent, caught.code);
            if (!isCurrent() || !isOwner()) return;
            currentIntent.value = intent;
            setActionError(caught);
            retryAssembly.value = canRetryAssembly(caught.code) ? "start" : null;
            return;
          } else throw new Error("invalid_assembly_fence_response");
        } else throw caught;
      }
    }
    if (!isCurrent() || !isOwner()) return;
    currentIntent.value = intent;
    const detail = await loadStageAttempt(
      token,
      activeSessionId,
      stageAttemptId
    );
    if (!isCurrent()) return;
    if (detail.completed_at && mode === "stage") {
      const hint = currentRecoveryHint(stageAttemptId);
      if (!hint) throw new Error("recovery_context_unavailable");
      await restoreFailedAttempt(hint, generation);
      return;
    }
    if (!(await hydrateAssets(detail, activeSessionId, generation))) return;
    if (!isCurrent()) return;
    attempt.value = detail;
    setAnswersFromAttempt(detail);
    clearRecovery();
    if (detail.completed_at && mode !== "stage") {
      evaluation.value = await evaluateStage(token, activeSessionId, stageAttemptId);
      if (!isCurrent()) return;
      void finishAssessment(intent, stageAttemptId).catch(() => {});
    }
    await realignRenderedAttempt(isCurrent);
  } catch (caught) {
    if (!isCurrent()) return;
    attempt.value = null;
    if (caught instanceof AssessmentIntentError && caught.reason === "mismatch" && launchScope) {
      try {
        const existing = existingAssessment(launchScope);
        if (existing) recoveryHref.value = assessmentRoute(existing);
      } catch { /* Keep the original error and all existing data. */ }
      error.value = "操作暂未完成，请检查当前状态后重试。";
    } else if (caught instanceof ApiError) {
      setActionError(caught);
      if (currentIntent.value?.state === "pending") retryAssembly.value = "start";
    } else if (caught instanceof AssessmentIntentError || currentIntent.value?.state === "pending") {
      retryAssembly.value = "start";
      error.value = caught instanceof AssessmentIntentError && caught.reason === "unavailable"
        ? storageUnavailableMessage : recoveryCopy.recovery_error;
    } else setActionError(caught);
  } finally {
    if (isCurrent()) loading.value = false;
  }
}

async function submitQuestion(question: StageQuestion): Promise<void> {
  const response = (answers.value[question.source_id] ?? "").trim();
  if (
    !sessionId.value ||
    !attempt.value ||
    !response
  ) {
    return;
  }
  const generation = startGeneration;
  const action = ++actionGeneration;
  const activeSessionId = sessionId.value;
  const activeAttemptId = attempt.value.stage_attempt_id;
  const submissionKey = `${activeSessionId}:${activeAttemptId}:${question.source_id}`;
  const pending = pendingQuestionSubmissions.get(submissionKey) ?? {
    response,
    confidence: confidences.value[question.source_id],
    clientEventId: `web:answer:${crypto.randomUUID()}`
  };
  pendingQuestionSubmissions.set(submissionKey, pending);
  const isCurrent = () =>
    generation === startGeneration &&
    action === actionGeneration &&
    sessionId.value === activeSessionId;
  loading.value = true;
  error.value = null;
  try {
    const result = await submitQuestionAttempt(
      props.accessToken,
      activeSessionId,
      activeAttemptId,
      question.source_id,
      pending.response,
      pending.clientEventId,
      pending.confidence
    );
    if (!isCurrent()) return;
    if (
      !(await reloadAttempt(
        activeAttemptId,
        activeSessionId,
        generation,
        isCurrent
      ))
    ) {
      return;
    }
    if (!isCurrent()) return;
    pendingQuestionSubmissions.delete(submissionKey);
    message.value =
      result.review_status === "pending_teacher"
        ? "答案已提交，需教师复核后才能形成最终成绩。"
        : "答案已记录。";
  } catch (caught) {
    if (isCurrent() && !(caught instanceof ApiError && caught.code === "question_already_attempted")) {
      message.value = "提交状态未确认；当前答案已锁定，重试将提交原答案。";
    }
    if (
      isCurrent() &&
      caught instanceof ApiError &&
      caught.code === "question_already_attempted"
    ) {
      try {
        const reloaded = await reloadAttempt(
          activeAttemptId,
          activeSessionId,
          generation,
          isCurrent
        );
        if (
          isCurrent() &&
          reloaded?.questions.some(
            (item) => item.source_id === question.source_id && item.response !== null
          )
        ) {
          pendingQuestionSubmissions.delete(submissionKey);
          error.value = null;
          message.value = "已恢复先前提交的答案。";
          return;
        }
      } catch (reloadError) {
        if (isCurrent()) setActionError(reloadError);
        return;
      }
    }
    if (isCurrent()) setActionError(caught);
  } finally {
    if (isCurrent()) loading.value = false;
  }
}

async function evaluateCurrent(): Promise<void> {
  if (!sessionId.value || !attempt.value) return;
  const generation = startGeneration;
  const action = ++actionGeneration;
  const activeSessionId = sessionId.value;
  const activeAttemptId = attempt.value.stage_attempt_id;
  const isCurrent = () =>
    generation === startGeneration &&
    action === actionGeneration &&
    sessionId.value === activeSessionId;
  loading.value = true;
  error.value = null;
  try {
    const evaluated = await evaluateStage(
      props.accessToken,
      activeSessionId,
      activeAttemptId
    );
    if (!isCurrent()) return;
    evaluation.value = evaluated;
    if (currentIntent.value) void finishAssessment(currentIntent.value, activeAttemptId).catch(() => {});
    if (
      !(await reloadAttempt(
        activeAttemptId,
        activeSessionId,
        generation,
        isCurrent
      ))
    ) {
      return;
    }
    if (!isCurrent()) return;
    if (finalReviewMode.value || chapterPracticeMode.value) {
      remediation.value = null;
      clearRecovery();
      message.value = chapterPracticeMode.value
        ? "本章刷题已完成，错题和薄弱点已经更新。"
        : "全课程综合诊断已完成，期末复习计划已经更新。";
      emit("overviewChanged");
      return;
    }
    const resultState = stageEvaluationState(evaluation.value);
    if (resultState === "passed") {
      clearRecovery();
      message.value = "阶段已通过，掌握度证据已经更新。";
    } else {
      const plan = await loadRemediationPlan(
        props.accessToken,
        activeSessionId,
        activeAttemptId
      );
      if (!isCurrent()) return;
      remediation.value = plan;
      if (resultState === "retryable") {
        const hint = currentRecoveryHint(activeAttemptId);
        if (hint) rememberRecovery(hint);
        message.value = "阶段暂未通过，请先完成下方补弱步骤。";
      } else {
        clearRecovery();
        message.value = "本阶段重测机会已用完，你仍可复习下方薄弱知识点。";
      }
    }
    emit("overviewChanged");
  } catch (caught) {
    if (isCurrent()) setActionError(caught);
  } finally {
    if (isCurrent()) loading.value = false;
  }
}

async function acknowledgeRemediation(): Promise<void> {
  if (!sessionId.value || !attempt.value || !remediation.value) return;
  const generation = startGeneration;
  const action = ++actionGeneration;
  const activeSessionId = sessionId.value;
  const activeAttemptId = attempt.value.stage_attempt_id;
  const isCurrent = () =>
    generation === startGeneration &&
    action === actionGeneration &&
    sessionId.value === activeSessionId;
  loading.value = true;
  error.value = null;
  try {
    await completeRemediation(
      props.accessToken,
      activeSessionId,
      activeAttemptId,
      `web:remediation:${crypto.randomUUID()}`
    );
    if (!isCurrent()) return;
    const confirmed = await loadRemediationPlan(
      props.accessToken,
      activeSessionId,
      activeAttemptId
    );
    if (!isCurrent()) return;
    remediation.value = confirmed;
    if (confirmed.acknowledged) {
      message.value = "已记录你的补学确认。是否掌握要看重测结果。";
    } else {
      error.value = "补学确认尚未生效，请重试。";
    }
  } catch (caught) {
    if (isCurrent()) setActionError(caught);
  } finally {
    if (isCurrent()) loading.value = false;
  }
}

async function startRetest(resume?: { requestId: string; retryCancelled: boolean }): Promise<void> {
  if (!sessionId.value || !pendingRecovery.value) return;
  const generation = startGeneration;
  const action = ++actionGeneration;
  const activeSessionId = sessionId.value;
  const recovery = pendingRecovery.value;
  const isCurrent = () =>
    generation === startGeneration &&
    action === actionGeneration &&
    sessionId.value === activeSessionId;
  loading.value = true;
  error.value = null;
  retryAssembly.value = null;
  try {
    const token = props.accessToken;
    const owner = captureSessionRequest(token);
    if (!owner || owner.expired) throw new ApiError(401, "invalid_access_token", {});
    const scope: AssessmentScope = currentIntent.value?.scope ?? {
      userId: owner.userId, courseId: recovery.course.courseId,
      versionId: recovery.course.contentVersionId, stageId: recovery.stage.sourceId,
      pathType: recovery.pathType ?? "beginner", mode: "stage",
      bindingId: props.target?.coursePathBindingId
    };
    if (scope.userId !== owner.userId) throw new AssessmentIntentError("mismatch");
    const snapshot = assessmentSnapshot(scope);
    let intent = await reserveAssessment(scope, snapshot, recovery.stageAttemptId, false, resume);
    const isOwner = () => captureSessionRequest(token) === owner && !owner.expired;
    if (!isCurrent() || !isOwner()) return;
    currentIntent.value = intent;
    intent = await assessmentSession(intent, async () => activeSessionId);
    if (!isCurrent() || !isOwner() || intent.sessionId !== activeSessionId)
      throw new AssessmentIntentError("mismatch");
    currentIntent.value = intent;
    if (intent.state === "cancelled") {
      error.value = errorText(new ApiError(409, intent.terminalCode ?? "", {}));
      retryAssembly.value = canRetryAssembly(intent.terminalCode ?? "") ? "retest" : null;
      return;
    }
    let stageAttemptId: string;
    if (intent.state !== "pending" && intent.attemptId) {
      stageAttemptId = intent.attemptId;
    } else {
      try {
        const assembled = await assembleStage(
          token, activeSessionId, recovery.stage.sourceId, undefined, intent.requestId
        );
        stageAttemptId = assembled.stage_attempt_id;
        intent = await resolveAssessment(intent, stageAttemptId);
      } catch (caught) {
        if (
          caught instanceof ApiError &&
          ["stage_attempt_in_progress", "stage_request_already_assembled", "remediation_completion_required"].includes(caught.code) &&
          typeof caught.detail.stage_attempt_id === "string"
        ) {
          stageAttemptId = caught.detail.stage_attempt_id;
          intent = await resolveAssessment(intent, stageAttemptId);
        } else if (caught instanceof ApiError && caught.status >= 400 && caught.status < 500 &&
                   caught.status !== 401 && caught.status !== 403) {
          const fenced = await reconcileRejection(caught, token, activeSessionId, recovery.stage.sourceId,
            undefined, intent.requestId);
          if (fenced.status === "assembled" && typeof fenced.stage_attempt_id === "string") {
            stageAttemptId = fenced.stage_attempt_id;
            intent = await resolveAssessment(intent, stageAttemptId);
          } else if (fenced.status === "cancelled") {
            intent = await cancelAssessment(intent, caught.code);
            if (!isCurrent() || !isOwner()) return;
            currentIntent.value = intent;
            if (caught.code === "stage_retest_opportunities_exhausted" && evaluation.value?.passed === false) {
              evaluation.value = { ...evaluation.value, retests_remaining: 0 };
              clearRecovery(); emit("overviewChanged");
            }
            setActionError(caught);
            retryAssembly.value = caught.code === "stage_retest_opportunities_exhausted" ? null : "retest";
            return;
          } else throw new Error("invalid_assembly_fence_response");
        } else throw caught;
      }
    }
    if (!isCurrent() || !isOwner()) return;
    currentIntent.value = intent;
    const detail = await loadStageAttempt(
      token,
      activeSessionId,
      stageAttemptId
    );
    if (!isCurrent()) return;
    if (detail.completed_at) {
      const hint = currentRecoveryHint(stageAttemptId);
      if (!hint) throw new Error("recovery_context_unavailable");
      await restoreFailedAttempt(hint, generation, action);
      return;
    }
    if (!(await hydrateAssets(detail, activeSessionId, generation, isCurrent))) {
      return;
    }
    if (!isCurrent()) return;
    attempt.value = detail;
    confidences.value = {};
    setAnswersFromAttempt(detail);
    evaluation.value = null;
    remediation.value = null;
    clearRecovery();
    message.value = "薄弱点重测已开始。";
  } catch (caught) {
    if (!isCurrent()) return;
    if (
      caught instanceof ApiError &&
      caught.code === "stage_retest_opportunities_exhausted" &&
      evaluation.value !== null &&
      evaluation.value.passed === false
    ) {
      evaluation.value = { ...evaluation.value, retests_remaining: 0 };
      clearRecovery();
      emit("overviewChanged");
    }
    if (caught instanceof ApiError) {
      setActionError(caught);
      if (currentIntent.value?.state === "pending") retryAssembly.value = "retest";
    } else if (caught instanceof AssessmentIntentError || currentIntent.value?.state === "pending") {
      retryAssembly.value = "retest";
      error.value = caught instanceof AssessmentIntentError && caught.reason === "unavailable"
        ? storageUnavailableMessage : recoveryCopy.recovery_error;
    } else setActionError(caught);
  } finally {
    if (isCurrent()) loading.value = false;
  }
}

function resumeAssembly(): void {
  const intent = currentIntent.value;
  const resume = intent ? { requestId: intent.requestId, retryCancelled: intent.state === "cancelled" } : undefined;
  if (retryAssembly.value === "retest") { void startRetest(resume); return; }
  const target = props.target;
  if (retryAssembly.value === "start" && target) {
    void startStage(target.course, target.stage, target.mode ?? "stage", target.chapterOrder,
      target.questionCount, target.pathType ?? "beginner", target.firstPointSourceId,
      target.coursePathBindingId, resume);
  }
}

watch(
  () => props.target?.requestId,
  async (requestId) => {
    if (requestId === undefined || props.target === null) {
      startGeneration += 1;
      actionGeneration += 1;
      loading.value = false;
      return;
    }
    await startStage(
      props.target.course,
      props.target.stage,
      props.target.mode ?? "stage",
      props.target.chapterOrder,
      props.target.questionCount,
      props.target.pathType ?? "beginner",
      props.target.firstPointSourceId,
      props.target.coursePathBindingId
    );
  },
  { immediate: true }
);

watch(() => props.accessToken, async (current, previous) => {
  if (!isSameUserTokenRotation(previous, current)) return;
  const recheck = loading.value || pendingQuestionSubmissions.size > 0;
  const generation = ++startGeneration;
  const action = ++actionGeneration;
  loading.value = false;
  error.value = null;
  if (!attempt.value || !sessionId.value) {
    error.value = "登录已恢复，请从课程路线重新进入练习。";
    return;
  }
  if (!recheck) return;
  const isCurrent = () => generation === startGeneration && action === actionGeneration;
  loading.value = true;
  try {
    const detail = await reloadAttempt(attempt.value.stage_attempt_id, sessionId.value, generation, isCurrent);
    if (!detail || !isCurrent()) return;
    const liveAnswers = { ...answers.value };
    const liveConfidences = { ...confidences.value };
    setAnswersFromAttempt(detail);
    for (const question of detail.questions) {
      if (question.response !== null) {
        pendingQuestionSubmissions.delete(`${sessionId.value}:${detail.stage_attempt_id}:${question.source_id}`);
      } else {
        // Storage is optional. Keep the current owner's live work, including
        // intentional empty answers, ahead of any older cached draft.
        if (question.source_id in liveAnswers) answers.value[question.source_id] = liveAnswers[question.source_id]!;
        if (question.source_id in liveConfidences) confidences.value[question.source_id] = liveConfidences[question.source_id]!;
      }
    }
    message.value = pendingQuestionSubmissions.size
      ? "登录已恢复，提交状态仍待确认；可重试原答案。"
      : "登录已恢复，已核对保存的作答。";
  } catch (caught) {
    if (isCurrent()) setActionError(caught);
  } finally {
    if (isCurrent()) loading.value = false;
  }
});

onBeforeUnmount(() => {
  startGeneration += 1;
  actionGeneration += 1;
  pendingQuestionSubmissions.clear();
  clearAssetPreviews();
});
</script>

<template>
  <section ref="panelRoot" class="stage-test-panel" data-stage-test-panel tabindex="-1">
    <p v-if="error" class="inline-error" role="alert">{{ error }}</p>
    <RouterLink v-if="recoveryHref" :to="recoveryHref">{{ recoveryCopy.resume_label }}</RouterLink>
    <button v-if="retryAssembly && !loading" type="button" @click="resumeAssembly">
      {{ recoveryCopy.resume_label }}
    </button>
    <RouterLink
      v-if="bindingGenerationChanged && currentCourse"
      class="secondary-link"
      :to="`/learn/408?courseId=${encodeURIComponent(currentCourse.course_id)}`"
    >
      回到当前 408 路径
    </RouterLink>
    <p v-if="message" class="inline-success" role="status">{{ message }}</p>
    <p v-if="loading && !attempt" data-stage-loading class="learning-state" aria-live="polite">
      {{
        finalReviewMode
          ? "正在生成全课程综合诊断…"
          : chapterPracticeMode
            ? "正在生成章节刷题…"
            : "正在生成阶段测试…"
      }}
    </p>

    <article
      v-if="pendingRecovery && !remediation && !finalReviewMode && !chapterPracticeMode"
      class="remediation-recovery-card"
    >
      <div>
        <p class="eyebrow">补弱恢复</p>
        <h3>上次补弱尚未结束</h3>
        <p>
          {{ pendingRecovery.course.courseTitle }} · 第
          {{ pendingRecovery.stage.stageOrder }} 阶段
        </p>
      </div>
      <button
        type="button"
        :disabled="loading"
        @click="continuePreviousRemediation"
      >
        继续上次补弱
      </button>
    </article>

    <article v-if="attempt" class="attempt-panel">
      <div class="attempt-heading">
        <div>
          <p class="eyebrow">
            {{
              finalReviewMode
                ? "全课程综合诊断"
                : chapterPracticeMode
                  ? "章节刷题"
                  : `第 ${attempt.attempt_number} 次阶段作答`
            }}
          </p>
          <h3 v-if="finalReviewMode || chapterPracticeMode">{{ displayedStageChapter }}</h3>
          <h3 v-else>
            第 {{ displayedStageOrder }} 阶段 · {{ displayedStageChapter }}
          </h3>
          <p
            class="attempt-version"
            :data-current-content-version="attempt.content_version_is_current"
          >
            {{
              attempt.content_version_is_current
                ? `本次作答使用 ${attempt.content_version_label}`
                : `课程已更新；本次作答仍使用 ${attempt.content_version_label}`
            }}
          </p>
        </div>
        <span>{{ attempt.question_count }} 题</span>
      </div>
      <p
        v-if="
          finalReviewMode &&
          assembly?.estimated_minutes !== undefined &&
          assembly.type_group_counts
        "
        class="final-review-assembly-facts"
        data-final-review-assembly
        :data-composition-digest="assembly.composition_digest"
      >
        本卷 {{ assembly.question_count }} 题 · 约 {{ assembly.estimated_minutes }} 分钟 ·
        客观题 {{ assembly.type_group_counts.objective ?? 0 }} · 表达题
        {{ assembly.type_group_counts.expression ?? 0 }} · 综合题
        {{ assembly.type_group_counts.integrated ?? 0 }}
      </p>

      <QuestionNavigator v-if="studioEnabled && attempt.questions.length>1"
        :key="attempt.stage_attempt_id" :submitted="attempt.questions.map(q=>q.response!=null)" @jump="jumpToQuestion" />
      <div
        v-for="(question, index) in attempt.questions"
        :key="question.source_id"
        class="question-card"
      >
        <div class="question-meta">
          <span :id="`${questionIdPrefix}-question-${index}-number`" tabindex="-1">第 {{ index + 1 }} 题 · {{ question.question_type }}</span>
          <small v-if="!v3Attempt">{{ question.difficulty ?? "未标难度" }}</small>
        </div>
        <p :id="`${questionIdPrefix}-question-${index}-prompt`" class="question-prompt">{{ question.prompt }}</p>
        <div v-if="question.assets.length" class="question-assets">
          <template v-for="asset in question.assets" :key="asset.source_id">
            <figure
              v-for="variant in visibleAssetVariants(question, asset)"
              :key="assetKey(question.source_id, asset.source_id, variant)"
            >
              <a
                v-if="
                  assetPreviews[
                    assetKey(question.source_id, asset.source_id, variant)
                  ]?.contentType.startsWith('image/')
                "
                :href="
                  assetPreviews[
                    assetKey(question.source_id, asset.source_id, variant)
                  ]?.url
                "
                target="_blank"
                rel="noopener noreferrer"
                :aria-label="`查看原图：第 ${index + 1} 题的${asset.asset_type}`"
                data-question-asset-link
              >
                <img
                  :src="
                    assetPreviews[
                      assetKey(question.source_id, asset.source_id, variant)
                    ]?.url
                  "
                  :alt="`第 ${index + 1} 题的${asset.asset_type}`"
                />
              </a>
              <a
                v-else-if="
                  assetPreviews[
                    assetKey(question.source_id, asset.source_id, variant)
                  ]
                "
                :href="
                  assetPreviews[
                    assetKey(question.source_id, asset.source_id, variant)
                  ]?.url
                "
                target="_blank"
                rel="noopener"
              >
                打开题目资料（{{ asset.asset_type }}）
              </a>
            </figure>
          </template>
        </div>
        <template v-if="question.response === null">
          <div
            v-if="optionEntries(question.options, question.question_type).length > 0"
            class="option-list"
          >
            <label
              v-for="[key, label] in optionEntries(question.options, question.question_type)"
              :key="key"
            >
              <input
                v-model="answers[question.source_id]"
                type="radio"
                :name="question.source_id"
                :value="key"
                :disabled="pendingQuestionSubmissions.has(`${sessionId}:${attempt?.stage_attempt_id}:${question.source_id}`)"
              />
              <strong>{{ key }}</strong>
              <span>{{ label }}</span>
            </label>
          </div>
          <textarea
            v-else
            :id="`${questionIdPrefix}-question-${index}-answer`"
            :aria-labelledby="`${questionIdPrefix}-question-${index}-number ${questionIdPrefix}-question-${index}-prompt`"
            v-model="answers[question.source_id]"
            :disabled="pendingQuestionSubmissions.has(`${sessionId}:${attempt?.stage_attempt_id}:${question.source_id}`)"
            rows="5"
            maxlength="8000"
            placeholder="请输入答案"
          ></textarea>
          <details class="confidence-details">
            <summary>记录把握程度（可选）</summary>
            <fieldset
              class="confidence-list"
              :disabled="pendingQuestionSubmissions.has(`${sessionId}:${attempt?.stage_attempt_id}:${question.source_id}`)"
            >
              <legend>这道题你有多大把握？</legend>
              <label
                v-for="choice in CONFIDENCE_CHOICES"
                :key="choice.value"
              >
                <input
                  v-model.number="confidences[question.source_id]"
                  type="radio"
                  :name="`confidence-${question.source_id}`"
                  :value="choice.value"
                />
                <span>{{ choice.label }}</span>
              </label>
            </fieldset>
          </details>
          <button
            type="button"
            :disabled="
              loading ||
              !(answers[question.source_id] ?? '').trim() ||
              !questionAssetsReady(question)
            "
            @click="submitQuestion(question)"
          >
            提交本题
          </button>
        </template>
        <div v-else class="submitted-answer">
          <span>我的答案</span>
          <p>{{ responseText(question.response) }}</p>
          <small v-if="question.review_status === 'pending_teacher'">
            等待教师复核
          </small>
          <small v-else-if="question.correct === true">已判定正确</small>
          <small v-else-if="question.correct === false">已纳入补弱诊断</small>
          <div v-if="question.standard_answer" class="question-explanation">
            <strong>参考答案：{{ question.standard_answer }}</strong>
            <p v-if="question.explanation">{{ question.explanation }}</p>
            <p v-else>这道题的逐步解析还在补充中。</p>
          </div>
        </div>
      </div>

      <div v-if="!evaluation" class="attempt-actions">
        <p v-if="awaitingTeacher">
          {{
            finalReviewMode
              ? "综合诊断正在等待教师复核，暂不能生成正式复习行动。"
              : chapterPracticeMode
                ? "本章刷题正在等待教师复核，暂不能汇总结果。"
                : "有题目等待教师复核，暂不能计算阶段成绩。"
          }}
        </p>
        <button
          type="button"
          :disabled="loading || !allSubmitted || awaitingTeacher"
          @click="evaluateCurrent"
        >
          {{
            finalReviewMode
              ? "形成期末诊断"
              : chapterPracticeMode
                ? "完成本章刷题"
                : "形成阶段诊断"
          }}
        </button>
      </div>
    </article>

    <article v-if="evaluation" class="evaluation-card">
      <strong>
        {{
          finalReviewMode
            ? "综合诊断完成"
            : chapterPracticeMode
              ? "本章刷题完成"
              : evaluationState === "passed"
            ? "阶段通过"
            : evaluationState === "exhausted"
              ? "重测机会已用完"
              : "进入补弱"
        }}
      </strong>
      <span>总分 {{ Math.round(evaluation.score * 100) }}%</span>
      <p v-if="!finalReviewMode && !chapterPracticeMode && evaluationState === 'retryable'">
        还可重测 {{ evaluation.retests_remaining }} 次
      </p>
      <p v-else-if="!finalReviewMode && !chapterPracticeMode && evaluationState === 'exhausted'">
        你仍可复习薄弱知识点，但系统不会再生成新试卷。
      </p>
      <p v-if="evaluation.weak_knowledge_point_source_ids.length">
        {{
          chapterPracticeMode
            ? `已识别 ${evaluation.weak_knowledge_point_source_ids.length} 个薄弱知识点，结果已记录到期末复习计划。`
            : `已识别 ${evaluation.weak_knowledge_point_source_ids.length} 个薄弱知识点，补弱建议如下。`
        }}
      </p>
      <div
        v-if="
          finalReviewMode ||
          chapterPracticeMode ||
          evaluationState === 'passed' ||
          evaluationState === 'exhausted'
        "
        class="attempt-actions"
      >
        <button type="button" :disabled="loading" @click="closeStageResult">
          {{
            finalReviewMode
              ? "查看期末复习计划"
              : chapterPracticeMode
                ? "返回期末复习"
                : "返回学习路线"
          }}
        </button>
      </div>
    </article>

    <article
      v-if="remediation && !finalReviewMode && !chapterPracticeMode"
      id="remediation-panel"
      class="remediation-panel"
    >
      <div>
        <p class="eyebrow">补弱学习</p>
        <h3>针对性补弱</h3>
        <p>{{ studentFacingRemediationText(remediation.fallback_action) }}</p>
      </div>
      <div
        v-for="(route, routeIndex) in remediation.routes"
        :key="route.source_id"
        class="remediation-route"
      >
        <p class="eyebrow">优先补学 {{ routeIndex + 1 }}</p>
        <strong>{{ topicLabel(route.knowledge_point_name) }}</strong>
        <p v-if="route.evidence" class="diagnosis-evidence">
          依据：本次相关题 {{ route.evidence.evidence_count }} 道，其中
          {{ route.evidence.below_weakness_line_count }} 道需要补强，平均得分
          {{ Math.round(route.evidence.weighted_average_score * 100) }}%。
        </p>
        <p>{{ studentFacingRemediationText(route.weakness_description) }}</p>
        <ol>
          <li>{{ studentFacingRemediationText(route.steps) }}</li>
          <li>
            完成标准：{{
              studentFacingRemediationText(route.completion_standard)
            }}
          </li>
          <li>
            重测方式：{{ studentFacingRemediationText(route.retest_strategy) }}
          </li>
        </ol>
        <RouterLink
          data-action="learn-remediation-point"
          class="learning-link"
          :to="remediationPointUrl(route.knowledge_point_source_id)"
        >
          去补学这个知识点
        </RouterLink>
      </div>
      <div v-if="evaluationState === 'retryable'" class="attempt-actions">
        <button
          v-if="!remediation.acknowledged"
          type="button"
          :disabled="loading"
          @click="acknowledgeRemediation"
        >
          我已完成这些补学
        </button>
        <button
          v-else
          type="button"
          :disabled="loading"
          @click="startRetest()"
        >
          开始薄弱点重测
        </button>
      </div>
    </article>
  </section>
</template>
