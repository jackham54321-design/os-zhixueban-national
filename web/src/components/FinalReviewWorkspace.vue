<script setup lang="ts">
import { stageTopics } from "../learningLabels";
import TopicLines from "./TopicLines.vue";
import finalReviewProblems from "../data/finalReviewProblems.json";
import SchoolFinalHome from "./SchoolFinalHome.vue";
import { schoolFinalRoutesEnabled } from "../schoolFinalRelease";
import { finalScopeReviewPending, networkFinalProblemSlugs } from "../finalReviewScope";
import { computed, onMounted, ref, watch } from "vue";
import { useRoute } from "vue-router";
import LearningAccessNotice from "./LearningAccessNotice.vue";
import { learningAccessMode, learningWritesAllowed } from "./learningAccess";

import {
  ApiError,
  loadFinalReview,
  loadLearningOverview,
  type FinalReview,
  type FinalReviewAction,
  type FinalReviewAnchor,
  type LearningOverview,
  type LearningStageOverview
} from "../api";

const props = defineProps<{ accessToken: string; refreshKey: number }>();
const emit = defineEmits<{
  startTest: [
    course: LearningOverview,
    stage: LearningStageOverview,
    mode?: "final_review" | "chapter_practice",
    chapterOrder?: number,
    questionCount?: number,
    startNew?: boolean
  ];
}>();
const route = useRoute();
const localSampleAvailable = schoolFinalRoutesEnabled;
const localProblems = schoolFinalRoutesEnabled
  ? finalReviewProblems.pages as Array<{ slug: string; title: string }>
  : [];
const teacherProblems = localProblems.filter(problem => !networkFinalProblemSlugs.has(problem.slug));

const review = ref<FinalReview | null>(null);
const currentCourse = ref<LearningOverview | null>(null);
const loading = ref(false);
const error = ref<string | null>(null);
const underReview = ref(false);
const canWrite = computed(() => learningWritesAllowed(currentCourse.value) && !localScopePending.value);
let loadGeneration = 0;
const retryable = ref(false);
const practiceCounts = ref<Record<number, number>>({});
const isFullCourseReview = computed(
  () =>
    review.value?.algorithm_version === "final-review-v2" ||
    review.value?.algorithm_version === "final-review-v3"
);
const isV3Review = computed(
  () => review.value?.algorithm_version === "final-review-v3"
);
const diagnosticQuestionCount = computed(() =>
  isV3Review.value
    ? review.value?.diagnostic_question_count ?? 0
    : (review.value?.diagnosis.required_stage_count ?? 0) * 3
);
const awaitingTeacherReview = computed(
  () => review.value?.diagnosis.status === "awaiting_review"
);
const v3DiagnosticAction = computed(() =>
  review.value?.actions.find(isDiagnosticAction) ?? null
);
const visibleActions = computed(() =>
  (review.value?.actions ?? []).filter(
    (action) => !isV3Review.value || !isDiagnosticAction(action)
  )
);
const courseId = computed(() => {
  const value = route.query.courseId;
  return typeof value === "string" ? value.trim() : "";
});
const localScopePending = computed(() => finalScopeReviewPending(courseId.value, currentCourse.value?.content_version_id));

function chapterReviewUrl(chapterOrder: number): string {
  const stage = currentCourse.value?.stages.find((item) => item.chapter_order === chapterOrder);
  return stage
    ? `/learn/stages/${encodeURIComponent(stage.source_id)}?courseId=${encodeURIComponent(courseId.value)}&pathType=final_review`
    : `/learn/beginner?courseId=${encodeURIComponent(courseId.value)}`;
}

const anchorStatusText: Record<FinalReviewAnchor["status"], string> = {
  not_started: "尚未诊断",
  in_progress: "诊断进行中",
  needs_remediation: "诊断完成，需要补弱",
  exhausted: "诊断完成，只能继续复习",
  passed: "诊断完成，已通过"
};

