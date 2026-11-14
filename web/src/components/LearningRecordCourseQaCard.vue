<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref } from "vue";
import { topicLabel } from "../learningLabels";

import {
  ApiError,
  askLearningRecordCourseQuestion,
  type KnowledgePointQaResponse
} from "../api";

const props = defineProps<{ accessToken: string; courseId: string }>();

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

const state = ref<QaUiState>({ kind: "idle", notice: null });
const question = ref("");
const submittedQuestion = ref("");
const clientRequestId = ref<string | null>(null);
const controller = ref<AbortController | null>(null);
const textarea = ref<HTMLTextAreaElement | null>(null);
const retryRemaining = ref(0);
let retryTimer: ReturnType<typeof setInterval> | null = null;
let requestGeneration = 0;

const response = computed(() =>
  "response" in state.value ? state.value.response : null
);
const isLoading = computed(() => state.value.kind === "loading");
const submitDisabled = computed(
  () =>
    isLoading.value ||
    question.value.trim().length === 0 ||
    retryRemaining.value > 0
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
  return `record-course-qa:${crypto.randomUUID()}`;
}

function focusQuestion(): void {
  void nextTick(() => textarea.value?.focus());
}

function failureFrom(error: ApiError): Extract<QaUiState, { kind: "failure" }> {
  if (error.code === "qa_request_in_progress" || error.code === "qa_rate_limited") {
    return {
      kind: "failure",
      message:
        error.code === "qa_rate_limited"
          ? "你提问得有些快，请稍等片刻再试。"
          : "这次回答仍在整理，请稍后手动取回。",
      retryAllowed: true,
      retryAfterSeconds: error.retryAfterSeconds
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
  if (
    [
      "invalid_access_token",
      "pilot_consent_required",
      "pilot_consent_withdrawn",
      "active_enrollment_required",
      "role_scope_required"
    ].includes(error.code)
  ) {
    return {
      kind: "failure",
      message: "当前身份或学习范围已经变化，请返回学习路线重新进入。",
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

async function submitQuestion(forceNewId = false): Promise<void> {
  if (isLoading.value || retryRemaining.value > 0) return;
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
  const requestId = canReuse ? clientRequestId.value! : newRequestId();
  submittedQuestion.value = normalizedQuestion;
  clientRequestId.value = requestId;
  question.value = normalizedQuestion;
  stopRetryTimer();
  retryRemaining.value = 0;
  const activeController = new AbortController();
  controller.value = activeController;
  const generation = ++requestGeneration;
  state.value = { kind: "loading" };
  try {
    const result = await askLearningRecordCourseQuestion(
      props.accessToken,
      requestId,
      { course_id: props.courseId, question: normalizedQuestion },
      activeController.signal
    );
    if (generation !== requestGeneration) return;
    state.value = { kind: result.result, response: result };
    if (result.result === "needs_clarification") focusQuestion();
  } catch (caught) {
    if (generation !== requestGeneration) return;
    if (caught instanceof DOMException && caught.name === "AbortError") {
      state.value = { kind: "idle", notice: "已取消这次提问。" };
      return;
    }
    if (caught instanceof ApiError) {
      const failure = failureFrom(caught);
      state.value = failure;
      if (failure.retryAllowed) beginRetryCountdown(failure.retryAfterSeconds);
      return;
    }
    state.value = {
      kind: "failure",
      message: "系统暂时无法完成回答，你的问题已经保留，可以安全重试。",
      retryAllowed: true,
      retryAfterSeconds: null
    };
  } finally {
    if (generation === requestGeneration) controller.value = null;
  }
}

function retryQuestion(): void {
  void submitQuestion(false);
}

function cancelRequest(): void {
  controller.value?.abort();
}

onBeforeUnmount(() => {
  requestGeneration += 1;
  controller.value?.abort();
  stopRetryTimer();
});
</script>

<template>
  <section
    data-record-course-qa
    class="knowledge-point-qa-card"
    aria-labelledby="record-course-qa-title"
  >
    <div class="learning-section-heading">
      <p class="route-kicker">课程知识问答</p>
      <h3 id="record-course-qa-title">问一问操作系统知识</h3>
      <p>依据当前课程资料回答，不读取学习进度。</p>
    </div>

    <form class="qa-form" @submit.prevent="submitQuestion(false)">
      <label for="learning-record-course-question">写下你的问题</label>
      <textarea
        id="learning-record-course-question"
        ref="textarea"
        v-model="question"
        name="learning-record-course-question"
        rows="4"
        maxlength="1000"
        :disabled="isLoading"
        placeholder="例如：什么是进程状态？"
      />
      <div class="qa-actions">
        <button
          type="submit"
          data-action="submit-record-course-qa"
          :disabled="submitDisabled"
        >
          {{ isLoading ? "正在回答…" : "提交问题" }}
        </button>
        <button
          v-if="isLoading"
          type="button"
          class="secondary-button"
          data-action="cancel-record-course-qa"
          @click="cancelRequest"
        >
          取消
        </button>
      </div>
    </form>

    <p v-if="state.kind === 'idle' && state.notice" class="qa-notice">
      {{ state.notice }}
    </p>
    <p v-else-if="isLoading" class="qa-notice" aria-live="polite">正在整理回答…</p>

    <section
      v-if="state.kind === 'answered' && response"
      class="qa-result"
    >
      <h4>根据当前课程资料</h4>
      <p>{{ response.answer }}</p>
    </section>
    <section
      v-else-if="state.kind === 'partial' && response"
      class="qa-result"
    >
      <h4>资料里能确认的部分</h4>
      <p>{{ response.answer }}</p>
      <p>{{ response.boundary_message }}</p>
    </section>
    <section
      v-else-if="state.kind === 'needs_clarification' && response"
      class="qa-result"
    >
      <h4>需要你再说明一点</h4>
      <p>{{ response.clarification_prompt }}</p>
    </section>
    <section
      v-else-if="state.kind === 'redirected' && response?.redirect_target"
      class="qa-result"
    >
      <h4>更适合打开这个知识点</h4>
      <a :href="response.redirect_target.url">{{ topicLabel(response.redirect_target.name) }}</a>
    </section>
    <section
      v-else-if="state.kind === 'blocked' && response"
      class="qa-result qa-blocked"
    >
      <h4>这次还不能直接用课程资料回答</h4>
      <p>{{ response.boundary_message }}</p>
    </section>
    <ul v-if="response?.citations.length" class="qa-citations">
      <li v-for="item in response.citations" :key="item.evidence_id">
        <strong>{{ item.label }}</strong>
        <span>{{ item.source_reference }}</span>
        <small>内容版本 {{ item.content_version_label }}</small>
      </li>
    </ul>
    <div v-if="state.kind === 'failure'" class="qa-system-error" role="alert">
      <p>{{ state.message }}</p>
      <button
        v-if="state.retryAllowed"
        type="button"
        data-action="retry-record-course-qa"
        :disabled="retryRemaining > 0"
        @click="retryQuestion"
      >
        {{ retryRemaining > 0 ? "请稍候" : "重试这次问题" }}
      </button>
    </div>
  </section>
</template>
