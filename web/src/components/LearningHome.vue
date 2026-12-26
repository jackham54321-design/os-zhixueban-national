<script setup lang="ts">
import { reviewLabel, topicLabel } from "../learningLabels";
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { learningDemos } from "../learningDemos";
import LearningAccessNotice from "./LearningAccessNotice.vue";
import AgentHomeHub from "./AgentHomeHub.vue";
import CourseCharacter from "./CourseCharacter.vue";
import { studioEnabled, useMotionMode } from "../motionStudio";
import { defineAsyncComponent } from "vue";
const mode = useMotionMode();
import ChipPal from "./ChipPal.vue";
import CourseAtlas, { atlasChapters } from "./CourseAtlas.vue";
import DailyCoach from "./DailyCoach.vue";
const libraryEnabled=import.meta.env.VITE_COURSE_LIBRARY==="true";
const CourseLibrary=defineAsyncComponent(()=>import("./CourseLibrary.vue"));
import { useCourseAgentContext } from "../courseAgentContext";
import { useFreshLayout } from "../uiPreferences";
import { usePageHelp } from "../pageHelp";
import { learningAccessMode, learningWritesAllowed } from "./learningAccess";
import {
  ApiError,
  loadLearningOverview,
  loadLearningReviewSchedules,
  loadStudentRecheckAssignments,
  type LearningOverview,
  type LearningReviewScheduleItem,
  type StudentRecheckAssignment
} from "../api";

const props = defineProps<{ accessToken: string; refreshKey: number }>();
const route = useRoute();
const router = useRouter();

const overview = ref<LearningOverview[]>([]);
const freshLayout = useFreshLayout();
const readingGuide = [
  { title:"知识提要", text:"梳理核心概念，方便快速复习。" },
  { title:"讲透一点", text:"通过场景、例子和推演理解原理。" },
  { title:"随堂检查", text:"用于自测和巩固，不计入正式成绩。已提交结果保存到账号。" }
];
const sharedHelp = usePageHelp(computed(() => overview.value.length ? readingGuide : []));
function hasCourseTabs(course: LearningOverview) {
  return studioEnabled && freshLayout && route.name === "learning-home" && route.query.courseId === course.course_id;
}
const atlasCourses = computed(() => new Set(overview.value.filter(course =>
  studioEnabled && freshLayout && course.available_paths.includes("beginner") && atlasChapters(course).length
)));
const primaryAction = computed(() => {
  const priorities = { resume: 0, review: 1, remediate: 2, continue: 3, next: 4, start_first: 5 };
  const selected = overview.value.find(course => course.course_id === route.query.courseId);
  return (selected ? [selected] : overview.value).flatMap(course => learningWritesAllowed(course) && course.next_action ? [course.next_action] : [])
    .sort((a, b) => priorities[a.kind] - priorities[b.kind])[0];
});
const primaryCourse = computed(() => primaryAction.value
  ? overview.value.find(c => c.next_action === primaryAction.value) : undefined);
