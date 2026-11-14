<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from "vue";
import QaAnswerText from "./QaAnswerText.vue";
import QaMemoryDetails from "./QaMemoryDetails.vue";
import { topicLabel } from "../learningLabels";
import { usePageHelp } from "../pageHelp";
const qaHelp = "依据当前课程资料回答；其他知识点记忆可按需展开。清空本页对话不会删除按隐私流程保留的记录。";
const sharedHelp = usePageHelp(computed(() => [{ title: "答疑记录与依据", text: qaHelp }]));

import {
  ApiError,
  askKnowledgePointQuestion,
  forgetKnowledgePointQaMemory,
  listKnowledgePointQaMemory,
  type KnowledgePointQaMemoryItem,
  type KnowledgePointQaPreviousTurn,
  type KnowledgePointQaResponse
} from "../api";

const props = withDefaults(defineProps<{
  accessToken: string;
  courseId: string;
  contentVersionId: string;
  coursePathBindingId?: string | null;
  stageSourceId: string;
  pointSourceId: string;
  pointName: string;
  pathType?: "beginner" | "final_review" | "exam_408";
}>(), {
  pathType: "beginner"
});

const emit = defineEmits<{ "refresh-point": [] }>();

type QaUiState =
  | { kind: "idle"; notice: string | null }
  | { kind: "loading" }
  | { kind: "answered"; response: KnowledgePointQaResponse }
  | { kind: "partial"; response: KnowledgePointQaResponse }
  | { kind: "needs_clarification"; response: KnowledgePointQaResponse }
  | { kind: "redirected"; response: KnowledgePointQaResponse }
  | { kind: "blocked"; response: KnowledgePointQaResponse }
  | {
      kind: "failure";
      message: string;
      retryAllowed: boolean;
      retryAfterSeconds: number | null;
    };
type QaFailureState = Extract<QaUiState, { kind: "failure" }>;
type QaConversationEntry = {
  clientRequestId: string;
  question: string;
  response: KnowledgePointQaResponse;
};

const MAX_PREVIOUS_TURNS = 3;
const MAX_PREVIOUS_QUESTION_CHARS = 2000;
const CONTEXT_ELIGIBLE_RESULTS = new Set([
  "answered",
  "partial",
  "needs_clarification"
]);

const QA_MEMORY_RESULT_LABELS: Record<string, string> = {
  answered: "已回答",
  partial: "已部分回答",
  needs_clarification: "需补充澄清",
  redirected: "已引导至相关资料",
  blocked: "已拦截并说明边界"
};

function qaMemoryResultLabel(
  result: string | null | undefined
): string {
  return result ? (QA_MEMORY_RESULT_LABELS[result] ?? "已完成") : "已完成";
}

const state = ref<QaUiState>({ kind: "idle", notice: null });
const question = ref("");
const submittedQuestion = ref("");
const clientRequestId = ref<string | null>(null);
const submittedPreviousTurns = ref<KnowledgePointQaPreviousTurn[]>([]);
const conversationTurns = ref<QaConversationEntry[]>([]);
const memoryItems = ref<KnowledgePointQaMemoryItem[]>([]);
const memorySearch = ref("");
const memoryAppliedKeyword = ref("");
const memoryNextOffset = ref<number | null>(null);
const memoryLoadingMore = ref(false);
const memoryError = ref<string | null>(null);
const controller = ref<AbortController | null>(null);
const textarea = ref<HTMLTextAreaElement | null>(null);
const retryRemaining = ref(0);
const versionRefreshPending = ref(false);
const versionRefreshReady = ref(false);
let retryTimer: ReturnType<typeof setInterval> | null = null;
let requestGeneration = 0;
let memoryGeneration = 0;

