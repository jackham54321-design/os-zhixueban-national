<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { useRoute } from "vue-router";
import TopicLines from "./TopicLines.vue";
import { studioEnabled } from "../motionStudio";
import { displayCourseTime } from "../courseTime";

import {
  ApiError,
  loadLearningHistory,
  loadLearningOverview,
  type LearningHistory,
  type LearningHistoryAttempt,
  type LearningOverview
} from "../api";
import type { StageTestLaunchStage } from "./stageTest";
import { finalScopeReviewPending } from "../finalReviewScope";

const props = defineProps<{ accessToken: string; refreshKey: number }>();
const emit = defineEmits<{
  startTest: [
    course: LearningOverview,
    stage: StageTestLaunchStage,
    mode?: "final_review" | "chapter_practice",
    chapterOrder?: number,
    questionCount?: number
  ];
}>();
const route = useRoute();

const history = ref<LearningHistory | null>(null);
const currentCourse = ref<LearningOverview | null>(null);
const loading = ref(false);
const error = ref<string | null>(null);
const retryable = ref(false);
let refreshGeneration = 0;
const courseId = computed(() => {
  const value = route.query.courseId;
  return typeof value === "string" ? value.trim() : "";
});
const inProgressAttempts = computed(
  () => history.value?.attempts.filter((attempt) => attempt.status === "in_progress") ?? []
);
const completedAttempts = computed(
  () => history.value?.attempts.filter((attempt) => attempt.status === "completed") ?? []
);

function readableError(caught: unknown): { message: string; canRetry: boolean } {
  if (
    caught instanceof ApiError &&
    ["course_scope_forbidden", "role_scope_required", "active_enrollment_required"].includes(
      caught.code
    )
  ) {
    return {
      message: "你暂时没有这门课程的历史记录访问权限，请返回学习首页或联系课程负责人。",
      canRetry: false
    };
  }
  return {
    message: "暂时无法读取历史记录，请检查网络后重试。",
    canRetry: true
  };
}

function outcomeText(attempt: LearningHistoryAttempt): string {
  if (attempt.passed === true) return "已通过";
  if (attempt.passed === false) return "未通过";
  return "尚未完成";
}

function scoreText(score: number | null): string {
  return score === null ? "尚无得分" : `得分 ${Math.round(score * 100)}%`;
}

function completedText(completedAt: string | null): string {
  if (!completedAt) return "仍在进行中";
  if (studioEnabled) return "完成于 " + displayCourseTime(completedAt);
  return `完成于 ${completedAt.replace("T", " ").replace("Z", "")}`;
}
function pathName(path:string){
  return path==="exam_408" ? "408 考研" : path==="final_review" ? "期末复习" : "初学路线";
}

function summaryText(attempt: LearningHistoryAttempt): string {
  const weakChapters = attempt.weak_chapters.length === 1
    ? ` · 薄弱章节：${attempt.weak_chapters[0]}`
    : "";
  return `${attempt.question_count} 题 · ${scoreText(attempt.score)}${weakChapters}`;
}

function chapterPracticeOrder(attempt: LearningHistoryAttempt): number | null {
  if (attempt.path_type !== "final_review") return null;
  const match = /^FINAL-REVIEW-CHAPTER-(\d+)$/.exec(attempt.stage_source_id);
  return match ? Number(match[1]) : null;
}

function canResumeChapterPractice(attempt: LearningHistoryAttempt): boolean {
  return (
    attempt.content_version_is_current &&
    currentCourse.value !== null &&
    !finalScopeReviewPending(currentCourse.value.course_id, currentCourse.value.content_version_id) &&
    chapterPracticeOrder(attempt) !== null
  );
}

function resumeChapterPractice(attempt: LearningHistoryAttempt): void {
  const chapterOrder = chapterPracticeOrder(attempt);
  if (!canResumeChapterPractice(attempt) || !currentCourse.value || chapterOrder === null) {
    return;
  }
  const stage: StageTestLaunchStage = {
    source_id: attempt.stage_source_id,
    stage_order: chapterOrder,
    chapter_order: chapterOrder,
    chapter: attempt.chapter,
    difficulty_level: "期末复习",
    objective: "继续未完成章节刷题",
    question_count: attempt.question_count,
    retest_opportunities: 0,
    attempts_used: 0,
    latest_passed: null,
    retests_remaining: 0,
    pathType: "final_review"
  };
  emit(
    "startTest",
    currentCourse.value,
    stage,
    "chapter_practice",
    chapterOrder,
    attempt.question_count
  );
}