function readableError(caught: unknown): {
  message: string;
  canRetry: boolean;
} {
  if (caught instanceof ApiError) {
    if (
      [
        "course_scope_forbidden",
        "role_scope_required",
        "active_enrollment_required"
      ].includes(caught.code)
    ) {
      return {
        message: "你暂时没有这门课程的期末复习权限，请返回学习首页。",
        canRetry: false
      };
    }
    if (caught.code === "school_final_legacy_pool_isolated") {
      return {
        message: "旧期末题库已隔离，暂不能用于新的练习。已有作答记录仍可查看。",
        canRetry: false
      };
    }
    if (caught.code === "content_version_not_published") {
      return {
        message: "课程内容尚未发布，暂时不能开始期末复习。",
        canRetry: false
      };
    }
    if (caught.code === "final_review_diagnosis_scope_incomplete") {
      return {
        message: "期末诊断范围尚未准备完整，系统没有开放半成品期末路径。",
        canRetry: false
      };
    }
  }
  if (caught instanceof Error && caught.message === "final_review_unavailable") {
    return {
      message: "当前课程尚未开放期末复习路径，请返回学习首页。",
      canRetry: false
    };
  }
  return {
    message: "暂时无法读取期末复习计划，请检查网络后重试。",
    canRetry: true
  };
}

function isDiagnosticAction(action: FinalReviewAction): boolean {
  return ["start_diagnosis", "resume_diagnosis"].includes(action.kind);
}

function openDiagnosisFromAnchor(): void {
  const action = review.value?.actions.find(isDiagnosticAction);
  if (!action) return;
  startDiagnostic(action);
}

function practiceCountError(
  chapter: FinalReview["practice_chapters"][number]
): string | null {
  const questionCount = practiceCounts.value[chapter.chapter_order];
  if (!Number.isFinite(questionCount) || !Number.isInteger(questionCount)) {
    return "题量必须是整数。";
  }
  if (
    questionCount < chapter.minimum_question_count ||
    questionCount > chapter.available_question_count
  ) {
    return `题量必须在 ${chapter.minimum_question_count} 到 ${chapter.available_question_count} 道之间。`;
  }
  return null;
}

function startChapterPractice(chapterOrder: number): void {
  if (!canWrite.value || loading.value) return;
  const course = currentCourse.value;
  const chapter = review.value?.practice_chapters.find(
    (item) => item.chapter_order === chapterOrder
  );
  if (!course || !chapter?.available) return;
  const questionCount = practiceCounts.value[chapterOrder];
  if (practiceCountError(chapter) !== null) {
    return;
  }
  const stage: LearningStageOverview = {
    source_id: `FINAL-REVIEW-CHAPTER-${chapterOrder}`,
    stage_order: chapterOrder,
    chapter_order: chapterOrder,
    chapter: `${chapter.chapter}章节刷题`,
    difficulty_level: "全难度",
    objective: `通过 ${questionCount} 道题暴露${chapter.chapter}的薄弱点`,
    question_count: questionCount,
    retest_opportunities: 0,
    attempts_used: 0,
    latest_passed: null,
    retests_remaining: 0
  };
  emit(
    "startTest",
    course,
    stage,
    "chapter_practice",
    chapterOrder,
    questionCount,
    true
  );
}

function startFullCourseDiagnostic(reason: string): void {
  if (!currentCourse.value || !canWrite.value || loading.value) return;
  const stage: LearningStageOverview = {
    source_id: "FINAL-REVIEW",
    stage_order: 0,
    chapter_order: null,
    chapter: "全课程期末诊断",
    difficulty_level: "综合",
    objective: reason,
    question_count: diagnosticQuestionCount.value,
    retest_opportunities: 0,
    attempts_used: 0,
    latest_passed: null,
    retests_remaining: 0
  };
  emit("startTest", currentCourse.value, stage, "final_review");
}

function openV3Diagnostic(): void {
  if (v3DiagnosticAction.value) {
    startDiagnostic(v3DiagnosticAction.value);
    return;
  }
  if (awaitingTeacherReview.value) {
    startFullCourseDiagnostic("查看待复核答卷");
  }
}

function startDiagnostic(action: FinalReviewAction): void {
  if (!currentCourse.value || !action.stage_source_id || !canWrite.value || loading.value) return;
  if (
    (review.value?.algorithm_version === "final-review-v2" ||
      review.value?.algorithm_version === "final-review-v3") &&
    action.stage_source_id === "FINAL-REVIEW"
  ) {
    startFullCourseDiagnostic(action.reason);
    return;
  }
  const stage = currentCourse.value.stages.find(
    (candidate) => candidate.source_id === action.stage_source_id
  );
  if (!stage) {
    error.value = "诊断阶段与当前课程不一致，系统已停止启动测试。";
    retryable.value = true;
    return;
  }
  emit("startTest", currentCourse.value, stage);
}