const agentCourse = computed(() => {
  if (route.name !== "learning-home") return;
  const course = overview.value.find(c => c.course_id === route.query.courseId)
    ?? primaryCourse.value ?? overview.value.find(learningWritesAllowed);
  return course?.available_paths.includes("beginner") ? course : undefined;
});
const hubCourse = computed(() => {
  const course = agentCourse.value;
  if (course && learningWritesAllowed(course) && learningAccessMode(course) !== "content_under_review"
    && learningAccessMode(course) !== "teacher_review_online") return course;
});
useCourseAgentContext(() => {
  const course = agentCourse.value;
  if (!course) return null;
  return {label: course.course_title, page: {
    course_id: course.course_id, path_type: "beginner", content_version_id: course.content_version_id
  }};
});
const activeChapter = computed(() => {
  const course = primaryCourse.value;
  const target = course?.continue_target;
  if (!freshLayout || primaryAction.value?.kind !== "continue" || !course ||
      target?.path_type !== "beginner" || target.url !== primaryAction.value.target_url) return;
  const stageId = target.stage_source_id;
  if (stageId) return course.chapters.find(chapter => chapter.stage_source_ids.includes(stageId));
});
const dueReviews = ref<LearningReviewScheduleItem[]>([]);
const currentDueReviews = computed(() =>
  dueReviews.value.filter(
    (item) => item.content_version_is_current && item.target_url
  )
);
const staleDueReviews = computed(() =>
  dueReviews.value.filter((item) => !item.content_version_is_current)
);
const rechecks = ref<StudentRecheckAssignment[]>([]);
// Only fold a lone reminder into the matching continuation. A multi-item queue stays together.
const continuationReview = computed(() => {
  const course = primaryCourse.value;
  const target = course?.continue_target;
  const item = currentDueReviews.value[0];
  if (!studioEnabled || !freshLayout || primaryAction.value?.kind !== "continue" ||
      currentDueReviews.value.length !== 1 || !item || !course || !target) return;
  if (course.course_id === item.course_id && course.content_version_label === item.content_version_label &&
      target.knowledge_point_source_id === item.knowledge_point_source_id &&
      target.url === item.target_url && primaryAction.value.target_url === item.target_url) return item;
});
// Only group the display. Completion of each requirement still comes from its own API.
const rechecksByReview = computed(() => {
  const matched = new Map<LearningReviewScheduleItem, StudentRecheckAssignment[]>();
  const others: StudentRecheckAssignment[] = [];
  for (const assignment of rechecks.value) {
    const review = currentDueReviews.value.find(item =>
      item.course_id === assignment.course_id && item.content_version_label === assignment.content_version_label
      && item.target_url === assignment.target_url);
    if (!review) others.push(assignment);
    else matched.set(review, [...(matched.get(review) ?? []), assignment]);
  }
  return { matched, others };
});
function beginnerProgress(course: LearningOverview) {
  const passed = course.stages.filter(stage => stage.latest_passed === true).length;
  const started = course.continue_target?.path_type === "beginner" ||
    course.stages.some(stage => stage.attempts_used > 0 || stage.latest_passed !== null);
  return `${started && !passed ? "已开始 · " : ""}已通过 ${passed} / ${course.stages.length} 个阶段`;
}
function dueLabel(date: string) {
  const d = new Date(date);
  return Number.isFinite(d.valueOf()) ? ` · ${d.getMonth() + 1}月${d.getDate()}日截止` : "";
}
const loading = ref(false);
const error = ref<string | null>(null);
const missingReminders = ref<string[]>([]);
let refreshGeneration = 0;

function errorText(caught: unknown): string {
  if (caught instanceof ApiError) {
    if (caught.status === 401) return "登录状态已失效，请重新登录后继续。";
    if (
      [
        "course_scope_forbidden",
        "role_scope_required",
        "active_enrollment_required"
      ].includes(caught.code)
    ) {
      return "你暂时没有这门课程的访问权限，请联系课程负责人。";
    }
    if (caught.code === "content_version_not_published") {
      return "课程内容尚未发布，暂时不能开始学习。";
    }
  }
  return "暂时无法读取学习路线，请检查网络后重试。";
}

async function refreshOverview(): Promise<void> {
  const current = ++refreshGeneration;
  const initialPath = route.fullPath;
  const accessToken = props.accessToken;
  loading.value = true;
  error.value = null;
  missingReminders.value = [];
  try {
    const [overviewResult, reviewsResult, rechecksResult] = await Promise.allSettled([
      loadLearningOverview(accessToken),
      loadLearningReviewSchedules(accessToken),
      loadStudentRecheckAssignments(accessToken)
    ]);
    if (current !== refreshGeneration || accessToken !== props.accessToken) return;
    if (overviewResult.status === "fulfilled") {
      overview.value = overviewResult.value;
      if (route.name === "learning-home" && route.fullPath === initialPath) {
        const selectedCourse = typeof route.query.courseId === "string" && route.query.courseId;
        const demo = learningDemos.find(item => item.slug === route.query.demo);
        const demoCourses = demo ? overview.value.filter(item =>
          (!selectedCourse || item.course_id === selectedCourse) &&
          item.stages.some(stage => stage.source_id === demo.stage)) : [];
        const course = demoCourses.length === 1 ? demoCourses[0] : undefined;
        if (demo && course) {
          await router.replace({ path: `/learn/points/${demo.point}`, query: { courseId: course.course_id, stageId: demo.stage } });
        } else if (!selectedCourse && overview.value.length === 1) {
          await router.replace({ path: route.path, query: { ...route.query, courseId: overview.value[0].course_id }, hash: route.hash });
        }
      }
    } else {
      overview.value = [];
      error.value = errorText(overviewResult.reason);
    }
    if (current !== refreshGeneration || accessToken !== props.accessToken) return;
    if (reviewsResult.status === "rejected") missingReminders.value.push("复习计划");
    if (rechecksResult.status === "rejected") missingReminders.value.push("老师布置的复习");
    dueReviews.value =
      reviewsResult.status === "fulfilled" ? reviewsResult.value.items : [];
    rechecks.value =
      rechecksResult.status === "fulfilled"
        ? rechecksResult.value.filter(
            (item) => item.status === "assigned" && item.target_url
          )
        : [];
  } finally {
    if (current === refreshGeneration) loading.value = false;
  }
}

