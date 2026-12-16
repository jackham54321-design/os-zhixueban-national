<script setup lang="ts">
import { displayCourseTime } from "../courseTime";
import { useFreshLayout } from "../uiPreferences";
import { onMounted, ref } from "vue";
import { topicLabel } from "../learningLabels";
import TeacherContentFeedback from "./TeacherContentFeedback.vue";
import {defineAsyncComponent} from "vue";
const libraryEnabled=import.meta.env.VITE_COURSE_LIBRARY==="true";
const CourseLibrary=defineAsyncComponent(()=>import("./CourseLibrary.vue"));
import TeacherPracticeMetrics from "./TeacherPracticeMetrics.vue";
import TeacherFinalProgress from "./TeacherFinalProgress.vue";
import {
  acknowledgeMasteryInheritanceReview,
  appendMasteryInheritanceReviewDisposition,
  ApiError,
  createMasteryInheritanceRecheckAssignments,
  loadMasteryInheritanceContentRevisionHandoffs,
  loadMasteryInheritanceDispositionHistory,
  loadMasteryInheritanceReviewDisposition,
  loadPendingMasteryInheritanceReviews,
  loadQuestionGradingReviews,
  resolveQuestionGradingReview,
  loadTeacherCourses,
  loadTeacherInbox,
  loadTeacherCohortStats,
  loadTeacherStudentRecheckPlans,
  type MasteryInheritanceReview,
  type MasteryInheritanceContentRevisionHandoff,
  type MasteryInheritanceReviewDispositionHistory,
  type MasteryInheritanceReviewDispositionCreate,
  type QuestionGradingReview,
  type TeacherStudentRecheckPlan,
  type TeacherCohortStats,
  type TeacherCourse,
  type TeacherInboxItem
} from "../api";

const props = defineProps<{ accessToken: string }>();
const freshLayout = useFreshLayout();
const finalProgressEnabled = import.meta.env.VITE_TEACHER_FINAL_PROGRESS === "true";

const courses = ref<TeacherCourse[]>([]);
const inbox = ref<TeacherInboxItem[]>([]);
const selectedCourseId = ref("");
const inheritanceReviews = ref<MasteryInheritanceReview[]>([]);
const gradingReviews = ref<QuestionGradingReview[]>([]);
const gradingReviewNextCursor = ref<string | null>(null);
const studentRecheckPlans = ref<TeacherStudentRecheckPlan[]>([]);
const dispositionHistory = ref<MasteryInheritanceReviewDispositionHistory[]>([]);
const contentRevisionHandoffs = ref<MasteryInheritanceContentRevisionHandoff[]>([]);
const cohortStats = ref<TeacherCohortStats | null>(null);
const dispositionActions = ref<
  Record<
    string,
    MasteryInheritanceReviewDispositionCreate["action"] | undefined
  >
>({});
const dispositionNotes = ref<Record<string, string>>({});
const dispositionEventIds = ref<Record<string, string>>({});
const correctionActions = ref<
  Record<string, MasteryInheritanceReviewDispositionCreate["action"] | undefined>
>({});
const correctionNotes = ref<Record<string, string>>({});
const assignmentDueAt = ref<Record<string, string>>({});
const assignmentEventIds = ref<Record<string, string>>({});
const gradingReviewReasons = ref<Record<string, string>>({});
const gradingReviewScores = ref<Record<string, string>>({});
const gradingReviewRequestIds = ref<Record<string, string>>({});
const loading = ref(false);
const error = ref<string | null>(null);
const message = ref<string | null>(null);
let activeCourseRequest = 0;

async function refreshCohortAfterFinalProgress(): Promise<void> {
  const course = selectedCourseId.value;
  const token = props.accessToken;
  if (!course || !token) return;
  try {
    const stats = await loadTeacherCohortStats(token, course);
    if (course === selectedCourseId.value && token === props.accessToken) cohortStats.value = stats;
  } catch (caught) {
    if (course !== selectedCourseId.value || token !== props.accessToken) return;
    cohortStats.value = null;
    if (accessDenied(caught)) reportFailure(caught);
  }
}

function pretty(value: unknown): string {
  if (value === null || value === undefined) return "—";
  if (typeof value === "string") return value;
  return JSON.stringify(value, null, 2);
}

function inheritanceReason(code: string): string {
  switch (code) {
    case "mapping_requires_review": return "新旧知识点的对应关系需要复核";
    case "target_unmapped": return "新版知识点尚未建立对应关系";
    case "mapping_ambiguous": return "新版知识点有多个对应关系";
    case "target_mastery_exists": return "新版已有掌握记录";
    case "stable_mapping": return "知识点对应关系稳定";
    default: return code;
  }
}

