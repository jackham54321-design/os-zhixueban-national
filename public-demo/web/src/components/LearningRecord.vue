<script setup lang="ts">
import { reviewLabel, stageTopics, topicLabel } from "../learningLabels";
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { useRoute } from "vue-router";

import {
  ApiError,
  loadLearningRecord,
  loadLearningReviewSchedules,
  type LearningRecord,
  type LearningRecordStage,
  type LearningReviewScheduleList
} from "../api";
import LearningRecordCourseQaCard from "./LearningRecordCourseQaCard.vue";
import LearningRecordQaCard from "./LearningRecordQaCard.vue";
import { studioEnabled } from "../motionStudio";
import ChapterPulse from "./ChapterPulse.vue";
import TopicLines from "./TopicLines.vue";

const props = defineProps<{ accessToken: string; refreshKey: number }>();
const route = useRoute();

const record = ref<LearningRecord | null>(null);
const showChart = computed(() => studioEnabled && !!record.value?.chapters.length);
const questionScope = ref<"record" | "course">("record");
const dueReviews = ref<LearningReviewScheduleList["items"]>([]);
const currentDueReviews = computed(() =>
  dueReviews.value.filter(
    (item) => item.content_version_is_current && item.target_url
  )
);
const staleDueReviews = computed(() =>
  dueReviews.value.filter((item) => !item.content_version_is_current)
);
const loading = ref(false);
const error = ref<string | null>(null);
const reviewsUnavailable = ref(false);
const reviewsLoading = ref(false);
const retryable = ref(false);
let refreshGeneration = 0;
const courseId = computed(() => {
  const value = route.query.courseId;
  return typeof value === "string" ? value.trim() : "";
});

const stageStatusText: Record<LearningRecordStage["status"], string> = {
  not_started: "未开始",
  in_progress: "进行中",
  needs_remediation: "需要补弱",
  exhausted: "重测机会已用完",
  passed: "已通过"
};

function readableError(caught: unknown): {
  message: string;
  canRetry: boolean;
} {
  if (caught instanceof ApiError) {
    if (caught.status === 401) return { message: "登录状态已失效，请重新登录后继续。", canRetry: false };
    if (
      caught.status === 403 || [
        "course_scope_forbidden",
        "role_scope_required",
        "active_enrollment_required"
      ].includes(caught.code)
    ) {
      return {
        message: "你暂时没有这门课程的学习档案访问权限，请返回学习首页或联系课程负责人。",
        canRetry: false
      };
    }
    if (caught.code === "content_version_not_published") {
      return {
        message: "课程内容尚未发布，暂时不能查看学习档案。",
        canRetry: false
      };
    }
  }
  return {
    message: "暂时无法读取学习档案，请检查网络后重试。",
    canRetry: true
  };
}

function formatScore(score: number | null): string {
  return score === null ? "还没有得分" : `最近得分 ${Math.round(score * 100)}%`;
}

function transientReadFailure(caught: unknown) {
  return !(caught instanceof ApiError) || [0, 408, 429].includes(caught.status) || caught.status >= 500;
}

function clearUnavailableRecord(caught: unknown) {
  refreshGeneration++;
  const state = readableError(caught);
  record.value = null;
  dueReviews.value = [];
  error.value = state.message;
  retryable.value = state.canRetry;
  loading.value = reviewsLoading.value = reviewsUnavailable.value = false;
}

// The review calendar has its own retry path. Slow or offline reviews must not unmount the question forms.
async function refreshReviews() {
  const current = refreshGeneration;
  const id = courseId.value;
  reviewsLoading.value = true;
  try {
    const result = await loadLearningReviewSchedules(props.accessToken, id);
    if (current !== refreshGeneration) return;
    dueReviews.value = result.items.filter(item => item.course_id === id);
    reviewsUnavailable.value = false;
  } catch (caught) {
    if (current !== refreshGeneration) return;
    if (!transientReadFailure(caught)) return clearUnavailableRecord(caught);
    dueReviews.value = [];
    reviewsUnavailable.value = true;
  } finally {
    if (current === refreshGeneration) reviewsLoading.value = false;
  }
}