async function refreshHistory(): Promise<void> {
  const current = ++refreshGeneration;
  const currentCourseId = courseId.value;
  if (!currentCourseId) {
    loading.value = false;
    history.value = null;
    currentCourse.value = null;
    error.value = "缺少课程信息，请返回学习首页重新进入。";
    retryable.value = false;
    return;
  }
  loading.value = true;
  error.value = null;
  retryable.value = false;
  try {
    const [loadedHistory, courses] = await Promise.all([
      loadLearningHistory(props.accessToken, currentCourseId),
      loadLearningOverview(props.accessToken)
    ]);
    if (current !== refreshGeneration) return;
    history.value = loadedHistory;
    currentCourse.value =
      courses.find((course) => course.course_id === currentCourseId) ?? null;
  } catch (caught) {
    if (current !== refreshGeneration) return;
    const state = readableError(caught);
    history.value = null;
    currentCourse.value = null;
    error.value = state.message;
    retryable.value = state.canRetry;
  } finally {
    if (current === refreshGeneration) loading.value = false;
  }
}

onMounted(refreshHistory);
watch(() => props.refreshKey, refreshHistory);
watch([courseId,()=>props.accessToken],()=>{
  history.value=null;currentCourse.value=null;
  void refreshHistory();
});
onBeforeUnmount(() => {
  refreshGeneration += 1;
});
</script>