const response = computed(() =>
  "response" in state.value ? state.value.response : null
);
const visibleMemoryItems = computed(() => {
  const activeRequests = new Set(conversationTurns.value.map((turn) => turn.clientRequestId));
  if (response.value && clientRequestId.value) activeRequests.add(clientRequestId.value);
  const search = memorySearch.value.trim().toLocaleLowerCase();
  return memoryItems.value.filter((item) =>
    !activeRequests.has(item.client_request_id) &&
    (!search || [item.chapter, item.knowledge_point_title, item.assistant_preview]
      .some((part) => part?.toLocaleLowerCase().includes(search)))
  );
});
const currentPointMemoryItems = computed(() =>
  visibleMemoryItems.value.filter(
    (item) => item.knowledge_point_source_id === props.pointSourceId
  )
);
const otherPointMemoryItems = computed(() =>
  visibleMemoryItems.value.filter(
    (item) => item.knowledge_point_source_id !== props.pointSourceId
  )
);
const otherPointMemoryGroups = computed(() => {
  const groups = new Map<string, KnowledgePointQaMemoryItem[]>();
  for (const item of otherPointMemoryItems.value) {
    const chapter = item.chapter ?? "其他章节";
    groups.set(chapter, [...(groups.get(chapter) ?? []), item]);
  }
  return Array.from(groups, ([chapter, items]) => ({ chapter, items }));
});
const isLoading = computed(() => state.value.kind === "loading");
const submitDisabled = computed(
  () =>
    isLoading.value ||
    question.value.trim().length === 0 ||
    retryRemaining.value > 0 ||
    versionRefreshPending.value
);

function stopRetryTimer(): void {
  if (retryTimer !== null) {
    clearInterval(retryTimer);
    retryTimer = null;
  }
}

function beginRetryCountdown(seconds: number | null): void {
  stopRetryTimer();
  retryRemaining.value = seconds ?? 0;
  if (retryRemaining.value === 0) return;
  retryTimer = setInterval(() => {
    retryRemaining.value = Math.max(0, retryRemaining.value - 1);
    if (retryRemaining.value === 0) stopRetryTimer();
  }, 1000);
}

function newRequestId(): string {
  return `qa:${crypto.randomUUID()}`;
}

async function refreshMemory(): Promise<void> {
  const generation = ++memoryGeneration;
  const courseId = props.courseId;
  const contentVersionId = props.contentVersionId;
  const pathType = props.pathType;
  const keyword = memoryAppliedKeyword.value;
  memoryNextOffset.value = null;
  memoryLoadingMore.value = false;
  try {
    const listed = await listKnowledgePointQaMemory(
      props.accessToken,
      courseId,
      contentVersionId,
      pathType,
      { keyword, offset: 0, limit: 50 }
    );
    if (
      generation !== memoryGeneration ||
      courseId !== props.courseId ||
      contentVersionId !== props.contentVersionId ||
      pathType !== props.pathType
    ) return;
    memoryItems.value = Array.isArray(listed.items) ? listed.items : [];
    memoryNextOffset.value = listed.next_offset ?? null;
  } catch {
    if (generation !== memoryGeneration) return;
    memoryItems.value = [];
    memoryNextOffset.value = null;
  }
}

function applyMemorySearch(): void {
  memoryAppliedKeyword.value = memorySearch.value.trim();
  void refreshMemory();
}

function clearMemorySearch(): void {
  memorySearch.value = "";
  memoryAppliedKeyword.value = "";
  void refreshMemory();
}

async function loadMoreMemory(): Promise<void> {
  const offset = memoryNextOffset.value;
  if (offset === null || memoryLoadingMore.value) return;
  const generation = memoryGeneration;
  const courseId = props.courseId;
  const contentVersionId = props.contentVersionId;
  const pathType = props.pathType;
  const keyword = memoryAppliedKeyword.value;
  memoryLoadingMore.value = true;
  memoryError.value = null;
  try {
    const listed = await listKnowledgePointQaMemory(
      props.accessToken, courseId, contentVersionId, pathType,
      { keyword, offset, limit: 50 }
    );
    if (generation !== memoryGeneration || courseId !== props.courseId ||
        contentVersionId !== props.contentVersionId || pathType !== props.pathType ||
        keyword !== memoryAppliedKeyword.value) return;
    const seen = new Set(memoryItems.value.map((item) => item.interaction_id));
    memoryItems.value = [
      ...memoryItems.value,
      ...listed.items.filter((item) => !seen.has(item.interaction_id))
    ];
    memoryNextOffset.value = listed.next_offset ?? null;
  } catch {
    if (generation === memoryGeneration) memoryError.value = "加载更多课程记忆失败，请稍后重试。";
  } finally {
    if (generation === memoryGeneration) memoryLoadingMore.value = false;
  }
}