async function refreshRecord(): Promise<void> {
  const current = ++refreshGeneration;
  const currentCourseId = courseId.value;
  reviewsUnavailable.value = reviewsLoading.value = false;
  dueReviews.value = [];
  if (!currentCourseId) {
    loading.value = false;
    record.value = null;
    dueReviews.value = [];
    error.value = "缺少课程信息，请返回学习首页重新进入。";
    retryable.value = false;
    return;
  }
  loading.value = true;
  error.value = null;
  retryable.value = false;
  try {
    const request = loadLearningRecord(props.accessToken, currentCourseId);
    void refreshReviews();
    const loadedRecord = await request;
    if (current !== refreshGeneration) return;
    record.value = loadedRecord;
  } catch (caught) {
    if (current !== refreshGeneration) return;
    if (!record.value || !transientReadFailure(caught)) return clearUnavailableRecord(caught);
    error.value = "刷新失败，当前显示上次读取的学习档案。";
    retryable.value = true;
  } finally {
    if (current === refreshGeneration) loading.value = false;
  }
}

onMounted(refreshRecord);
watch(() => props.refreshKey, refreshRecord);
watch([courseId,()=>props.accessToken], () => {
  record.value=null;
  dueReviews.value=[];
  void refreshRecord();
});
onBeforeUnmount(() => {
  refreshGeneration += 1;
});
</script>