<template>
  <section class="learning-page" :class="{ 'study-history':studioEnabled }" aria-labelledby="learning-history-title">
    <nav class="learning-breadcrumb" aria-label="学习位置">
      <RouterLink to="/learn">学习首页</RouterLink>
      <span aria-hidden="true">/</span>
      <span>学习历史</span>
    </nav>

    <header class="learning-page-heading">
      <div>
        <h2 id="learning-history-title">
          {{ history ? `${history.course_title}学习历史` : "学习历史" }}
        </h2>
        <p>正式作答按当时的课程版本保留。</p>
      </div>
      <button v-if="courseId" type="button" :disabled="loading" @click="refreshHistory">
        {{ loading ? "读取中…" : "刷新历史" }}
      </button>
    </header>

    <div v-if="error" class="learning-state learning-state-error" role="alert">
      <p>{{ error }}</p>
      <button
        v-if="retryable"
        type="button"
        data-action="retry-history"
        :disabled="loading"
        @click="refreshHistory"
      >
        重新读取
      </button>
      <RouterLink v-else class="learning-link" to="/learn">返回学习首页</RouterLink>
    </div>

    <p v-else-if="loading && !history" class="learning-state" aria-live="polite">
      正在读取正式学习历史…
    </p>

    <template v-else-if="history">
      <p v-if="studioEnabled && !history.attempts.length" class="learning-state">还没有正式作答记录。</p>
      <section v-else-if="studioEnabled" class="history-snapshot" aria-label="作答概览">
        <div class="pending"><b>{{inProgressAttempts.length}}</b> 进行中</div>
        <div class="finished"><b>{{completedAttempts.length}}</b> 已完成</div>
        <div class="passed"><b>{{completedAttempts.filter(item=>item.passed===true).length}}</b> 已通过</div>
      </section>
      <section class="learning-section" aria-labelledby="history-version-title">
        <div class="learning-section-heading">
          <p class="route-kicker">课程当前版本</p>
          <h3 id="history-version-title" data-history-current-version>
            {{ history.current_content_version_label || '新版内容正在审核' }}
          </h3>
          <p v-if="history.attempts.some(item => !item.content_version_is_current)">历史版本保留原得分和结果。</p>
        </div>
      </section>

      <section v-if="!studioEnabled || inProgressAttempts.length" class="learning-section" aria-labelledby="active-attempts-title" data-active-attempts>
        <div class="learning-section-heading">
          <h3 id="active-attempts-title">继续未完成的试卷</h3>
        </div>
        <div v-if="inProgressAttempts.length" class="route-list">
          <article
            v-for="attempt in inProgressAttempts"
            :key="attempt.detail_url"
            data-history-attempt
            class="route-card record-stage-card"
          >
            <span class="route-index">{{ attempt.attempt_number }}</span>
            <div>
              <h3>{{ attempt.chapter }}</h3>
              <p>
                {{ pathName(attempt.path_type) }} ·
                {{ attempt.content_version_is_current ? "当前版本" : `历史版本 ${attempt.content_version_label}` }} ·
                {{ outcomeText(attempt) }}
              </p>
              <small>{{ summaryText(attempt) }} · {{ completedText(attempt.completed_at) }}</small>
              <TopicLines v-if="attempt.weak_chapters.length>1" compact label="薄弱章节" :items="attempt.weak_chapters" />
              <button
                v-if="canResumeChapterPractice(attempt)"
                type="button"
                data-action="resume-history-attempt"
                @click="resumeChapterPractice(attempt)"
              >
                继续本次作答
              </button>
              <template v-else-if="currentCourse && attempt.path_type === 'final_review' && finalScopeReviewPending(currentCourse.course_id, currentCourse.content_version_id)">
                <p>旧期末题库正在按本校范围核对；本次记录仍保留。</p>
                <RouterLink :to="attempt.detail_url" data-action="view-history-attempt">查看原作答记录</RouterLink>
                <RouterLink :to="{path:'/learn/final',query:{courseId:currentCourse.course_id}}">进入本校期末复习</RouterLink>
              </template>
              <template v-else-if="attempt.path_type === 'beginner' && !attempt.content_version_is_current">
                <p>此为历史版本作答，仅支持只读回看，不能继续作答。</p>
                <RouterLink :to="attempt.detail_url" data-action="view-history-attempt">查看原作答记录</RouterLink>
              </template>
              <span
                v-else-if="chapterPracticeOrder(attempt) !== null && !attempt.content_version_is_current"
              >
                课程已更新，请从最新期末复习重新开始
              </span>
              <span v-else>请从对应学习路线继续本次作答。</span>
            </div>
          </article>
        </div>
        <p v-else class="learning-state">当前没有进行中的正式作答。</p>
      </section>

      <details v-if="!studioEnabled || completedAttempts.length" data-fold-section="history-attempts-title" class="learning-section" aria-labelledby="history-attempts-title" data-completed-attempts
        :open="studioEnabled && !inProgressAttempts.length && !!completedAttempts.length">
        <summary class="fold-summary"><h3 id="history-attempts-title">已完成的正式记录 <small v-if="!studioEnabled" class="fold-count">{{ completedAttempts.length }} 次</small></h3></summary>
        <div v-if="completedAttempts.length" class="route-list">
          <article
            v-for="attempt in completedAttempts"
            :key="attempt.detail_url"
            data-history-attempt
            class="route-card record-stage-card"
          >
            <span class="route-index">{{ attempt.attempt_number }}</span>
            <div>
              <div class="record-stage-heading">
                <h3>{{ attempt.chapter }}</h3>
                <span class="record-stage-status" :data-status="attempt.passed === true ? 'passed' : 'history'">
                  {{ outcomeText(attempt) }}
                </span>
              </div>
              <p>
                {{ pathName(attempt.path_type) }} ·
                {{ attempt.content_version_is_current ? "当前版本" : `历史版本 ${attempt.content_version_label}` }} ·
                {{ summaryText(attempt) }}
              </p>
              <TopicLines v-if="attempt.weak_chapters.length>1" compact label="薄弱章节" :items="attempt.weak_chapters" />
              <small>{{ completedText(attempt.completed_at) }}</small>
              <RouterLink data-action="view-history-attempt" class="learning-link" :to="attempt.detail_url">
                查看本次作答
              </RouterLink>
            </div>
          </article>
        </div>
        <p v-else class="learning-state">当前还没有已完成的正式作答记录。</p>
      </details>
    </template>
  </section>
</template>