async function forgetMemory(interactionId: string): Promise<void> {
  const generation = memoryGeneration;
  const courseId = props.courseId;
  const contentVersionId = props.contentVersionId;
  const pathType = props.pathType;
  const isCurrent = () =>
    generation === memoryGeneration &&
    courseId === props.courseId &&
    contentVersionId === props.contentVersionId &&
    pathType === props.pathType;
  memoryError.value = null;
  try {
    await forgetKnowledgePointQaMemory(
      props.accessToken,
      interactionId,
      courseId,
      contentVersionId,
      pathType
    );
    if (!isCurrent()) return;
    await refreshMemory();
  } catch {
    if (isCurrent()) {
      memoryError.value = "删除这条记忆失败，原记录仍保留，请稍后重试。";
    }
  }
}

function focusQuestion(): void {
  void nextTick(() => textarea.value?.focus());
}

function failureFrom(error: ApiError): QaFailureState {
  if (error.code === "qa_request_in_progress") {
    return {
      kind: "failure",
      message: "这次回答仍在整理，请稍后手动取回。",
      retryAllowed: true,
      retryAfterSeconds: error.retryAfterSeconds
    };
  }
  if (error.code === "qa_rate_limited") {
    return {
      kind: "failure",
      message: "你提问得有些快，请稍等片刻再试。",
      retryAllowed: true,
      retryAfterSeconds: error.retryAfterSeconds
    };
  }
  if (["content_version_changed", "content_generation_changed"].includes(error.code)) {
    return {
      kind: "failure",
      message: "课程内容已经变化，正在重新读取当前知识点。",
      retryAllowed: false,
      retryAfterSeconds: null
    };
  }
  if (error.code === "qa_question_invalid") {
    return {
      kind: "failure",
      message: "这个问题为空或过长，请修改后重新提交。",
      retryAllowed: false,
      retryAfterSeconds: null
    };
  }
  if (error.code === "qa_context_invalid") {
    return {
      kind: "failure",
      message: "本页连续对话已经失效，请清空本页对话后重新提问。",
      retryAllowed: false,
      retryAfterSeconds: null
    };
  }
  if (
    [
      "invalid_access_token",
      "pilot_consent_required",
      "pilot_consent_withdrawn",
      "active_enrollment_required",
      "role_scope_required",
      "point_not_in_stage"
    ].includes(error.code)
  ) {
    return {
      kind: "failure",
      message: "当前身份或学习范围已经变化，请返回学习路线重新进入。",
      retryAllowed: false,
      retryAfterSeconds: null
    };
  }
  if (error.code === "client_request_id_conflict") {
    return {
      kind: "failure",
      message: "请求编号与问题不一致，请修改问题后重新提交。",
      retryAllowed: false,
      retryAfterSeconds: null
    };
  }
  return {
    kind: "failure",
    message: "系统暂时无法完成回答，你的问题已经保留，可以安全重试。",
    retryAllowed: true,
    retryAfterSeconds: error.retryAfterSeconds
  };
}

function responseCanContinue(
  value: KnowledgePointQaResponse | null
): value is KnowledgePointQaResponse {
  return value !== null && CONTEXT_ELIGIBLE_RESULTS.has(value.result);
}

function historyAssistantText(value: KnowledgePointQaResponse): string {
  return [value.answer, value.boundary_message, value.clarification_prompt]
    .filter((part): part is string => Boolean(part))
    .join("\n");
}

function previousTurnPayload(): KnowledgePointQaPreviousTurn[] {
  return conversationTurns.value.map((turn) => ({
    client_request_id: turn.clientRequestId,
    question: turn.question
  }));
}