<template>
  <section class="learning-page" :data-course-id="courseId" :data-ui-version="record?.content_version_id" aria-labelledby="learning-record-title">
    <nav class="learning-breadcrumb" aria-label="学习位置">
      <RouterLink to="/learn">学习首页</RouterLink>
      <span aria-hidden="true">/</span>
      <span>学习档案</span>
      <RouterLink v-if="courseId" class="record-history-link" :to="{ path: '/learn/history', query: { courseId } }">历次作答 →</RouterLink>
    </nav>

    <header class="learning-page-heading">
      <div>
        <h2 id="learning-record-title">
          {{ record ? `${record.course_title}学习档案` : "学习档案" }}
        </h2>
      </div>
      <button
        v-if="courseId"
        type="button"
        :disabled="loading"
        @click="refreshRecord"
      >
        {{ loading ? "读取中…" : "刷新档案" }}
      </button>
    </header>

    <div v-if="error" class="learning-state learning-state-error" role="alert">
      <p>{{ error }}</p>
      <button
        v-if="retryable"
        type="button"
        data-action="retry-record"
        :disabled="loading"
        @click="refreshRecord"
      >
        重新读取
      </button>
      <RouterLink v-else class="learning-link" to="/learn">
        返回学习首页
      </RouterLink>
    </div>

    <p v-if="loading && !record" class="learning-state" aria-live="polite">
      正在读取正式学习记录…
    </p>

    <template v-else-if="record">
      <p v-if="reviewsLoading" role="status">正在读取复习计划…</p>
      <div v-else-if="reviewsUnavailable" role="alert" class="learning-state">
        复习计划暂时无法读取。
        <button type="button" @click="refreshReviews">重试读取复习计划</button>
      </div>
      <section v-if="record.next_action" class="continue-panel" data-record-next-action>
        <div><h3>{{ record.next_action.title }}</h3><p>{{ record.next_action.reason }}</p></div>
        <RouterLink :to="record.next_action.target_url" class="learning-link learning-link-primary">现在继续 →</RouterLink>
      </section>
      <ChapterPulse v-if="showChart" :record="record" :key="record.course_id+':'+record.content_version_id" />
      <details class="learning-section" aria-labelledby="record-summary-title" data-ui-key="record-summary">
        <summary class="fold-summary"><h3 id="record-summary-title">{{ showChart ? '正式作答统计' : '学习概览' }}</h3></summary>
        <article class="record-summary" data-summary-card>
          <div class="record-summary-grid">
            <p v-if="!showChart"><strong>{{ record.summary.stage_count }}</strong> 个阶段</p>
            <p v-if="!showChart">已通过 <strong>{{ record.summary.passed_stage_count }}</strong> 个</p>
            <p><strong>{{ record.summary.attempt_count }}</strong> 次正式尝试</p>
            <p>
              快速诊断 <strong>{{ record.summary.final_diagnosis_attempt_count }}</strong> 次
            </p>
            <p>
              按章刷题 <strong>{{ record.summary.chapter_practice_attempt_count }}</strong> 次
            </p>
            <p>
              <strong>{{ record.summary.evidenced_knowledge_point_count }}</strong>
              个知识点有正式作答
            </p>
            <p v-if="!showChart || !record.summary.open_wrong_question_count">
              <strong>{{ record.summary.open_wrong_question_count }}</strong>
              道未解决错题
            </p>
          </div>
          <small>内容版本 {{ record.content_version_label }}</small>
        </article>
      </details>

      <details data-fold-section="due-reviews-title"
        v-if="currentDueReviews.length || staleDueReviews.length"
        class="learning-section"
        aria-labelledby="due-reviews-title"
      >
        <summary class="fold-summary"><h3 id="due-reviews-title">该复习的知识点 <small class="fold-count">{{ currentDueReviews.length + staleDueReviews.length }} 项</small></h3></summary>
        <div class="learning-section-heading">

          <p>这些计划来自你已经答对过的正式作答，到期后才会出现。</p>
        </div>
        <div class="route-list">
          <RouterLink
            v-for="item in currentDueReviews"
            :key="item.target_url ?? item.knowledge_point_source_id"
            data-due-review
            class="route-card route-card-link record-action-card"
            :to="item.target_url ?? '/learn'"
          >
            <div>
              <h3>{{ reviewLabel(item.title) }}</h3>
              <p>复习间隔 {{ item.interval_days }} 天</p>
            </div>
            <span aria-hidden="true" class="route-card-arrow">进入 →</span>
          </RouterLink>
          <article
            v-for="item in staleDueReviews"
            :key="`${item.content_version_label}:${item.knowledge_point_source_id}`"
            class="route-card record-action-card"
            data-stale-due-review
          >
            <div>
              <p class="route-kicker">{{ item.content_version_label }}</p>
              <h3>{{ reviewLabel(item.title) }}</h3>
              <p>课程已更新，这项复习不再作为当前学习入口。</p>
            </div>
          </article>
        </div>
      </details>

      <details data-fold-section="chapter-records-title"
        v-if="!showChart && record.chapters.length"
        class="learning-section"
        aria-labelledby="chapter-records-title"
        data-chapter-records
      >
        <summary class="fold-summary"><h3 id="chapter-records-title">按章查看进度与薄弱项 <small class="fold-count">{{ record.chapters.length }} 章</small></h3></summary>
        <div class="learning-section-heading">
          <p class="route-kicker">章节学习画像</p>

        </div>
        <div class="route-list">
          <article
            v-for="chapter in record.chapters"
            :key="`${chapter.chapter_order}:${chapter.chapter}`"
            class="route-card record-stage-card"
            data-chapter-record
          >
            <span class="route-index">
              {{ String(chapter.chapter_order ?? "—").padStart(2, "0") }}
            </span>
            <div>
              <h3>{{ chapter.chapter }}</h3>
              <p>
                已形成证据 {{ chapter.evidenced_knowledge_point_count }} /
                {{ chapter.knowledge_point_count }} 个知识点 · 正式作答
                {{ chapter.attempt_count }} 次
              </p>
              <small>
                {{
                  chapter.average_mastery === null
                    ? "暂无掌握度证据"
                    : `平均掌握度 ${Math.round(chapter.average_mastery * 100)}%`
                }}
                · 薄弱点 {{ chapter.weak_point_count }} 个
                <template v-if="chapter.latest_score !== null">
                  · 最近得分 {{ Math.round(chapter.latest_score * 100) }}%
                </template>
              </small>
            </div>
          </article>
        </div>
      </details>

      <details data-fold-section="weak-points-title"
        v-if="record.weak_points.length"
        class="learning-section"
        aria-labelledby="weak-points-title"
        data-weak-points
      >
        <summary class="fold-summary"><h3 id="weak-points-title">优先补强这些知识点 <small class="fold-count">{{ record.weak_points.length }} 项</small></h3></summary>
        <div class="learning-section-heading">

          <p>按未解决错题次数排序，关联章节、难度和当前掌握度。</p>
        </div>
        <div class="route-list">
          <RouterLink
            v-for="point in record.weak_points"
            :key="point.knowledge_point_source_id"
            class="route-card route-card-link record-action-card"
            data-weak-point
            :to="point.target_url"
          >
            <div>
              <p class="route-kicker">
                {{ point.chapter }} · {{ point.difficulty ?? "未标难度" }}
              </p>
              <h3>{{ topicLabel(point.knowledge_point_name) }}</h3>
              <p>
                {{ point.open_wrong_question_count }} 道未解决错题 · 累计错误
                {{ point.total_error_count }} 次
                <template v-if="point.mastery !== null">
                  · 掌握度 {{ Math.round(point.mastery * 100) }}%
                </template>
              </p>
              <small>{{ point.recommendation }}</small>
            </div>
            <span aria-hidden="true" class="route-card-arrow">复习讲解 →</span>
          </RouterLink>
        </div>
      </details>

      <details v-if="record.lesson_practice?.length" class="learning-section lesson-evidence-section" data-fold-section="lesson-evidence" aria-labelledby="lesson-evidence-title">
        <summary class="fold-summary"><h3 id="lesson-evidence-title">我已经做到什么 <small class="fold-count">{{ record.lesson_practice.length }} 个知识点</small></h3></summary>
        <div class="route-list">
          <RouterLink v-for="item in record.lesson_practice" :key="`${item.path_type}:${item.knowledge_point_source_id}`" :to="item.target_url" class="route-card route-card-link">
            <div><h3>{{ topicLabel(item.title) }}</h3>
              <p v-if="item.path_type">{{ item.path_type === 'exam_408' ? '408 考研' : item.path_type === 'final_review' ? '期末复习' : '初学路线' }} · {{ item.content_version_label }}</p>
              <p>完成 {{ item.completed_count }} 个随堂练习</p>
              <p v-if="item.independent_transfer_count">未用页面提示答对 {{ item.independent_transfer_count }} 道新题</p>
              <p v-if="item.delayed_review_count">隔日复习通过 {{ item.delayed_review_count }} 道</p>
            </div><span class="route-card-arrow" aria-hidden="true">回看 →</span>
          </RouterLink>
        </div>
      </details>
      <details v-if="!studioEnabled || record.next_tasks.length" class="learning-section" aria-labelledby="record-actions-title">
        <summary class="fold-summary">
          <h3 id="record-actions-title">阶段学习建议</h3>
        </summary>
        <div v-if="record.next_tasks.length" class="route-list">
          <RouterLink
            v-for="(task, index) in record.next_tasks"
            :key="`${task.kind}:${task.target_url}`"
            data-next-task
            class="route-card route-card-link record-action-card"
            :to="task.target_url"
          >
            <span class="route-index">{{ String(index + 1).padStart(2, "0") }}</span>
            <div>
              <h3>{{ reviewLabel(task.title) }}</h3>
              <p>{{ task.reason }}</p>
            </div>
            <span aria-hidden="true" class="route-card-arrow">进入 →</span>
          </RouterLink>
        </div>
        <p v-else class="learning-state">
          当前没有新的下一步任务，请返回课程路线做整体回顾。
        </p>
      </details>

      <details v-if="!studioEnabled || record.stages.length" data-fold-section="stage-records-title" class="learning-section" aria-labelledby="stage-records-title">
        <summary class="fold-summary"><h3 id="stage-records-title">阶段记录 <small class="fold-count">{{ record.stages.length }} 项</small></h3></summary>
        <div v-if="record.stages.length" class="route-list">
          <article
            v-for="stage in record.stages"
            :key="stage.source_id"
            data-stage-record
            class="route-card record-stage-card"
          >
            <span class="route-index">
              {{ String(stage.stage_order).padStart(2, "0") }}
            </span>
            <div>
              <div class="record-stage-heading">
                <h3>{{ stage.chapter }}</h3>
                <span
                  data-stage-status
                  class="record-stage-status"
                  :data-status="stage.status"
                >
                  {{ stageStatusText[stage.status] }}
                </span>
              </div>
              <TopicLines v-if="stage.objective" class="route-topics" aria-label="阶段知识点" :items="stageTopics(stage.objective)" />
              <small>
                {{ stage.attempts_used }} 次正式尝试 · {{ formatScore(stage.latest_score) }}
              </small>
            </div>
          </article>
        </div>
        <p v-else class="learning-state">当前没有已发布的阶段记录。</p>
      </details>

      <div v-if="studioEnabled" class="question-scope" role="group" aria-label="选择提问范围">
        <button type="button" :aria-pressed="questionScope==='record'" @click="questionScope='record'">问学习进度</button>
        <button type="button" :aria-pressed="questionScope==='course'" @click="questionScope='course'">问课程知识</button>
      </div>
      <!-- Each form owns its draft and request. Changing the view must never forward a question. -->
      <LearningRecordQaCard
        v-show="!studioEnabled || questionScope==='record'"
        :access-token="props.accessToken"
        :course-id="courseId"
      />
      <LearningRecordCourseQaCard
        v-show="!studioEnabled || questionScope==='course'"
        :access-token="props.accessToken"
        :course-id="courseId"
      />
    </template>
  </section>
</template>

<style scoped>
.question-scope{display:flex;gap:4px;width:min(100%,330px);margin:26px 0 12px;background:#eeeee8;border-radius:15px;padding:4px}
.system-fusion .question-scope button{flex:1;padding:6px;min-height:44px;border:none;background:transparent;color:#535569;font:600 15px/1.5 var(--ui-font);box-shadow:none;border-radius:12px}
.system-fusion .question-scope button[aria-pressed=true]{background:white;color:#2945bb;box-shadow:0 1px 5px #27283c16}
</style>