function dispositionActionLabel(action: string): string {
  const labels: Record<string, string> = {
    none: "无需后续",
    student_recheck: "计划学生复核",
    content_revision: "计划内容修订"
  };
  return labels[action] ?? action;
}

function cancellationReasonLabel(reasonCode: string): string {
  const labels: Record<string, string> = {
    disposition_superseded: "后续处置已替代",
    target_version_not_current: "目标版本不再是当前版本"
  };
  return labels[reasonCode] ?? reasonCode;
}

function cohortCodeLabel(cohortCode: string | null): string {
  return cohortCode ?? "未分班";
}

function contentRevisionHandoffStatusLabel(status: string): string {
  const labels: Record<string, string> = {
    ready_for_source_package: "可据此准备下一份内容包",
    stale_target_not_current: "课程当前版本已变化，请先重新核对"
  };
  return labels[status] ?? status;
}

function errorText(caught: unknown): string {
  if (caught instanceof ApiError) {
    if (caught.status >= 500) return "暂时无法读取或保存教师工作区，请稍后刷新重试。";
    if (caught.status === 401) return "登录状态已失效，请重新登录。";
    if (caught.status === 403) return "当前账号没有这门课程的教师权限，请核对课程范围。";
    const labels: Record<string, string> = {
      content_version_not_published: "课程内容已撤回，暂不能形成评分证据。",
      mastery_inheritance_review_not_found: "该版本差异已被其他教师处理。",
      mastery_inheritance_disposition_conflict:
        "该差异的计划已变化，请刷新后确认最新记录。",
      mastery_inheritance_recheck_assignment_conflict:
        "该复核任务无法创建或已变化，请刷新后确认。",
      question_grading_review_not_found: "该评分复核已不存在或不在你的课程范围内。",
      question_grading_review_already_resolved: "该作答已由其他教师处理，请刷新。",
      question_grading_review_request_conflict: "本次保存请求与已有处理不一致，请刷新后重试。",
      question_grading_review_approve_score_mismatch:
        "确认模型分数时，分数必须保持为模型暂存分。"
    };
    return labels[caught.code] ?? caught.code;
  }
  return caught instanceof Error ? caught.message : "请求失败";
}

function accessDenied(caught: unknown) {
  return caught instanceof ApiError && (caught.status === 401 || caught.status === 403);
}

function reportFailure(caught: unknown) {
  // A temporary connection failure must not erase a teacher's unsent grading notes.
  if (accessDenied(caught)) {
    activeCourseRequest++;
    selectedCourseId.value = "";
    courses.value = [];
    inbox.value = [];
    clearCourseWorkspaceFacts();
    message.value = null;
    loading.value = false;
  }
  error.value = errorText(caught);
}

function clearCourseWorkspaceFacts(): void {
  inheritanceReviews.value = [];
  gradingReviews.value = [];
  gradingReviewNextCursor.value = null;
  studentRecheckPlans.value = [];
  dispositionHistory.value = [];
  contentRevisionHandoffs.value = [];
  cohortStats.value = null;
  dispositionActions.value = {};
  dispositionNotes.value = {};
  dispositionEventIds.value = {};
  correctionActions.value = {};
  correctionNotes.value = {};
  assignmentDueAt.value = {};
  assignmentEventIds.value = {};
  gradingReviewReasons.value = {};
  gradingReviewScores.value = {};
  gradingReviewRequestIds.value = {};
}

async function loadReviews(
  courseId: string,
  requestId: number
): Promise<boolean> {
  if (!courseId) {
    clearCourseWorkspaceFacts();
    return true;
  }
  try {
    const [
      pendingInheritanceReviews,
      pendingGradingReviewPage,
      recheckPlans,
      history,
      handoffs,
      courseCohortStats
    ] = await Promise.all([
      loadPendingMasteryInheritanceReviews(props.accessToken, courseId),
      loadQuestionGradingReviews(props.accessToken, courseId),
      loadTeacherStudentRecheckPlans(props.accessToken, courseId),
      loadMasteryInheritanceDispositionHistory(props.accessToken, courseId),
      loadMasteryInheritanceContentRevisionHandoffs(props.accessToken, courseId),
      loadTeacherCohortStats(props.accessToken, courseId)
    ]);
    if (
      requestId !== activeCourseRequest ||
      selectedCourseId.value !== courseId
    ) {
      return false;
    }
    inheritanceReviews.value = pendingInheritanceReviews;
    gradingReviews.value = pendingGradingReviewPage.items;
    gradingReviewNextCursor.value = pendingGradingReviewPage.next_cursor;
    studentRecheckPlans.value = recheckPlans;
    dispositionHistory.value = history;
    contentRevisionHandoffs.value = handoffs;
    cohortStats.value = courseCohortStats;
    return true;
  } catch (caught) {
    if (
      requestId !== activeCourseRequest ||
      selectedCourseId.value !== courseId
    ) {
      return false;
    }
    throw caught;
  }
}