function appendCurrentTurn(): void {
  if (
    !responseCanContinue(response.value) ||
    clientRequestId.value === null ||
    submittedQuestion.value.length === 0 ||
    conversationTurns.value.some(
      (turn) => turn.clientRequestId === clientRequestId.value
    )
  ) {
    return;
  }
  const next = [
    ...conversationTurns.value,
    {
      clientRequestId: clientRequestId.value,
      question: submittedQuestion.value,
      response: response.value
    }
  ];
  while (
    next.length > MAX_PREVIOUS_TURNS ||
    next.reduce((total, turn) => total + turn.question.length, 0) >
      MAX_PREVIOUS_QUESTION_CHARS
  ) {
    next.shift();
  }
  conversationTurns.value = next;
}

async function submitQuestion(forceNewId = false): Promise<void> {
  if (
    isLoading.value ||
    retryRemaining.value > 0 ||
    versionRefreshPending.value
  ) {
    return;
  }
  const normalizedQuestion = question.value.trim();
  if (!normalizedQuestion) {
    state.value = { kind: "idle", notice: "请先写下一个问题。" };
    focusQuestion();
    return;
  }

  const canReuse =
    !forceNewId &&
    clientRequestId.value !== null &&
    submittedQuestion.value === normalizedQuestion;
  if (!canReuse) appendCurrentTurn();
  const requestId = canReuse ? clientRequestId.value! : newRequestId();
  const previousTurns = canReuse
    ? submittedPreviousTurns.value.map((turn) => ({ ...turn }))
    : previousTurnPayload();
  submittedQuestion.value = normalizedQuestion;
  clientRequestId.value = requestId;
  submittedPreviousTurns.value = previousTurns.map((turn) => ({ ...turn }));
  question.value = normalizedQuestion;
  versionRefreshReady.value = false;
  stopRetryTimer();
  retryRemaining.value = 0;

  const activeController = new AbortController();
  controller.value = activeController;
  const generation = ++requestGeneration;
  state.value = { kind: "loading" };

  try {
    const result = await askKnowledgePointQuestion(
      props.accessToken,
      props.pointSourceId,
      requestId,
      {
        course_id: props.courseId,
        content_version_id: props.contentVersionId,
        course_path_binding_id: props.coursePathBindingId,
        stage_source_id: props.stageSourceId,
        path_type: props.pathType,
        question: normalizedQuestion,
        previous_turns: previousTurns
      },
      activeController.signal
    );
    if (generation !== requestGeneration) return;
    state.value = { kind: result.result, response: result };
    if (result.result === "needs_clarification") focusQuestion();
    void refreshMemory();
  } catch (caught) {
    if (generation !== requestGeneration) return;
    if (caught instanceof DOMException && caught.name === "AbortError") {
      state.value = {
        kind: "idle",
        notice: "已停止页面等待，后台可能仍在处理；再次提交会安全取回结果。"
      };
      return;
    }
    const failure =
      caught instanceof ApiError
        ? failureFrom(caught)
        : {
            kind: "failure" as const,
            message: "系统暂时无法完成回答，你的问题已经保留，可以安全重试。",
            retryAllowed: true,
            retryAfterSeconds: null
          };
    state.value = failure;
    beginRetryCountdown(failure.retryAfterSeconds);
    if (caught instanceof ApiError && ["content_version_changed", "content_generation_changed"].includes(caught.code)) {
      versionRefreshPending.value = true;
      versionRefreshReady.value = false;
      emit("refresh-point");
    }
  } finally {
    if (generation === requestGeneration) controller.value = null;
  }
}

function cancelRequest(): void {
  if (!controller.value) return;
  requestGeneration += 1;
  controller.value.abort();
  controller.value = null;
  state.value = {
    kind: "idle",
    notice: "已停止页面等待，后台可能仍在处理；再次提交会安全取回结果。"
  };
}