async function refreshReview(): Promise<void> {
  const generation = ++loadGeneration;
  underReview.value = false;
  if (!courseId.value) {
    review.value = null;
    currentCourse.value = null;
    error.value = "缺少课程信息，请返回学习首页重新进入。";
    retryable.value = false;
    return;
  }

  loading.value = true;
  error.value = null;
  retryable.value = false;
  try {
    const [initialReview, overview] = await Promise.all([
      finalScopeReviewPending(courseId.value) ? Promise.resolve(null) : loadFinalReview(props.accessToken, courseId.value),
      loadLearningOverview(props.accessToken)
    ]);
    if (generation !== loadGeneration) return;
    const course = overview.find(
      (candidate) => candidate.course_id === courseId.value
    );
    if (course && learningAccessMode(course) === "content_under_review") {
      underReview.value = true;
      review.value = null;
      currentCourse.value = null;
      return;
    }
    if (!course?.available_paths.includes("final_review")) {
      throw new Error("final_review_unavailable");
    }
    currentCourse.value = course;
    if (finalScopeReviewPending(courseId.value, course.content_version_id)) {
      review.value = null;
      return;
    }
    const loadedReview = initialReview ?? await loadFinalReview(props.accessToken, courseId.value);
    if (generation !== loadGeneration) return;
    review.value = loadedReview;
    practiceCounts.value = Object.fromEntries(
      loadedReview.practice_chapters.map((chapter) => [
        chapter.chapter_order,
        Math.min(chapter.available_question_count, chapter.minimum_question_count)
      ])
    );
    currentCourse.value = course;
  } catch (caught) {
    if (generation !== loadGeneration) return;
    underReview.value = caught instanceof ApiError && caught.code === "content_under_review";
    const state = readableError(caught);
    review.value = null;
    currentCourse.value = null;
    error.value = underReview.value ? null : state.message;
    retryable.value = state.canRetry;
  } finally {
    if (generation === loadGeneration) loading.value = false;
  }
}

onMounted(refreshReview);
watch(() => props.refreshKey, refreshReview);
watch(courseId, refreshReview);
</script>