async function refresh(): Promise<void> {
  const requestId = ++activeCourseRequest;
  loading.value = true;
  error.value = null;
  try {
    const [discoveredCourses, discoveredInbox] = await Promise.all([
      loadTeacherCourses(props.accessToken),
      loadTeacherInbox(props.accessToken)
    ]);
    if (requestId !== activeCourseRequest) {
      return;
    }
    courses.value = discoveredCourses;
    inbox.value = discoveredInbox;
    const previousCourseId = selectedCourseId.value;
    if (
      !previousCourseId ||
      !courses.value.some((course) => course.course_id === previousCourseId)
    ) {
      selectedCourseId.value = courses.value[0]?.course_id ?? "";
    }
    if (selectedCourseId.value !== previousCourseId) {
      clearCourseWorkspaceFacts();
    }
    await loadReviews(selectedCourseId.value, requestId);
  } catch (caught) {
    if (requestId === activeCourseRequest) {
      reportFailure(caught);
    }
  } finally {
    if (requestId === activeCourseRequest) {
      loading.value = false;
    }
  }
}

async function selectCourse(courseId: string): Promise<void> {
  if (courseId === selectedCourseId.value) {
    return;
  }
  selectedCourseId.value = courseId;
  clearCourseWorkspaceFacts();
  const requestId = ++activeCourseRequest;
  loading.value = true;
  error.value = null;
  message.value = null;
  try {
    await loadReviews(courseId, requestId);
  } catch (caught) {
    if (requestId === activeCourseRequest) {
      reportFailure(caught);
    }
  } finally {
    if (requestId === activeCourseRequest) {
      loading.value = false;
    }
  }
}

async function loadMoreGradingReviews(): Promise<void> {
  const courseId = selectedCourseId.value;
  const cursor = gradingReviewNextCursor.value;
  if (!courseId || cursor === null) return;
  const requestId = ++activeCourseRequest;
  loading.value = true;
  error.value = null;
  try {
    const page = await loadQuestionGradingReviews(
      props.accessToken,
      courseId,
      cursor
    );
    if (
      requestId !== activeCourseRequest ||
      selectedCourseId.value !== courseId
    ) {
      return;
    }
    const merged = new Map(
      gradingReviews.value.map((review) => [review.question_attempt_id, review])
    );
    for (const review of page.items) {
      merged.set(review.question_attempt_id, review);
    }
    gradingReviews.value = [...merged.values()];
    gradingReviewNextCursor.value = page.next_cursor;
  } catch (caught) {
    if (requestId === activeCourseRequest) {
      reportFailure(caught);
    }
  } finally {
    if (requestId === activeCourseRequest) {
      loading.value = false;
    }
  }
}

function currentVersionLabel(
  course: TeacherCourse | TeacherInboxItem
): string {
  return course.current_content_version_label ?? "未设置当前版本";
}

function inboxKindLabel(kind: TeacherInboxItem["kind"]): string {
  if (kind === "mastery_inheritance_review") return "待确认掌握度差异";
  if (kind === "student_recheck_assignment") return "待下发学生复核";
  if (kind === "question_grading_review") return "待人工确认量规评分";
  return "待准备内容修订";
}

function gradingReviewRequestId(questionAttemptId: string): string {
  const existing = gradingReviewRequestIds.value[questionAttemptId];
  if (existing) return existing;
  const requestId = `web:question-grading-review:${crypto.randomUUID()}`;
  gradingReviewRequestIds.value[questionAttemptId] = requestId;
  return requestId;
}