function resetCurrentExchange(): void {
  requestGeneration += 1;
  controller.value?.abort();
  controller.value = null;
  stopRetryTimer();
  retryRemaining.value = 0;
  question.value = "";
  submittedQuestion.value = "";
  clientRequestId.value = null;
  submittedPreviousTurns.value = [];
  versionRefreshPending.value = false;
  versionRefreshReady.value = false;
  state.value = { kind: "idle", notice: null };
}

function continueConversation(): void {
  appendCurrentTurn();
  resetCurrentExchange();
  focusQuestion();
}

function clearConversation(focusAfterReset = true): void {
  if (!focusAfterReset) textarea.value?.blur();
  conversationTurns.value = [];
  resetCurrentExchange();
  if (focusAfterReset) focusQuestion();
}

function startNewQuestion(): void {
  clearConversation();
}

function retryQuestion(): void {
  void submitQuestion(false);
}

function confirmVersionRetry(): void {
  versionRefreshPending.value = false;
  versionRefreshReady.value = false;
  void submitQuestion(true);
}

watch(
  () => `${props.contentVersionId}:${props.coursePathBindingId ?? ""}`,
  (current, previous) => {
    if (current === previous) return;
    conversationTurns.value = [];
    submittedPreviousTurns.value = [];
    if (!versionRefreshPending.value) {
      clearConversation(false);
      return;
    }
    versionRefreshPending.value = false;
    versionRefreshReady.value = true;
    state.value = {
      kind: "failure",
      message: "课程内容已经更新。请确认后使用新版本重新提交保留的问题。",
      retryAllowed: false,
      retryAfterSeconds: null
    };
  }
);

watch(
  () => [props.courseId, props.contentVersionId, props.pathType],
  () => {
    memoryError.value = null;
    memorySearch.value = "";
    memoryAppliedKeyword.value = "";
    void refreshMemory();
  },
  { immediate: true }
);

watch(
  () => props.pointSourceId,
  (current, previous) => {
    if (current === previous) return;
    clearConversation(false);
  }
);

watch(
  () => [props.courseId, props.stageSourceId, props.pathType],
  (current, previous) => {
    if (
      current[0] !== previous[0] ||
      current[1] !== previous[1] ||
      current[2] !== previous[2]
    ) {
      clearConversation(false);
    }
  }
);

onBeforeUnmount(() => {
  requestGeneration += 1;
  memoryGeneration += 1;
  controller.value?.abort();
  stopRetryTimer();
});
</script>