onMounted(refreshOverview);
watch([() => props.refreshKey, () => props.accessToken], ([,token],[,previous]) => {
  if (token !== previous) {
    overview.value = [];
    dueReviews.value = [];
    rechecks.value = [];
  }
  void refreshOverview();
});
onBeforeUnmount(() => { refreshGeneration += 1; });
</script>

<template>
  <section class="learning-page learning-home" aria-labelledby="learning-home-title">
    <header class="learning-page-heading">
      <div>
        <p v-if="freshLayout">欢迎回来</p>
        <h2 id="learning-home-title">{{ freshLayout && primaryAction?.kind === 'continue' ? '从上次停下的地方继续' : '学习首页' }}</h2>
      </div>
      <button type="button" :disabled="loading" @click="refreshOverview">
        {{ loading ? "读取中…" : "刷新路线" }}
      </button>
    </header>

    <CourseLibrary v-if="libraryEnabled && primaryCourse && !error" :key="primaryCourse.course_id" :scope="primaryCourse.course_id" :token="props.accessToken" />
    <div v-if="error" class="learning-state learning-state-error" role="alert">
      <p>{{ error }}</p>
      <button
        type="button"
        data-action="retry-overview"
        :disabled="loading"
        @click="refreshOverview"
      >
        重新读取
      </button>
    </div>

    <p v-else-if="loading && overview.length === 0" class="learning-state">
      正在读取已发布课程和上次学习位置…
    </p>

    <p v-else-if="overview.length === 0" class="learning-state">
      当前没有可学习的已发布课程。内容就绪后会在这里出现。
    </p>

    <p v-if="missingReminders.length && overview.length" class="learning-state" role="status">
      {{ missingReminders.join("和") }}暂时无法读取。可以继续学习，稍后点“刷新路线”再次查看。
    </p>
    <AgentHomeHub v-if="hubCourse" :key="hubCourse.course_id" :course-id="hubCourse.course_id" />
    <section v-if="primaryAction" class="continue-panel" data-learning-next-action>
      <div class="continue-copy">
        <p v-if="activeChapter" class="route-kicker">初学路线 · 第 {{ activeChapter.chapter_order }} 章 {{ activeChapter.chapter }}</p>
        <p v-else class="route-kicker">{{ freshLayout && primaryCourse ? primaryCourse.course_title : '现在先做这一件' }}</p>
        <h3>{{ primaryAction.title }}</h3>
      </div>
      <p class="continue-description">
        {{ primaryAction.kind === 'next' ? topicLabel(primaryAction.reason) : primaryAction.reason }}
        <span v-if="continuationReview" class="continue-review">
          <strong>今天要复习</strong> · 间隔 {{ continuationReview.interval_days }} 天
          <span v-for="entry in rechecksByReview.matched.get(continuationReview)" :key="entry.due_at">
            老师布置{{ dueLabel(entry.due_at) }}，正式作答正确一次后完成。
          </span>
        </span>
      </p>
      <div v-if="freshLayout && studioEnabled" class="home-chip pal-space">
        <ChipPal :mode="mode" />
      </div>
      <span v-else-if="freshLayout" class="home-chip" aria-hidden="true"></span>
      <CourseCharacter v-else class="continue-character" />
      <div v-if="freshLayout" class="home-actions">
        <RouterLink :to="primaryAction.target_url" class="learning-link learning-link-primary">{{ primaryAction.kind === 'continue' ? '继续学习' : primaryAction.title }} →</RouterLink>
        <RouterLink v-if="activeChapter && primaryCourse?.continue_target?.stage_source_id" class="learning-link"
          :to="{ path: '/learn/stages/' + encodeURIComponent(primaryCourse.continue_target.stage_source_id), query: { courseId: primaryCourse.course_id } }">本阶段目录</RouterLink>
      </div>
      <RouterLink v-else :to="primaryAction.target_url" class="learning-link learning-link-primary">{{ primaryAction.kind === 'continue' ? '继续学习' : primaryAction.title }} →</RouterLink>
    </section>

    <DailyCoach v-if="studioEnabled && freshLayout && primaryAction && primaryCourse &&
      primaryCourse.available_paths.includes('beginner')"
      :key="primaryCourse.course_id+':'+primaryCourse.content_version_id+':'+refreshGeneration"
      :course="primaryCourse.course_id" :version="primaryCourse.content_version_id"
      :token="accessToken" :first="primaryAction" :due="!!continuationReview" />

    <details data-fold-section="home-due-reviews-title"
      v-if="!continuationReview && currentDueReviews.length"
      class="learning-section"
      aria-labelledby="home-due-reviews-title"
      :open="freshLayout"
      :data-ui-key="freshLayout ? 'today-reviews' : undefined"
      data-home-due-reviews
    >
      <summary class="fold-summary"><h3 id="home-due-reviews-title">{{ freshLayout ? '今天要复习' : '该复习的知识点' }} <small class="fold-count">{{ currentDueReviews.length }} 项{{ rechecksByReview.matched.size ? ' · 含老师布置的复习' : '' }}</small></h3></summary>
      <div class="route-list">
        <RouterLink
          v-for="item in currentDueReviews"
          :key="item.course_id + ':' + (item.target_url ?? item.knowledge_point_source_id)"
          :data-home-due-review="item.course_id"
          :data-home-recheck="rechecksByReview.matched.has(item) ? '' : undefined"
          class="route-card route-card-link"
          :to="item.target_url ?? '/learn'"
        >
          <div>
            <p class="route-kicker">{{ item.course_title }}</p>
            <h3>{{ reviewLabel(item.title) }}</h3>
            <p>复习间隔 {{ item.interval_days }} 天</p>
            <p v-for="entry in rechecksByReview.matched.get(item)" :key="entry.due_at">
              老师布置{{ dueLabel(entry.due_at) }}，正式作答正确一次后完成。
            </p>
          </div>
          <span aria-hidden="true" class="route-card-arrow">{{ freshLayout ? '复习' : '进入 →' }}</span>
        </RouterLink>
      </div>
    </details>
    <details v-if="staleDueReviews.length" class="learning-section" data-review-archive>
      <summary class="fold-summary">往期复习记录 · {{staleDueReviews.length}} 项</summary>
      <div class="route-list">
        <article
          v-for="item in staleDueReviews"
          :key="`${item.course_id}:${item.content_version_label}:${item.knowledge_point_source_id}`"
          class="route-card"
          data-home-stale-due-review
        >
          <div>
            <p class="route-kicker">{{ item.course_title }} · {{ item.content_version_label }}</p>
            <h3>{{ reviewLabel(item.title) }}</h3>
            <p>课程已更新，这项复习不再作为当前学习入口。</p>
          </div>
        </article>
      </div>
    </details>

    <details data-fold-section="home-rechecks-title"
      v-if="rechecksByReview.others.length"
      class="learning-section"
      aria-labelledby="home-rechecks-title"
      data-home-rechecks
    >
      <summary class="fold-summary"><h3 id="home-rechecks-title">老师布置的复习 <small class="fold-count">{{ rechecksByReview.others.length }} 项</small></h3></summary>
        <div class="learning-section-heading">
        <p class="route-kicker">教师安排</p>

        <p>完成一次正式正确作答后计为完成。</p>
      </div>
      <div class="route-list">
        <RouterLink
          v-for="item in rechecksByReview.others"
          :key="item.course_id + ':' + item.target_url + ':' + item.due_at"
          data-home-recheck
          class="route-card route-card-link"
          :to="item.target_url ?? '/learn'"
        >
          <div>
            <p class="route-kicker">{{ item.course_title }}{{ dueLabel(item.due_at) }}</p>
            <h3>{{ topicLabel(item.knowledge_point_name) }}</h3>
          </div>
          <span aria-hidden="true" class="route-card-arrow">进入 →</span>
        </RouterLink>
      </div>
    </details>

    <section
      v-for="course in overview"
      :key="course.course_id"
      class="course-overview"
      :data-course-id="course.course_id"
      :data-ui-version="course.content_version_id"
      :aria-labelledby="`course-overview-title-${course.course_id}`"
    >
      <header class="course-overview-heading">
        <h3 :id="`course-overview-title-${course.course_id}`">
          {{ course.course_title }}
        </h3>
        <details v-if="!freshLayout && learningAccessMode(course) !== 'content_under_review'" class="learning-context-details"><summary>课程版本</summary><p>{{ course.content_version_label }}</p></details>
      </header>

      <LearningAccessNotice
        :mode="learningAccessMode(course)"
        :course-id="course.course_id"
        :data-access-mode="course.access_mode === 'preview' ? 'preview' : undefined"
      />

      <template v-if="learningAccessMode(course) !== 'content_under_review'">
      <CourseAtlas v-if="atlasCourses.has(course)"
        :course="course" :mode="mode" :key="course.content_version_id" />

      <section v-if="!primaryAction && course.continue_target && learningAccessMode(course) !== 'teacher_review_online'" class="continue-panel">
        <div>
          <h3>继续上次学习</h3>
        </div>
        <RouterLink
          data-action="continue-learning"
          class="learning-link learning-link-primary"
          :to="course.continue_target.url"
        >
          继续学习
        </RouterLink>
      </section>

      <details
        class="learning-section"
        :open="freshLayout"
        :aria-labelledby="`available-paths-title-${course.course_id}`"
      >
        <summary class="fold-summary">
          <h3 :id="`available-paths-title-${course.course_id}`">
            {{ freshLayout ? '学习路线' : '课程目录与学习路径' }}
          </h3>
        </summary>
        <div class="route-list">
          <RouterLink
            v-if="course.available_paths.includes('beginner')"
            data-path-entry="beginner"
            class="route-card route-card-link"
            :to="`/learn/beginner?courseId=${encodeURIComponent(course.course_id)}`"
          >
            <span class="route-index">{{ freshLayout ? '初学路线' : '01' }}</span>
            <div>
              <h3>{{ freshLayout ? '从零读懂操作系统' : '初学者学习路线' }}</h3>
              <p v-if="freshLayout">按章建立知识框架，先看懂机制，再动手推演。</p>
              <progress v-if="freshLayout && course.stages.length && learningWritesAllowed(course)" aria-label="已通过的初学阶段" :max="course.stages.length" :value="course.stages.filter(stage => stage.latest_passed === true).length"></progress>
              <p>{{ course.stages.length && learningWritesAllowed(course) ? beginnerProgress(course) : "按章建立知识框架。" }}</p>
            </div>
            <span aria-hidden="true" class="route-card-arrow">→</span>
          </RouterLink>
          <RouterLink
            v-if="course.available_paths.includes('final_review')"
            data-path-entry="final_review"
            class="route-card route-card-link"
            :to="`/learn/final?courseId=${encodeURIComponent(course.course_id)}`"
          >
            <span class="route-index">{{ freshLayout ? '期末复习' : '02' }}</span>
            <div>
              <h3>{{ freshLayout ? '考前查漏补缺' : '期末复习路径' }}</h3>
              <p>诊断薄弱点，按章练习。</p>
            </div>
            <span aria-hidden="true" class="route-card-arrow">→</span>
          </RouterLink>
          <RouterLink
            v-if="course.available_paths.includes('exam_408')"
            data-path-entry="exam_408"
            class="route-card route-card-link"
            :to="`/learn/408?courseId=${encodeURIComponent(course.course_id)}`"
          >
            <span class="route-index">{{ freshLayout ? '408 考研' : '03' }}</span>
            <div>
              <h3>{{ freshLayout ? '按考点系统备考' : '408 考研路径' }}</h3>
              <p>学习操作系统考点，按年或专题练真题。</p>
            </div>
            <span aria-hidden="true" class="route-card-arrow">→</span>
          </RouterLink>
        </div>
      </details>

      <details v-if="!atlasCourses.has(course)" data-fold-section="chapter-summary-title"
        class="learning-section"
        :aria-labelledby="`chapter-summary-title-${course.course_id}`"
      >
        <summary class="fold-summary"><h3 :id="`chapter-summary-title-${course.course_id}`">课程章节概览 <small class="fold-count">{{ course.chapters.filter(item => item.stage_source_ids.length).length }} 章</small></h3></summary>
        <div class="route-list">
          <RouterLink
            v-for="chapter in course.chapters.filter((item) => item.stage_source_ids.length)"
            :key="chapter.chapter"
            data-chapter-card
            class="route-card route-card-link"
            :to="`/learn/stages/${encodeURIComponent(chapter.stage_source_ids[0])}?courseId=${encodeURIComponent(course.course_id)}`"
          >
            <span class="route-index">{{ String(chapter.chapter_order ?? "—").padStart(2, "0") }}</span>
            <div>
              <h3>{{ chapter.chapter }}</h3>
              <p>{{ chapter.stage_source_ids.length }} 个阶段 · {{ chapter.knowledge_point_count }} 个知识点</p>
            </div>
            <span aria-hidden="true" class="route-card-arrow">进入 →</span>
          </RouterLink>
        </div>
      </details>

      <details class="learning-section" data-fold-section="home-record-entries" :aria-labelledby="`learning-record-entry-title-${course.course_id}`">
        <summary class="fold-summary"><h3 :id="`learning-record-entry-title-${course.course_id}`">{{ hasCourseTabs(course) ? "历次作答与老师布置的复习" : "学习记录与补学" }}</h3></summary>
        <div class="route-list">
          <RouterLink
            v-if="!hasCourseTabs(course)" data-action="view-learning-record"
            class="route-card route-card-link"
            :to="`/learn/record?courseId=${encodeURIComponent(course.course_id)}`"
          >
            <span class="route-index">档案</span>
            <div>
              <h3>学习档案</h3>
              <p>进度、薄弱点与下一步任务。</p>
            </div>
            <span aria-hidden="true" class="route-card-arrow">查看 →</span>
          </RouterLink>
          <RouterLink
            data-action="view-learning-history"
            class="route-card route-card-link"
            :to="`/learn/history?courseId=${encodeURIComponent(course.course_id)}`"
          >
            <span class="route-index">历史</span>
            <div>
              <h3>历次作答</h3>
              <p>回看当时的题目与作答结果。</p>
            </div>
            <span aria-hidden="true" class="route-card-arrow">查看 →</span>
          </RouterLink>
          <RouterLink
            v-if="!hasCourseTabs(course)" data-action="view-learning-mistakes"
            class="route-card route-card-link"
            :to="`/learn/mistakes?courseId=${encodeURIComponent(course.course_id)}`"
          >
            <span class="route-index">错题</span>
            <div><h3>我的错题</h3><p>按章节、知识点和题型补学。</p></div>
            <span aria-hidden="true" class="route-card-arrow">查看 →</span>
          </RouterLink>
          <RouterLink
            data-action="view-recheck-assignments"
            class="route-card route-card-link"
            :to="`/learn/recheck-assignments?courseId=${encodeURIComponent(course.course_id)}`"
          >
            <span class="route-index">复核</span>
            <div>
              <h3>老师布置的复习</h3>
              <p>完成正式正确作答后计为完成。</p>
            </div>
            <span aria-hidden="true" class="route-card-arrow">查看 →</span>
          </RouterLink>
        </div>
      </details>

      </template>
    </section>
    <section v-if="overview.length && !sharedHelp" class="home-reading-guide" aria-labelledby="home-reading-guide-title">
      <h3 id="home-reading-guide-title">使用说明</h3>
      <ul><li v-for="item in readingGuide" :key="item.title"><strong>{{ item.title }}</strong>　{{item.text}}</li></ul>
    </section>
  </section>
</template>

<style scoped>
.continue-review { display:block; margin-top:10px; border-left:3px solid #a99df6; padding-left:10px; color:#424258; }
.continue-review strong { color:#524397; }
.continue-review span { display:block; text-wrap:pretty; }
.home-reading-guide { margin-top: 44px; padding-top: 22px; border-top: 1px solid var(--line); color: var(--muted); font-size: 14px; line-height: 1.9; }
.home-reading-guide h3 { font-size: 17px; color: var(--ink); }.home-reading-guide ul { padding-left: 20px; }.home-reading-guide strong { color: var(--ink); }
</style>
