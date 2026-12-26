<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { useRoute } from "vue-router";
import TopicLines from "./TopicLines.vue";

import {
  ApiError,
  loadStageAttempt,
  type StageAttemptDetail,
  type StageQuestion
} from "../api";

const props = defineProps<{ accessToken: string; refreshKey: number }>();
const route = useRoute();

const attempt = ref<StageAttemptDetail | null>(null);
const loading = ref(false);
const error = ref<string | null>(null);
const retryable = ref(false);
let refreshGeneration = 0;
const courseId = computed(() => readQuery("courseId"));
const sessionId = computed(() => readQuery("sessionId"));
const attemptId = computed(() => readQuery("attemptId"));

function readQuery(name: string): string {
  const value = route.query[name];
  return typeof value === "string" ? value.trim() : "";
}

function readableError(caught: unknown): { message: string; canRetry: boolean } {
  if (
    caught instanceof ApiError &&
    ["learning_session_not_found", "stage_attempt_not_found"].includes(caught.code)
  ) {
    return { message: "找不到这份历史作答，可能已无权访问。", canRetry: false };
  }
  return { message: "暂时无法读取这份历史作答，请检查网络后重试。", canRetry: true };
}

function questionResultText(question: StageQuestion): string {
  if (question.correct === true) return "已答对";
  if (question.correct === false) return "已答错";
  return "尚未完成评分";
}

function responseText(value: unknown): string {
  if (value === null || value === undefined || value === "") return "未提交答案";
  if (typeof value === "string" || typeof value === "number") return String(value);
  return JSON.stringify(value);
}

function optionsText(value: unknown): string[] {
  if (Array.isArray(value)) {
    return value.map((item) => String(item));
  }
  if (typeof value === "object" && value !== null) {
    return Object.entries(value).map(([key, item]) =>
      `${key}. ${typeof item === "string" ? item : JSON.stringify(item)}`
    );
  }
  if (typeof value !== "string" || !value.trim()) return [];
  const matches = [
    ...value.trim().matchAll(/([A-Ha-h])\s*[.、．]\s*([\s\S]*?)(?=\s+[A-Ha-h]\s*[.、．]|$)/g)
  ];
  return matches.length >= 2
    ? matches.map((match) => `${match[1].toUpperCase()}. ${match[2].trim()}`)
    : [value.trim()];
}

function scoreText(score: number | null): string {
  return score === null ? "尚无得分" : `得分 ${Math.round(score * 100)}%`;
}

function summaryText(detail: StageAttemptDetail): string {
  const weakChapters = detail.weak_chapters?.length === 1
    ? ` · 薄弱章节：${detail.weak_chapters[0]}`
    : "";
  return `${detail.question_count} 题 · ${scoreText(detail.score)}${weakChapters}`;
}

async function refreshAttempt(): Promise<void> {
  const current = ++refreshGeneration;
  const currentCourseId = courseId.value;
  const currentSessionId = sessionId.value;
  const currentAttemptId = attemptId.value;
  if (!currentCourseId || !currentSessionId || !currentAttemptId) {
    loading.value = false;
    attempt.value = null;
    error.value = "缺少历史作答定位信息，请返回学习历史重新进入。";
    retryable.value = false;
    return;
  }
  loading.value = true;
  error.value = null;
  retryable.value = false;
  try {
    const loadedAttempt = await loadStageAttempt(
      props.accessToken,
      currentSessionId,
      currentAttemptId
    );
    if (current !== refreshGeneration) return;
    attempt.value = loadedAttempt;
  } catch (caught) {
    if (current !== refreshGeneration) return;
    const state = readableError(caught);
    attempt.value = null;
    error.value = state.message;
    retryable.value = state.canRetry;
  } finally {
    if (current === refreshGeneration) loading.value = false;
  }
}

onMounted(refreshAttempt);
watch(() => props.refreshKey, refreshAttempt);
watch([courseId, sessionId, attemptId], refreshAttempt);
onBeforeUnmount(() => {
  refreshGeneration += 1;
});
</script>

<template>
  <section class="learning-page" aria-labelledby="historical-attempt-title">
    <nav class="learning-breadcrumb" aria-label="学习位置">
      <RouterLink to="/learn">学习首页</RouterLink>
      <span aria-hidden="true">/</span>
      <RouterLink v-if="courseId" :to="`/learn/history?courseId=${encodeURIComponent(courseId)}`">
        学习历史
      </RouterLink>
      <span v-else>学习历史</span>
      <span aria-hidden="true">/</span>
      <span>作答回放</span>
    </nav>

    <header class="learning-page-heading">
      <div>
        <h2 id="historical-attempt-title">历史作答回放</h2>
        <p>回看当时的题目、答案和结果，不影响学习记录。</p>
      </div>
      <button v-if="attemptId" type="button" :disabled="loading" @click="refreshAttempt">
        {{ loading ? "读取中…" : "刷新回放" }}
      </button>
    </header>

    <div v-if="error" class="learning-state learning-state-error" role="alert">
      <p>{{ error }}</p>
      <button
        v-if="retryable"
        type="button"
        data-action="retry-historical-attempt"
        :disabled="loading"
        @click="refreshAttempt"
      >
        重新读取
      </button>
      <RouterLink v-else class="learning-link" :to="`/learn/history?courseId=${encodeURIComponent(courseId)}`">
        返回学习历史
      </RouterLink>
    </div>

    <p v-else-if="loading && !attempt" class="learning-state" aria-live="polite">
      正在读取当时的正式作答…
    </p>

    <template v-else-if="attempt">
      <section class="learning-section" aria-labelledby="historical-attempt-summary-title">
        <div class="learning-section-heading">
          <p class="route-kicker">当时使用的内容</p>
          <h3 id="historical-attempt-summary-title">
            {{ attempt.content_version_is_current ? `当前版本 ${attempt.content_version_label}` : `历史版本 ${attempt.content_version_label}` }}
          </h3>
          <p>
            第 {{ attempt.attempt_number }} 次正式作答 ·
            {{ attempt.passed === true ? "已通过" : attempt.passed === false ? "未通过" : "尚未完成" }}
          </p>
          <p>{{ summaryText(attempt) }}</p>
          <TopicLines v-if="attempt.weak_chapters && attempt.weak_chapters.length>1" compact
            label="薄弱章节" :items="attempt.weak_chapters" />
        </div>
      </section>

      <section class="learning-section" aria-labelledby="historical-question-title">
        <div class="learning-section-heading">
          <p class="route-kicker">当时的题目与答案</p>
          <h3 id="historical-question-title">逐题回看</h3>
        </div>
        <div class="route-list">
          <details data-fold-section="historical-question"
            v-for="(question, index) in attempt.questions"
            :key="question.source_id"
            data-historical-question
            class="route-card record-stage-card"
          >
            <summary class="fold-summary"><h3><span class="route-index">{{ index + 1 }}</span> {{ question.prompt }} <span class="record-stage-status fold-count" :data-status="question.correct === true ? 'passed' : 'history'">{{ questionResultText(question) }}</span></h3></summary>

            <div>

              <ul v-if="optionsText(question.options).length" class="question-options">
                <li v-for="option in optionsText(question.options)" :key="option">{{ option }}</li>
              </ul>
              <p>你的答案：{{ responseText(question.response) }}</p>
            </div>
          </details>
        </div>
      </section>
    </template>
  </section>
</template>