<template>
  <article
    class="knowledge-point-qa-card"
    :data-state="state.kind"
    aria-labelledby="knowledge-point-qa-title"
  >
    <h3 id="knowledge-point-qa-title">关于“{{ topicLabel(pointName) }}”还有疑问？</h3>
  <details class="learning-context-details" data-ui-key="qa-memory-search"><summary>查找以往答疑</summary>
  <p v-if="memoryError" class="inline-error" role="alert">
    {{ memoryError }}
  </p>
  <label for="qa-memory-search">查找课程记忆</label>
  <input
    id="qa-memory-search"
    v-model="memorySearch"
    type="search"
    placeholder="输入章节、知识点或回答关键词"
    @keydown.enter.prevent="applyMemorySearch"
  />
  <div class="qa-memory-search-actions">
    <button type="button" class="secondary-button" data-action="search-all-memory" @click="applyMemorySearch">搜索全部记忆</button>
    <button v-if="memoryAppliedKeyword" type="button" class="secondary-button" @click="clearMemorySearch">清除搜索</button>
  </div>
  <p v-if="memoryAppliedKeyword && !memoryItems.length">没有找到包含“{{ memoryAppliedKeyword }}”的课程记忆。</p>
  </details>

    <details data-fold-section="current-point"
      v-if="currentPointMemoryItems.length"
      class="qa-memory"
      data-memory-scope="current-point"
      aria-label="当前知识点答疑记忆"
    >
      <summary class="fold-summary"><h4>当前知识点的答疑记忆 <small class="fold-count">{{ currentPointMemoryItems.length }} 条</small></h4></summary>
      <ul>
        <li
          v-for="item in currentPointMemoryItems"
          :key="item.interaction_id"
        >
          <p>
            {{ topicLabel(item.knowledge_point_title ?? "课程知识点") }}
            · {{ qaMemoryResultLabel(item.result) }}
          </p>
          <div v-if="item.assistant_preview"><span>回答预览：</span><QaAnswerText :text="item.assistant_preview" /></div>
          <QaMemoryDetails
            :interaction-id="item.interaction_id" :access-token="accessToken"
            :course-id="courseId" :content-version-id="contentVersionId" :path-type="pathType"
          />
          <button
            type="button"
            class="secondary-button"
            :data-action="`forget-memory-${item.interaction_id}`"
            @click="forgetMemory(item.interaction_id)"
          >
            删除这条记忆
          </button>
        </li>
      </ul>
    </details>

    <details
      v-if="otherPointMemoryItems.length"
      class="qa-memory qa-memory-archive"
      data-memory-scope="other-points"
    >
      <summary>
        查看其他知识点的课程记忆（{{ otherPointMemoryItems.length }}）
      </summary>
      <div v-for="group in otherPointMemoryGroups" :key="group.chapter">
        <h5>{{ group.chapter }}</h5>
        <ul>
        <li v-for="item in group.items" :key="item.interaction_id">
          <p>
            {{ topicLabel(item.knowledge_point_title ?? "课程知识点") }}
            · {{ qaMemoryResultLabel(item.result) }}
          </p>
          <div v-if="item.assistant_preview"><span>回答预览：</span><QaAnswerText :text="item.assistant_preview" /></div>
          <QaMemoryDetails
            :interaction-id="item.interaction_id" :access-token="accessToken"
            :course-id="courseId" :content-version-id="contentVersionId" :path-type="pathType"
          />
          <button
            type="button"
            class="secondary-button"
            :data-action="`forget-memory-${item.interaction_id}`"
            @click="forgetMemory(item.interaction_id)"
          >
            删除这条记忆
          </button>
        </li>
        </ul>
      </div>
    </details>

    <button v-if="memoryNextOffset !== null" type="button" class="secondary-button" data-action="load-more-memory" :disabled="memoryLoadingMore" @click="loadMoreMemory">
      {{ memoryLoadingMore ? "正在加载…" : "加载更多课程记忆" }}
    </button>

    <details data-fold-section="conversation"
      v-if="conversationTurns.length"
      class="qa-conversation-history"
      aria-label="本页连续对话"
    >
      <summary class="fold-summary"><h4>本页连续对话 <small class="fold-count">{{ conversationTurns.length }} 条</small></h4></summary>
      <ol>
        <li v-for="turn in conversationTurns" :key="turn.clientRequestId">
          <p class="qa-history-question"><strong>你：</strong>{{ turn.question }}</p>
          <div class="qa-history-answer">
            <strong>答疑助手：</strong><QaAnswerText :text="historyAssistantText(turn.response)" />
          </div>
          <ul v-if="turn.response.citations.length" class="qa-history-citations">
            <li
              v-for="citation in turn.response.citations"
              :key="citation.evidence_id"
            >
              {{ citation.label }} · {{ citation.source_reference }}
            </li>
          </ul>
        </li>
      </ol>
    </details>

    <form class="qa-form" @submit.prevent="submitQuestion(false)">
      <label for="knowledge-point-question">写下你的问题</label>
      <textarea
        id="knowledge-point-question"
        ref="textarea"
        v-model="question"
        name="knowledge-point-question"
        rows="4"
        maxlength="1000"
        :disabled="isLoading"
        placeholder="例如：进程和程序最关键的区别是什么？"
      />
      <div class="qa-actions">
        <button
          type="submit"
          data-action="submit-qa"
          :disabled="submitDisabled"
        >
          {{ isLoading ? "正在回答…" : "提交问题" }}
        </button>
        <button
          v-if="isLoading"
          type="button"
          class="secondary-button"
          data-action="cancel-qa"
          @click="cancelRequest"
        >
          停止等待
        </button>
      </div>
    </form>

    <p
      v-if="state.kind === 'idle' && state.notice"
      class="qa-notice"
      role="status"
    >
      {{ state.notice }}
    </p>

    <div
      v-if="state.kind === 'loading'"
      class="qa-loading"
      aria-live="polite"
    >
      正在整理回答…
    </div>

    <section v-if="state.kind === 'answered' && response" class="qa-result">
      <h4>回答</h4>
      <QaAnswerText class="qa-answer" :text="response.answer" />
    </section>

    <section v-else-if="state.kind === 'partial' && response" class="qa-result">
      <h4>当前资料可以确认</h4>
      <QaAnswerText class="qa-answer" :text="response.answer" />
      <div class="qa-boundary">
        <strong>当前资料不能确认</strong>
        <p>{{ response.boundary_message }}</p>
      </div>
    </section>

    <section
      v-else-if="state.kind === 'needs_clarification' && response"
      class="qa-result qa-clarification"
    >
      <h4>需要你再说明一点</h4>
      <p>{{ response.clarification_prompt }}</p>
    </section>

    <section
      v-else-if="state.kind === 'redirected' && response"
      class="qa-result qa-redirect"
    >
      <h4>这个问题更适合在另一个知识点继续</h4>
      <RouterLink
        v-if="response.redirect_target"
        :to="response.redirect_target.url"
      >
        {{ topicLabel(response.redirect_target.name) }}
      </RouterLink>
    </section>

    <section
      v-else-if="state.kind === 'blocked' && response"
      class="qa-result qa-blocked"
    >
      <h4>这个请求不能直接回答</h4>
      <p>{{ response.boundary_message }}</p>
      <p>你仍可以询问相关概念、判断方法或学习思路。</p>
      <button
        type="button"
        class="secondary-button"
        data-action="new-question"
        @click="startNewQuestion"
      >
        换一个问题
      </button>
    </section>

    <ul v-if="response?.citations.length" class="qa-citations">
      <li v-for="item in response.citations" :key="item.evidence_id">
        <strong>{{ item.label }}</strong>
        <span>{{ item.source_reference }}</span>
        <small>内容版本 {{ item.content_version_label }}</small>
      </li>
    </ul>

    <div
      v-if="state.kind === 'failure'"
      class="qa-system-error"
      role="alert"
    >
      <p>{{ state.message }}</p>
      <p v-if="retryRemaining > 0">
        {{ retryRemaining }} 秒后可以再次尝试。
      </p>
      <button
        v-if="state.retryAllowed"
        type="button"
        data-action="retry-qa"
        :disabled="retryRemaining > 0"
        @click="retryQuestion"
      >
        {{ retryRemaining > 0 ? "请稍候" : "重试这次问题" }}
      </button>
      <button
        v-if="versionRefreshReady"
        type="button"
        data-action="confirm-version-retry"
        @click="confirmVersionRetry"
      >
        使用新版本重新提问
      </button>
    </div>

    <div
      v-if="
        ['answered', 'partial', 'needs_clarification', 'redirected'].includes(
          state.kind
        ) || conversationTurns.length
      "
      class="qa-conversation-actions"
    >
      <button
        v-if="['answered', 'partial', 'needs_clarification'].includes(state.kind)"
        type="button"
        class="secondary-button qa-new-question"
        data-action="continue-conversation"
        @click="continueConversation"
      >
        {{ state.kind === "needs_clarification" ? "补充说明" : "继续追问" }}
      </button>
      <button
        v-if="state.kind === 'redirected'"
        type="button"
        class="secondary-button qa-new-question"
        data-action="new-question"
        @click="startNewQuestion"
      >
        换一个问题
      </button>
      <p class="qa-privacy-note">清空本页对话不会删除按隐私流程保留的记录。</p>
      <button
        type="button"
        class="secondary-button qa-new-question"
        data-action="clear-conversation"
        @click="clearConversation()"
      >
        清空本页对话
      </button>
    </div>
    <details v-if="!sharedHelp" class="learning-context-details"><summary>答疑记录与依据</summary><p>{{ qaHelp }}</p></details>
  </article>
</template>