async function resolveGradingReview(
  review: QuestionGradingReview,
  decision: "approve_score" | "override_score"
): Promise<void> {
  const reason = (gradingReviewReasons.value[review.question_attempt_id] ?? "").trim();
  const rawScore = gradingReviewScores.value[review.question_attempt_id] ?? "";
  if (!reason) {
    error.value = "请填写教师复核依据。";
    return;
  }
  if (decision === "override_score" && rawScore.trim() === "") {
    error.value = "请填写 0 到 1 之间的改分。";
    return;
  }
  const finalScore = decision === "approve_score" ? review.provisional_score : Number(rawScore);
  if (!Number.isFinite(finalScore) || finalScore < 0 || finalScore > 1) {
    error.value = "改分必须是 0 到 1 之间的分数。";
    return;
  }
  loading.value = true;
  error.value = null;
  message.value = null;
  try {
    await resolveQuestionGradingReview(props.accessToken, review.question_attempt_id, {
      decision,
      final_score: finalScore,
      reason,
      request_id: gradingReviewRequestId(review.question_attempt_id)
    });
    message.value = "已保存教师的权威评分，并更新相应学习证据。";
    await refresh();
    if (error.value === null) {
      delete gradingReviewRequestIds.value[review.question_attempt_id];
    }
  } catch (caught) {
    reportFailure(caught);
  } finally {
    loading.value = false;
  }
}

function dispositionEventId(reviewKey: string): string {
  const existing = dispositionEventIds.value[reviewKey];
  if (existing) return existing;
  const eventId = `web:inheritance-disposition:${crypto.randomUUID()}`;
  dispositionEventIds.value[reviewKey] = eventId;
  return eventId;
}

async function resolveInheritanceReview(
  review: MasteryInheritanceReview
): Promise<void> {
  const action = dispositionActions.value[review.review_key] ?? "none";
  const note = dispositionNotes.value[review.review_key] ?? "";
  loading.value = true;
  error.value = null;
  message.value = null;
  try {
    await acknowledgeMasteryInheritanceReview(
      props.accessToken,
      review.review_key,
      review.course_id,
      note
    );
    await appendMasteryInheritanceReviewDisposition(
      props.accessToken,
      review.review_key,
      {
        course_id: review.course_id,
        client_event_id: dispositionEventId(review.review_key),
        action,
        note: note.trim() || null,
        supersedes_disposition_id: null
      }
    );
    message.value = "已保存版本差异的后续计划。";
    delete dispositionEventIds.value[review.review_key];
    await refresh();
  } catch (caught) {
    reportFailure(caught);
  } finally {
    loading.value = false;
  }
}

async function correctInheritanceDisposition(
  reviewKey: string,
  defaultAction: MasteryInheritanceReviewDispositionCreate["action"]
): Promise<void> {
  const action = correctionActions.value[reviewKey] ?? defaultAction;
  const note = correctionNotes.value[reviewKey] ?? "";
  loading.value = true;
  error.value = null;
  message.value = null;
  try {
    const current = await loadMasteryInheritanceReviewDisposition(
      props.accessToken,
      reviewKey,
      selectedCourseId.value
    );
    if (current === null) {
      throw new Error("当前处置已不存在，请刷新后确认。");
    }
    await appendMasteryInheritanceReviewDisposition(
      props.accessToken,
      reviewKey,
      {
        course_id: selectedCourseId.value,
        client_event_id: dispositionEventId(reviewKey),
        action,
        note: note.trim() || null,
        supersedes_disposition_id: current.id
      }
    );
    message.value = "已更正当前后续计划。";
    delete dispositionEventIds.value[reviewKey];
    await refresh();
  } catch (caught) {
    reportFailure(caught);
  } finally {
    loading.value = false;
  }
}

function assignmentEventId(dispositionId: string): string {
  const existing = assignmentEventIds.value[dispositionId];
  if (existing) return existing;
  const eventId = `web:inheritance-recheck-assignment:${crypto.randomUUID()}`;
  assignmentEventIds.value[dispositionId] = eventId;
  return eventId;
}

async function createStudentRecheckAssignments(
  plan: TeacherStudentRecheckPlan
): Promise<void> {
  const rawDueAt = assignmentDueAt.value[plan.disposition_id] ?? "";
  const dueAt = new Date(rawDueAt);
  if (
    !rawDueAt ||
    Number.isNaN(dueAt.getTime()) ||
    dueAt.getTime() <= Date.now()
  ) {
    error.value = "请填写未来的明确截止时间。";
    return;
  }
  loading.value = true;
  error.value = null;
  message.value = null;
  try {
    await createMasteryInheritanceRecheckAssignments(
      props.accessToken,
      plan.review_key,
      {
        course_id: selectedCourseId.value,
        disposition_id: plan.disposition_id,
        client_event_id: assignmentEventId(plan.disposition_id),
        due_at: dueAt.toISOString()
      }
    );
    message.value = "已创建学生版本复核任务。";
    delete assignmentEventIds.value[plan.disposition_id];
    await refresh();
  } catch (caught) {
    reportFailure(caught);
  } finally {
    loading.value = false;
  }
}