<template>
  <section class="learning-page" aria-labelledby="final-review-title">
    <nav class="learning-breadcrumb" aria-label="学习位置">
      <RouterLink to="/learn">学习首页</RouterLink>
      <span aria-hidden="true">/</span>
      <span aria-current="page">期末复习</span>
    </nav>

    <header class="learning-page-heading">
      <div>
        <h2 id="final-review-title">期末复习</h2>
        <p v-if="localScopePending">先学老师布置的必会题，尽快拿到基础分；再用本校范围内的变式冲高分。</p>
        <p v-else-if="isV3Review">
          用八章综合诊断定位薄弱点，再按章练习。
        </p>
        <p v-else-if="isFullCourseReview">
          用八章短诊断定位薄弱点，再按章练习。
        </p>
        <p v-else>先完成两章代表阶段诊断，再安排复习。</p>
      </div>
      <button
        v-if="courseId"
        type="button"
        :disabled="loading"
        @click="refreshReview"
      >
        {{ loading ? "读取中…" : "刷新计划" }}
      </button>
    </header>

    <LearningAccessNotice v-if="underReview" mode="content_under_review" :course-id="courseId" />
    <LearningAccessNotice v-else-if="currentCourse && !loading" :mode="learningAccessMode(currentCourse)" />
    <div v-if="error" class="learning-state learning-state-error" role="alert">
      <p>{{ error }}</p>
      <button
        v-if="retryable"
        type="button"
        data-action="retry-final-review"
        :disabled="loading"
        @click="refreshReview"
      >
        重新读取
      </button>
      <RouterLink v-else class="learning-link" to="/learn">
        返回学习首页
      </RouterLink>
    </div>

    <p v-else-if="loading && !review" class="learning-state" aria-live="polite">
      正在读取正式诊断记录…
    </p>

    <template v-else-if="review || (currentCourse && localScopePending)">
      <SchoolFinalHome v-if="localScopePending && localSampleAvailable" :course-id="courseId" />
      <p v-else-if="localScopePending" role="status">期末复习暂时不可用，已保存作答继续保留。初学者与408路线可继续使用。</p>
      <section v-if="localSampleAvailable && !localScopePending" class="learning-section worked-problems" aria-labelledby="school-worked-problems-title">
        <h3 id="school-worked-problems-title">老师布置的大题练习</h3>
        <p>先按原题掌握识题方法、答题步骤和易错点。题库标注分值不等于本次考试分值。</p>
        <RouterLink class="route-card route-card-link" :to="{ path: '/learn/final/sample', query: { courseId } }">
          <strong>四进程搬砖流水线</strong><span>进入 →</span>
        </RouterLink>
        <RouterLink v-for="problem in teacherProblems" :key="problem.slug" class="route-card route-card-link"
          :to="{ path: `/learn/final/problems/${problem.slug}`, query: { courseId } }">
          <strong>{{ problem.title }}</strong><span>进入 →</span>
        </RouterLink>
      </section>
      <template v-if="!localScopePending && review">
      <section
        class="learning-section final-mode-panel final-mode-card"
        data-final-mode="diagnostic"
        data-final-mode-card
        aria-labelledby="diagnosis-progress-title"
      >
        <div class="learning-section-heading">
          <p class="route-kicker">先诊断</p>
          <h3 id="diagnosis-progress-title">
            {{ isFullCourseReview ? "全课程综合诊断" : "两章诊断覆盖" }}
          </h3>
          <p v-if="isV3Review">
            {{ diagnosticQuestionCount }} 题 · 约 {{ review.estimated_minutes }} 分钟 · 覆盖八章
          </p>
          <p v-if="awaitingTeacherReview" class="final-review-waiting" role="status">
            有答案正在等待教师复核；复核完成前不会生成正式复习行动。
          </p>
          <p data-diagnosis-progress>
            已完成 {{ review.diagnosis.completed_stage_count }} /
            {{ review.diagnosis.required_stage_count }}
            {{ isFullCourseReview ? "个章节" : "个代表阶段" }}
          </p>
        </div>
        <div class="route-list">
          <template v-if="isV3Review">
            <button
              v-if="v3DiagnosticAction || awaitingTeacherReview"
              type="button"
              class="route-card route-card-link final-action-card"
              data-v3-diagnostic-control
              :disabled="!canWrite || loading"
              @click="openV3Diagnostic"
            >
              <span class="route-index">01</span>
              <span class="final-action-copy">
                <strong>{{ awaitingTeacherReview ? "查看待复核答卷" : v3DiagnosticAction?.title }}</strong>
                <span>{{ awaitingTeacherReview ? "已提交的答案会在教师复核完成后更新正式复习计划。" : v3DiagnosticAction?.reason }}</span>
              </span>
              <span aria-hidden="true" class="route-card-arrow">进入 →</span>
            </button>
            <details data-fold-section="diagnostic-coverage">
              <summary class="fold-summary"><strong>诊断覆盖 <small class="fold-count">{{ review.anchors.length }} 章</small></strong></summary>
            <ol
              class="final-review-coverage"
              data-v3-diagnosis-coverage
              aria-label="八章诊断覆盖"
            >
              <li
                v-for="(anchor, index) in review.anchors"
                :key="anchor.stage_source_id"
                class="final-review-coverage-item"
                data-v3-diagnosis-coverage-item
              >
                <span class="final-review-coverage-index">
                  {{ String(index + 1).padStart(2, "0") }}
                </span>
                <strong>{{ anchor.chapter }}</strong>
                <small>{{ anchorStatusText[anchor.status] }}</small>
              </li>
            </ol>
            </details>
          </template>
          <button
            v-for="anchor in isV3Review ? [] : review.anchors"
            :key="anchor.stage_source_id"
            type="button"
            data-diagnosis-anchor
            :disabled="!canWrite || loading"
            class="route-card record-stage-card diagnosis-anchor-action"
            :aria-label="`开始诊断：${anchor.chapter}`"
            @click="openDiagnosisFromAnchor"
            @keydown.enter.prevent="openDiagnosisFromAnchor"
            @keydown.space.prevent="openDiagnosisFromAnchor"
          >
            <span class="route-index">{{ String(anchor.stage_order).padStart(2, "0") }}</span>
            <div>
              <h3>{{ anchor.chapter }}</h3>
              <TopicLines class="route-topics" :items="stageTopics(anchor.objective)" />
              <small>{{ anchorStatusText[anchor.status] }}</small>
            </div>
          </button>
        </div>
      </section>

      <details data-fold-section="chapter-practice-title"
        class="learning-section final-mode-panel final-mode-card"
        data-final-mode="chapter-practice"
        data-final-mode-card
        aria-labelledby="chapter-practice-title"
      >
        <summary class="fold-summary"><h3 id="chapter-practice-title">选择章节和题量 <small class="fold-count">{{ review.practice_chapters.length }} 章</small></h3></summary>
        <div class="learning-section-heading">
          <p class="route-kicker">按章刷题</p>

          <p v-if="isV3Review">
            至少 20 题，最多为本章库存；覆盖基础、核心、挑战三档。
          </p>
          <p v-else>至少 20 题，最多为本章库存；覆盖基础、核心、进阶三档。</p>
        </div>
        <div class="route-list">
          <article
            v-for="chapter in review.practice_chapters"
            :key="chapter.chapter_order"
            class="route-card chapter-practice-card"
            data-chapter-practice
          >
            <span class="route-index">{{ String(chapter.chapter_order).padStart(2, "0") }}</span>
            <div>
              <h3>{{ chapter.chapter }}</h3>
              <p v-if="isV3Review">
                可用 {{ chapter.available_question_count }} 题 · 基础档
                {{ chapter.review_band_counts?.foundation ?? 0 }} · 核心档
                {{ chapter.review_band_counts?.core ?? 0 }} · 挑战档
                {{ chapter.review_band_counts?.challenge ?? 0 }}
              </p>
              <p v-else>
                可用 {{ chapter.available_question_count }} 题 · 基础
                {{ chapter.difficulty_counts?.['基础'] ?? 0 }} · 核心
                {{ chapter.difficulty_counts?.['核心'] ?? 0 }} · 进阶
                {{ chapter.difficulty_counts?.['进阶'] ?? 0 }}
              </p>
              <label v-if="chapter.available">
                本次题量
                <input
                  v-model.number="practiceCounts[chapter.chapter_order]"
                  :disabled="!canWrite || loading"
                  type="number"
                  :min="chapter.minimum_question_count"
                  :max="chapter.available_question_count"
                  step="1"
                  :aria-label="`${chapter.chapter}题量`"
                />
                <small
                  v-if="practiceCountError(chapter)"
                  :data-practice-count-error="chapter.chapter_order"
                  role="alert"
                >
                  {{ practiceCountError(chapter) }}
                </small>
              </label>
              <small v-else>该章当前不满足最低题量或三难度覆盖，暂不开放。</small>
              <RouterLink
                v-if="!canWrite"
                class="learning-link"
                :to="chapterReviewUrl(chapter.chapter_order)"
              >
                查看本章讲解与配套内容
              </RouterLink>
            </div>
            <button
              type="button"
              :disabled="!canWrite || loading || !chapter.available || practiceCountError(chapter) !== null"
              :aria-disabled="!canWrite || loading || !chapter.available || practiceCountError(chapter) !== null"
              :data-chapter-order="chapter.chapter_order"
              @click="startChapterPractice(chapter.chapter_order)"
            >
              开始刷题
            </button>
          </article>
        </div>
      </details>

      <section
        v-if="!awaitingTeacherReview && visibleActions.length"
        class="learning-section"
        aria-labelledby="final-actions-title"
      >
        <div class="learning-section-heading">
          <h3 id="final-actions-title">优先复习</h3>
          <p>按正式学习记录排序。</p>
        </div>
        <div class="route-list">
          <template
            v-for="(action, index) in visibleActions"
            :key="`${action.kind}:${action.target_url}`"
          >
            <button
              v-if="isDiagnosticAction(action)"
              type="button"
              data-final-action
              :disabled="!canWrite || loading"
              :data-action-kind="action.kind"
              class="route-card route-card-link final-action-card"
              @click="startDiagnostic(action)"
            >
              <span class="route-index">{{ String(index + 1).padStart(2, "0") }}</span>
              <span class="final-action-copy">
                <strong>{{ action.title }}</strong>
                <span>{{ action.reason }}</span>
              </span>
              <span aria-hidden="true" class="route-card-arrow">开始 →</span>
            </button>
            <RouterLink
              v-else
              data-final-action
              :data-action-kind="action.kind"
              class="route-card route-card-link final-action-card"
              :to="action.target_url"
            >
              <span class="route-index">{{ String(index + 1).padStart(2, "0") }}</span>
              <span class="final-action-copy">
                <strong>{{ action.title }}</strong>
                <span>{{ action.reason }}</span>
              </span>
              <span aria-hidden="true" class="route-card-arrow">进入 →</span>
            </RouterLink>
          </template>
        </div>
        <small>内容版本 {{ review.content_version_label }}</small>
      </section>
      </template>
    </template>
  </section>
</template>