function openNavigationSection(event: MouseEvent): void {
  const link = (event.target as HTMLElement).closest<HTMLAnchorElement>('a[href^="#"]');
  const panel = link && document.getElementById(link.hash.slice(1))?.closest<HTMLDetailsElement>("details[data-fold-section]");
  if (panel) panel.open = true;
}

onMounted(refresh);
</script>

<template>
  <section class="workspace teacher-workspace" :data-course-id="selectedCourseId">
    <CourseLibrary v-if="libraryEnabled && selectedCourseId" :key="selectedCourseId" :scope="selectedCourseId" :token="props.accessToken" teacher />
    <nav class="fusion-operation-nav" aria-label="教师工作区导航" @click="openNavigationSection">
      <a v-if="finalProgressEnabled && selectedCourseId" href="#teacher-final-progress">学生进度</a>
      <a v-if="inbox.length" href="#teacher-inbox-title">跨课程待办</a>
      <a v-if="cohortStats" href="#cohort-stats-title">班级概况</a>
      <a v-if="gradingReviews.length" href="#question-grading-review-title">评分复核</a>
      <a v-if="inheritanceReviews.length" href="#inheritance-review-title">版本差异</a>
      <a v-if="dispositionHistory.length" href="#disposition-history-title">处置历史</a>
      <a v-if="contentRevisionHandoffs.length" href="#content-revision-handoff-title">内容修订</a>
      <a v-if="studentRecheckPlans.length" href="#student-recheck-assignment-title">学生复核</a>
    </nav>
    <div class="workspace-heading">
      <div>
        <h2>{{ finalProgressEnabled ? "教师工作台" : "量规题人工复核" }}</h2>
        <p v-if="!finalProgressEnabled">模型分数仅供暂存；确认或改分后才更新学习证据。</p>
      </div>
      <button type="button" :disabled="loading" @click="refresh">刷新待审</button>
    </div>

    <p v-if="error" class="inline-error" role="alert">{{ error }}</p>
    <p v-if="message" class="inline-success" role="status">{{ message }}</p>

    <details data-fold-section="teacher-inbox-title" :open="!freshLayout"
      v-if="inbox.length"
      class="teacher-inbox"
      aria-labelledby="teacher-inbox-title"
      data-teacher-inbox
    >
      <summary class="fold-summary"><h3 id="teacher-inbox-title">跨课程待办 <small class="fold-count">{{ inbox.length }} 项</small></h3></summary>
        <div class="inheritance-review-heading">
        <div>

          <p>只汇总你有权限的课程待办。</p>
        </div>
      </div>
      <button
        v-for="item in inbox"
        :key="`${item.course_id}:${item.kind}`"
        :data-inbox-course="item.course_id"
        :data-inbox-kind="item.kind"
        type="button"
        class="teacher-inbox-item"
        :disabled="loading"
        @click="selectCourse(item.course_id)"
      >
        <span>
          <strong>{{ item.course_code }}</strong>
          {{ item.course_title }} · {{ inboxKindLabel(item.kind) }}
          <small>当前版本 {{ currentVersionLabel(item) }}</small>
        </span>
        <span class="teacher-course-tab-count">{{ item.pending_count }}</span>
      </button>
    </details>

    <div v-if="courses.length" class="teacher-course-tabs">
      <button
        v-for="course in courses"
        :key="course.course_id"
        :data-course-id="course.course_id"
        type="button"
        :class="{ active: selectedCourseId === course.course_id }"
        :disabled="loading"
        @click="selectCourse(course.course_id)"
      >
        <span class="teacher-course-tab-label">
          <strong>{{ course.course_code }}</strong>
          <span>{{ course.course_title }}</span>
          <small>当前版本 {{ currentVersionLabel(course) }}</small>
        </span>
        <span v-if="!freshLayout || course.pending_mastery_inheritance_reviews" class="teacher-course-tab-count">
          <template v-if="freshLayout">待复核 </template>
          {{ course.pending_mastery_inheritance_reviews }}
        </span>
      </button>
    </div>

    <p v-if="!loading && !error && courses.length === 0" class="empty-state">
      当前令牌没有教师课程授权。
    </p>
    <p
      v-else-if="!error && !finalProgressEnabled && !loading && inheritanceReviews.length === 0 && gradingReviews.length === 0 && dispositionHistory.length === 0"
      class="empty-state"
    >
      当前课程没有待复核事项。
    </p>

    <TeacherFinalProgress v-if="finalProgressEnabled && selectedCourseId" :course-id="selectedCourseId" :access-token="accessToken" @refreshed="refreshCohortAfterFinalProgress" />
    <TeacherContentFeedback v-if="selectedCourseId" :course-id="selectedCourseId" :access-token="accessToken" />
    <TeacherPracticeMetrics v-if="selectedCourseId" :course-id="selectedCourseId" :access-token="accessToken" />
    <details data-fold-section="cohort-stats-title"
      v-if="cohortStats"
      class="inheritance-review-section"
      aria-labelledby="cohort-stats-title"
      data-cohort-stats
    >
      <summary class="fold-summary"><h3 id="cohort-stats-title">班级人数 <small class="fold-count">当前课程活跃选课 {{ cohortStats.total_active_enrollments }} 人</small></h3></summary>
        <div class="inheritance-review-heading">
        <div>

          <p>只显示各班人数，不列出学生名单。</p>
        </div>
      </div>
      <article
        v-for="item in cohortStats.cohorts"
        :key="item.cohort_code ?? 'unassigned'"
        class="inheritance-review-card"
        :data-cohort-code="item.cohort_code ?? 'unassigned'"
      >
        <div class="review-heading">
          <span>{{ cohortCodeLabel(item.cohort_code) }}</span>
          <strong>{{ item.enrolled_count }} 人</strong>
        </div>
      </article>
    </details>

    <details data-fold-section="question-grading-review-title" open
      v-if="gradingReviews.length"
      class="inheritance-review-section"
      aria-labelledby="question-grading-review-title"
      data-question-grading-reviews
    >
      <summary class="fold-summary"><h3 id="question-grading-review-title">待确认量规评分 <small class="fold-count">{{ gradingReviews.length }} 项</small></h3></summary>
        <div class="inheritance-review-heading">
        <div>

          <p>确认采用模型暂存分；改分需说明依据。</p>
        </div>
      </div>
      <article
        v-for="review in gradingReviews"
        :key="review.question_attempt_id"
        class="inheritance-review-card"
        :data-question-grading-review="review.question_attempt_id"
      >
        <div class="review-heading">
          <span>{{ review.question_source_id }}</span>
          <small>{{ review.stage_source_id ?? "未标记阶段" }} · {{ review.scoring_version }}</small>
        </div>
        <p class="inheritance-review-meta">题目：{{ review.prompt }}</p>
        <p class="inheritance-review-meta">学生作答：{{ pretty(review.response) }}</p>
        <p class="inheritance-review-meta">量规得分点：{{ pretty(review.rubric_points) }}</p>
        <p class="inheritance-review-meta">
          模型暂存分：{{ review.provisional_score }} · 反馈标记：{{ review.feedback_codes.join("、") || "无" }}
        </p>
        <label class="review-note">
          <span>教师依据</span>
          <textarea
            :data-grading-reason="review.question_attempt_id"
            :value="gradingReviewReasons[review.question_attempt_id] ?? ''"
            rows="3"
            maxlength="4000"
            placeholder="说明确认或改分的量规依据"
            :disabled="loading"
            @input="gradingReviewReasons[review.question_attempt_id] = ($event.target as HTMLTextAreaElement).value"
          ></textarea>
        </label>
        <label class="review-note">
          <span>改分（0 到 1）</span>
          <input
            :data-grading-score="review.question_attempt_id"
            :value="gradingReviewScores[review.question_attempt_id] ?? ''"
            type="number"
            min="0"
            max="1"
            step="0.01"
            :disabled="loading"
            @input="gradingReviewScores[review.question_attempt_id] = ($event.target as HTMLInputElement).value"
          />
        </label>
        <button
          type="button"
          data-action="approve-question-grading-review"
          :disabled="loading"
          @click="resolveGradingReview(review, 'approve_score')"
        >
          确认模型暂存分
        </button>
        <button
          type="button"
          data-action="override-question-grading-review"
          :disabled="loading"
          @click="resolveGradingReview(review, 'override_score')"
        >
          按教师分数改分
        </button>
      </article>
      <button
        v-if="gradingReviewNextCursor !== null"
        type="button"
        data-action="load-more-question-grading-reviews"
        :disabled="loading"
        @click="loadMoreGradingReviews"
      >
        加载更多待确认评分
      </button>
    </details>

    <details data-fold-section="inheritance-review-title" open
      v-if="inheritanceReviews.length"
      class="inheritance-review-section"
      aria-labelledby="inheritance-review-title"
    >
      <summary class="fold-summary"><h3 id="inheritance-review-title">版本差异处理 <small class="fold-count">{{ inheritanceReviews.length }} 项</small></h3></summary>
        <div class="inheritance-review-heading">
        <div>

          <p>保存的是后续计划，不会自动改动学生记录或发布内容。</p>
        </div>
      </div>

      <article
        v-for="review in inheritanceReviews"
        :key="review.review_key"
        class="inheritance-review-card"
      >
        <div class="review-heading">
          <span>{{ topicLabel(review.target_knowledge_point_name) }}</span>
          <small>{{ review.source_content_version_label }} → {{ review.target_content_version_label }}</small>
        </div>
        <p class="inheritance-review-meta">
          原因：<span :title="review.reason_code">{{ inheritanceReason(review.reason_code) }}</span> · 影响 {{ review.affected_learner_count }} 名学生
        </p>
        <label class="review-note">
          <span>后续计划</span>
          <select
            :data-review-key="review.review_key"
            :value="dispositionActions[review.review_key] ?? 'none'"
            :disabled="loading"
            @change="dispositionActions[review.review_key] = ($event.target as HTMLSelectElement).value as MasteryInheritanceReviewDispositionCreate['action']"
          >
            <option value="none">无需后续</option>
            <option value="student_recheck">计划学生复核</option>
            <option value="content_revision">计划内容修订</option>
          </select>
        </label>
        <label class="review-note">
          <span>教师说明（可选）</span>
          <textarea
            v-model="dispositionNotes[review.review_key]"
            rows="3"
            maxlength="1000"
            placeholder="仅记录必要的后续依据"
          ></textarea>
        </label>
        <button
          type="button"
          data-action="resolve-inheritance-review"
          :disabled="loading"
          @click="resolveInheritanceReview(review)"
        >
          确认并保存计划
        </button>
      </article>
    </details>

    <details data-fold-section="disposition-history-title"
      v-if="dispositionHistory.length"
      class="inheritance-review-section"
      aria-labelledby="disposition-history-title"
    >
      <summary class="fold-summary"><h3 id="disposition-history-title">版本差异处置历史 <small class="fold-count">{{ dispositionHistory.length }} 项</small></h3></summary>
        <div class="inheritance-review-heading">
        <div>

          <p>这是课程级汇总，只说明计划的变化，不展示学生个人作答或掌握度。</p>
        </div>
      </div>

      <article
        v-for="record in dispositionHistory"
        :key="record.review_key"
        class="inheritance-review-card"
        :data-disposition-history="record.review_key"
      >
        <div class="review-heading">
          <span>{{ topicLabel(record.target_knowledge_point_name) }}</span>
          <small>{{ record.source_content_version_label }} → {{ record.target_content_version_label }}</small>
        </div>
        <p class="inheritance-review-meta">原因：<span :title="record.reason_code">{{ inheritanceReason(record.reason_code) }}</span></p>
        <div v-for="disposition in record.dispositions" :key="`${record.review_key}:${disposition.decided_at}`">
          <p class="inheritance-review-meta">
            {{ disposition.status === "current" ? "当前有效" : "已被替代" }} ·
            {{ dispositionActionLabel(disposition.action) }} ·
            {{ displayCourseTime(disposition.decided_at) }}
          </p>
          <p v-if="disposition.note" class="inheritance-review-meta">说明：{{ disposition.note }}</p>
          <p v-if="disposition.recheck_assignment" class="assignment-status">
            学生复核汇总：已创建 {{ disposition.recheck_assignment.assigned_learner_count }} 项；已完成
            {{ disposition.recheck_assignment.completed_learner_count }} 项，已取消
            {{ disposition.recheck_assignment.cancelled_learner_count }} 项。截止于
            {{ displayCourseTime(disposition.recheck_assignment.due_at) }}。
            <template v-if="disposition.recheck_assignment.cancellation_reason_codes.length">
              取消原因：{{ disposition.recheck_assignment.cancellation_reason_codes.map(cancellationReasonLabel).join("、") }}。
            </template>
          </p>
          <template v-if="disposition.status === 'current'">
            <label class="review-note">
              <span>更正为</span>
              <select
                :data-correction-review-key="record.review_key"
                :value="correctionActions[record.review_key] ?? disposition.action"
                :disabled="loading"
                @change="correctionActions[record.review_key] = ($event.target as HTMLSelectElement).value as MasteryInheritanceReviewDispositionCreate['action']"
              >
                <option value="none">无需后续</option>
                <option value="student_recheck">计划学生复核</option>
                <option value="content_revision">计划内容修订</option>
              </select>
            </label>
            <label class="review-note">
              <span>更正说明（可选）</span>
              <textarea
                :data-correction-note="record.review_key"
                :value="correctionNotes[record.review_key] ?? ''"
                rows="2"
                maxlength="1000"
                placeholder="只记录必要的更正依据"
                :disabled="loading"
                @input="correctionNotes[record.review_key] = ($event.target as HTMLTextAreaElement).value"
              ></textarea>
            </label>
            <button
              type="button"
              data-action="correct-inheritance-disposition"
              :disabled="loading"
              @click="correctInheritanceDisposition(record.review_key, disposition.action)"
            >
              更正当前计划
            </button>
          </template>
        </div>
      </article>
    </details>

    <details data-fold-section="content-revision-handoff-title"
      v-if="contentRevisionHandoffs.length"
      class="inheritance-review-section"
      aria-labelledby="content-revision-handoff-title"
    >
      <summary class="fold-summary"><h3 id="content-revision-handoff-title">内容修订交接 <small class="fold-count">{{ contentRevisionHandoffs.length }} 项</small></h3></summary>
        <div class="inheritance-review-heading">
        <div>

          <p>交接单只说明下一步修订，不代表内容已发布。</p>
        </div>
      </div>

      <article
        v-for="handoff in contentRevisionHandoffs"
        :key="handoff.review_key"
        class="inheritance-review-card"
        :data-content-revision-handoff="handoff.review_key"
      >
        <div class="review-heading">
          <span>{{ topicLabel(handoff.target_knowledge_point_name) }}</span>
          <small>{{ handoff.source_content_version_label }} → {{ handoff.revision_base_content_version_label }}</small>
        </div>
        <p class="inheritance-review-meta">
          修订基线：{{ handoff.revision_base_content_version_label }} · 原因：<span :title="handoff.reason_code">{{ inheritanceReason(handoff.reason_code) }}</span> · 规则：{{ handoff.rule_version }}
        </p>
        <p v-if="handoff.note" class="inheritance-review-meta">教师说明：{{ handoff.note }}</p>
        <p
          :class="handoff.status === 'ready_for_source_package' ? 'assignment-status' : 'inline-error'"
        >
          {{ contentRevisionHandoffStatusLabel(handoff.status) }}
        </p>
      </article>
    </details>

    <details data-fold-section="student-recheck-assignment-title" open
      v-if="studentRecheckPlans.length"
      class="inheritance-review-section"
      aria-labelledby="student-recheck-assignment-title"
    >
      <summary class="fold-summary"><h3 id="student-recheck-assignment-title">待分配学生复核 <small class="fold-count">{{ studentRecheckPlans.length }} 项</small></h3></summary>
        <div class="inheritance-review-heading">
        <div>

          <p>填写未来截止时间后才创建任务；已安排不代表完成。</p>
        </div>
      </div>

      <article
        v-for="plan in studentRecheckPlans"
        :key="plan.disposition_id"
        class="inheritance-review-card"
      >
        <div class="review-heading">
          <span>{{ topicLabel(plan.target_knowledge_point_name) }}</span>
          <small>{{ plan.source_content_version_label }} → {{ plan.target_content_version_label }}</small>
        </div>
        <p class="inheritance-review-meta">
          原因：<span :title="plan.reason_code">{{ inheritanceReason(plan.reason_code) }}</span> · 符合条件 {{ plan.eligible_learner_count }} 名学生
        </p>
        <p v-if="plan.status === 'assigned'" class="assignment-status">
          已创建 {{ plan.assigned_learner_count }} 项学习任务；已完成
          {{ plan.completed_learner_count }} 项，已取消 {{ plan.cancelled_learner_count }} 项。截止于
          {{ plan.due_at ? displayCourseTime(plan.due_at) : "—" }}。
        </p>
        <p v-else-if="plan.status === 'unavailable'" class="inline-error">
          目标版本或学习路线已不再可用，不能继续创建任务。
        </p>
        <template v-else>
          <label class="review-note">
            <span>截止时间</span>
            <input
              :data-recheck-plan="plan.disposition_id"
              :value="assignmentDueAt[plan.disposition_id] ?? ''"
              type="datetime-local"
              :disabled="loading"
              @input="assignmentDueAt[plan.disposition_id] = ($event.target as HTMLInputElement).value"
            />
          </label>
          <button
            type="button"
            data-action="create-student-recheck-assignments"
            :disabled="loading"
            @click="createStudentRecheckAssignments(plan)"
          >
            创建学生复核任务
          </button>
        </template>
      </article>
    </details>
  </section>
</template>
