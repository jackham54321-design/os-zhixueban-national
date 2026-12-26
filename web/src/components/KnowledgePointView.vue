<script setup lang="ts">
import { topicLabel } from "../learningLabels";
import { isCpuLesson } from "../scheduleLens";
import { useFreshLayout } from "../uiPreferences";
import { launchAgentMode, launchLessonHelp, useCourseAgentContext } from "../courseAgentContext";
import { computed, inject, nextTick, ref, watch } from "vue";
import { useRoute } from "vue-router";
import {
  ApiError,
  loadKnowledgePoint,
  saveLearningPosition,
  type CheckpointContext,
  type KnowledgePointNavigation
} from "../api";
import { nextPositionEventId } from "../positionEventStream";
import { notifyKnowledgePointRendered, scrollToKnowledgePointHash } from "../routeScroll";
import KnowledgePointQaCard from "./KnowledgePointQaCard.vue";
import CourseCharacter from "./CourseCharacter.vue";
import PastExamQuestionCard from "./PastExamQuestionCard.vue";
import PracticeQuestionReviewCard from "./PracticeQuestionReviewCard.vue";
import { useUnitLesson } from "../a2/unitRegistry";
import { buildMisconceptionPrompt, type HelpRequestPayload } from "../a2/a2Schema";
import ProcessUnitLesson from "./ProcessUnitLesson.vue";
import TeachingBlockRenderer from "./TeachingBlockRenderer.vue";
import LearningAccessNotice from "./LearningAccessNotice.vue";
import Exam408ReadingTools from "./Exam408ReadingTools.vue";
import SchedulingTrace from "./SchedulingTrace.vue";
import LessonContentFeedback from "./LessonContentFeedback.vue";
import { usePageHelp } from "../pageHelp";
import { studioEnabled } from "../motionStudio";
import finalReviewSources from "../data/finalReviewSources.json";
import { correctedFinalSource } from "../finalReviewScope";
import "../exam408Learning.css";
import "./cpu/cpuReader.css";

const props = defineProps<{ accessToken: string; refreshKey: number }>();
const emit = defineEmits<{ readerContext: [context: { courseId: string; version: string; binding: string | null }] }>();
const route = useRoute();

const point = ref<KnowledgePointNavigation | null>(null);
const hasReadingLayers = computed(() => point.value?.teaching_blocks.some(block => block.payload && !Array.isArray(block.payload) && block.payload.reading_layer === "brief") ?? false);
const freshLayout = useFreshLayout();
const cpuReader = computed(() => (isCpuLesson(point.value?.source_id) ||
  (freshLayout && !!point.value && !teacherReviewOnline.value)) && !hasReadingLayers.value);
const pointVisible = ref(false);
const pastExamPanel = ref<HTMLDetailsElement | null>(null);
const loading = ref(false);
const error = ref<string | null>(null);
const underReview = ref(false);
const positionSaving = ref(false);
const positionError = ref<string | null>(null);
const positionNeedsRefresh = ref(false);
const positionSaved = ref(false);
const positionEventId = ref<string | null>(null);
const readingFont = ref(18);
const focusedReading = ref(false);
const heroExpanded = ref(false);
const exampleQuestion = ref("");
watch(() => [point.value?.course_id, point.value?.content_version_id, point.value?.source_id], () => { exampleQuestion.value = ""; }, {flush:"sync"});
const sharedHelp = usePageHelp(computed(() => point.value && pointVisible.value && !hasReadingLayers.value ? [{
  title: "本课版本与范围",
  text: `${point.value.chapter} · ${point.value.learning_unit ?? "暂未分组"} · ${point.value.content_version_label}${point.value.mastery_requirement ? `。掌握要求：${point.value.mastery_requirement.replace(/[。；]+$/, "")}` : ""}${point.value.teaching_scope ? `。课程范围：${point.value.teaching_scope === "full_operating_system_course" ? "操作系统全课程" : point.value.teaching_scope}` : ""}`
}] : []));
const heroExample = computed(() => point.value?.teaching_blocks.find(block =>
  block.block_type === "example" && block.payload && !Array.isArray(block.payload)
  && block.payload.kind !== "checkpoint"
  && (typeof block.payload.problem === "string" || Boolean(block.text))
));
const hasWorkedExample = computed(() => point.value?.teaching_blocks.some(block => block.block_type === "example" && block.payload && !Array.isArray(block.payload) && block.payload.kind !== "checkpoint") ?? false);
const hasCheckpoint = computed(() => point.value?.teaching_blocks.some(block => block.payload && !Array.isArray(block.payload) && block.payload.kind === "checkpoint") ?? false);
let loadGeneration = 0;
useCourseAgentContext(() => point.value && pointVisible.value && courseId.value ? {
  label: point.value.name,
  getExampleQuestion: () => {
    if (!isCpuLesson(point.value?.source_id) || !cpuReader.value || teacherReviewOnline.value || !pointVisible.value) return;
    if (activePathType.value === "exam_408" && !heroExpanded.value) return;
    return exampleQuestion.value || undefined;
  },
  page: { course_id: courseId.value, path_type: activePathType.value,
    content_version_id: point.value.content_version_id,
    course_path_binding_id: point.value.course_path_binding_id ?? undefined,
    point_source_id: point.value.source_id, stage_source_id: stageId.value ?? undefined }
} : null);
const teacherReviewOnline = computed(
  () => point.value?.access_mode === "teacher_review_online"
);

const pointId = computed(() => {
  const value = route.params.pointId;
  return typeof value === "string" ? value : null;
});
const courseId = computed(() => {
  const value = route.query.courseId;
  return typeof value === "string" ? value : null;
});
const stageId = computed(() => {
  const value = route.query.stageId;
  return typeof value === "string" ? value : null;
});
const fromRemediation = computed(
  () => route.query.from === "remediation"
);
const lessonReturnUrl = computed(() => {
  const raw = route.query.lessonReturn;
  if (typeof raw !== "string" || !raw.startsWith('/learn/points/')) return null;
  const parsed = new URL(raw, window.location.origin);
  if (parsed.origin !== window.location.origin || parsed.searchParams.get('courseId') !== courseId.value
      || !parsed.searchParams.get('stageId')) return null;
  return parsed.pathname + parsed.search + parsed.hash;
});
function prerequisiteUrl(id: string, stage: string): string {
  const base = pointUrl(id, stage);
  return `${base}&lessonReturn=${encodeURIComponent(route.fullPath.split('&lessonReturn=')[0]!)}`;
}
const practiceReturnUrl = computed(() => {
  const raw = route.query.returnTo;
  if (typeof raw !== "string" || !stageId.value || !courseId.value) return null;
  if (!raw.startsWith(`/learn/practice/${encodeURIComponent(stageId.value)}?`)) return null;
  const parsed = new URL(raw, window.location.origin);
  if (parsed.searchParams.get("courseId") !== courseId.value) return null;
  return raw;
});
const activePathType = computed<"beginner" | "final_review" | "exam_408">(() => {
  if (route.query.pathType === "final_review") return "final_review";
  if (route.query.pathType === "exam_408") return "exam_408";
  return "beginner";
});
const activeUnifiedLesson = useUnitLesson(() => teacherReviewOnline.value ? undefined : point.value?.source_id);
const isUnifiedLesson = computed(() => !teacherReviewOnline.value && !!activeUnifiedLesson.value);
const showSchedulingLab = computed(() =>
  activeUnifiedLesson.value?.kp === "KP-03-007" ||
  (!hasReadingLayers.value && activePathType.value === "exam_408" && point.value?.source_id === "OS408-SC-KP-02"));
const checkpointContext = computed<CheckpointContext | undefined>(() => {
  const current = point.value;
  if (teacherReviewOnline.value || !current?.course_path_binding_id || !stageId.value) return;
  return {
    course_id: current.course_id, content_version_id: current.content_version_id,
    course_path_binding_id: current.course_path_binding_id, path_type: activePathType.value,
    stage_source_id: stageId.value, knowledge_point_source_id: current.source_id
  };
});
const showOriginalProse = ref(false);
const collapsedA2 = computed(() => isUnifiedLesson.value && !showOriginalProse.value);
const openLessonHelp = inject(launchLessonHelp, null);
const openAgentMode = inject(launchAgentMode, null);
const launchFailed = ref(false);
const helpBusy = ref(false);
const helpNotice = ref("");
const revealExplanationKey = ref(0);
watch([() => point.value?.source_id, () => route.hash, activeUnifiedLesson], ([id, hash], [previousId]) => {
  if (id !== previousId) {
    showOriginalProse.value = false;
    revealExplanationKey.value = 0;
  }
  revealOriginalTarget(hash);
});
function revealOriginalTarget(hash: string) {
  if (!collapsedA2.value) return;
  let target: string;
  try { target = decodeURIComponent(hash); } catch { return; }
  const block = point.value?.teaching_blocks.find(b => target === `#teaching-block-${b.source_id}`);
  if ((block && (!block.payload || Array.isArray(block.payload) || block.payload.kind !== "checkpoint")) ||
      ["#fusion-worked-title", "#fusion-mechanism-title"].includes(target)) showOriginalProse.value = true;
}
function revealBeforeJump(event: MouseEvent) {
  if (!collapsedA2.value) return;
  const link = event.target instanceof Element && event.target.closest("a");
  if (link) revealOriginalTarget(link.hash);
}
async function launchForLesson(mode: "chat" | "picture" | "tools") {
  const context = checkpointContext.value;
  if (!context || !point.value || !pointVisible.value || teacherReviewOnline.value || helpBusy.value) return;
  const generation = loadGeneration;
  helpBusy.value = true;
  launchFailed.value = false;
  let opened = false;
  try {
    if (mode === "chat" && openLessonHelp) {
      opened = await openLessonHelp(context,
        `关于「${topicLabel(point.value.name)}」这节课，请先用一个简短例子帮我理清最核心的概念和最容易混淆的条件，先不要直接给题目答案。`);
    }
    if (!opened && openAgentMode && generation === loadGeneration && context === checkpointContext.value) {
      opened = mode === "picture"
        ? await openAgentMode(context.course_id, mode, { scan: true })
        : await openAgentMode(context.course_id, mode);
    }
  } catch {
    opened = false;
  } finally {
    if (generation === loadGeneration) {
      launchFailed.value = !opened;
      helpBusy.value = false;
    }
  }
}
async function handleA2Help(payload: HelpRequestPayload) {
  const context = checkpointContext.value;
  if (!isUnifiedLesson.value || !pointVisible.value || !context || helpBusy.value) return;
  const generation = loadGeneration;
  helpBusy.value = true;
  helpNotice.value = "";
  let filled = false;
  try {
    filled = await openLessonHelp?.(context, buildMisconceptionPrompt(payload)) ?? false;
  } catch {
    // An unavailable tutor must never block the local review.
  } finally {
    if (generation === loadGeneration) {
      helpBusy.value = false;
      if (!filled) {
        revealExplanationKey.value++;
        helpNotice.value = "助教暂未自动填入草稿（若助教窗口已有未发草稿或当前存在未完成正式测评，系统不会覆盖你的内容），请先看下方本地解析或直接在助教框提问。";
      }
    }
  }
}
const displayedTeachingBlocks = computed(() => {
  const current = point.value;
  if (!current) return [];
  if (!import.meta.env.DEV || activePathType.value !== "final_review"
    || current.content_version_id !== finalReviewSources.content_version_id) return current.teaching_blocks;
  const entry = finalReviewSources.entries[current.source_id as keyof typeof finalReviewSources.entries];
  if (!entry) return current.teaching_blocks;
  const reference = [entry.topic_reference, ...entry.school_references.map(correctedFinalSource)].join("\n");
  return current.teaching_blocks.map(block => ({ ...block, source_reference: reference }));
});
const sourceLabel = computed(() => {
  if (!point.value) return "";
  return point.value.source_reference !== point.value.source_id
    ? point.value.source_reference
    : "已绑定课程资料";
});

function errorText(caught: unknown): string {
  if (caught instanceof ApiError) {
    if (caught.status === 401) return "登录状态已失效，请重新登录后继续。";
    if (caught.code === "exam_408_content_binding_unavailable") {
      return "当前 408 原创内容绑定不可用，系统不会回退到旧版本。";
    }
    if (caught.code === "point_not_in_stage") {
      return "这个知识点不属于当前阶段，请返回阶段路线重新选择。";
    }
    if (caught.code === "formal_relation_cycle") {
      return "课程路线存在冲突，系统已安全停止显示相邻知识点。";
    }
    if (
      ["role_scope_required", "active_enrollment_required"].includes(
        caught.code
      )
    ) {
      return "你暂时没有这个知识点的访问权限。";
    }
    if (caught.code === "school_final_legacy_pool_isolated") {
      return "旧期末题库已隔离，请从期末复习首页进入。已有作答记录仍保留。";
    }
    if (caught.code === "content_version_not_published") {
      return "课程内容尚未发布，暂时不能查看这个知识点。";
    }
  }
  return "暂时无法读取这个知识点，请检查网络后重试。";
}

function pointUrl(
  targetPointId: string,
  targetStageId = stageId.value
): string {
  let base =
    `/learn/points/${encodeURIComponent(targetPointId)}` +
    `?courseId=${encodeURIComponent(courseId.value ?? "")}` +
    `&stageId=${encodeURIComponent(targetStageId ?? "")}`;
  if (activePathType.value === "final_review") {
    base = `${base}&pathType=final_review`;
  } else if (activePathType.value === "exam_408") {
    base = `${base}&pathType=exam_408`;
  }
  return fromRemediation.value
    ? `${base}&from=remediation${practiceReturnUrl.value ? `&returnTo=${encodeURIComponent(practiceReturnUrl.value)}` : ""}`
    : base;
}

function stageUrl(): string {
  if (!stageId.value || !courseId.value) return "/learn/beginner";
  const base =
    `/learn/stages/${encodeURIComponent(stageId.value)}` +
    `?courseId=${encodeURIComponent(courseId.value)}`;
  return activePathType.value === "final_review"
    ? `${base}&pathType=final_review`
    : activePathType.value === "exam_408"
      ? `${base}&pathType=exam_408`
      : base;
}

function pathReturnUrl(): string {
  if (
    activePathType.value === "final_review" &&
    courseId.value &&
    !fromRemediation.value
  ) {
    return `/learn/final?courseId=${encodeURIComponent(courseId.value)}`;
  }
  if (activePathType.value === "exam_408" && courseId.value) {
    return `/learn/408?courseId=${encodeURIComponent(courseId.value)}`;
  }
  return stageId.value && courseId.value ? stageUrl() : "/learn/beginner";
}

function pathReturnLabel(): string {
  if (activePathType.value === "final_review" && !fromRemediation.value) {
    return "期末复习";
  }
  if (activePathType.value === "exam_408") {
    return "408 路径";
  }
  return stageId.value ? "阶段路线" : "初学路线";
}

const practiceUrl = computed(() => point.value ? {
  name: "practice",
  params: { stageId: point.value.stage_source_id },
  query: {
    courseId: point.value.course_id,
    version: point.value.content_version_id,
    mode: "stage",
    pathType: "exam_408"
  }
} : null);

function resetKnowledgePointScroll(): void {
  window.scrollTo({ left: 0, top: 0, behavior: "auto" });
}

function waitForPostPaint(): Promise<void> {
  if (typeof window.requestAnimationFrame !== "function") {
    return Promise.resolve();
  }
  return new Promise((resolve) => {
    window.requestAnimationFrame(() => {
      window.requestAnimationFrame(() => resolve());
    });
  });
}

async function persistPosition(generation: number): Promise<void> {
  if (
    !point.value ||
    !positionEventId.value ||
    teacherReviewOnline.value
  ) return;
  positionSaving.value = true;
  positionError.value = null;
  positionSaved.value = false;
  try {
    await saveLearningPosition(props.accessToken, {
      course_id: point.value.course_id,
      content_version_id: point.value.content_version_id,
      course_path_binding_id: point.value.course_path_binding_id,
      path_type: activePathType.value,
      stage_source_id: point.value.stage_source_id,
      knowledge_point_source_id: point.value.source_id,
      client_event_id: positionEventId.value
    });
    if (generation !== loadGeneration) return;
    positionSaved.value = true;
  } catch (caught) {
    if (generation !== loadGeneration) return;
    positionNeedsRefresh.value = caught instanceof ApiError && caught.code === "content_generation_changed";
    positionError.value = positionNeedsRefresh.value
      ? "课程内容已更新，请刷新本页后继续学习；旧位置不会写入新版本。"
      : "学习内容已显示，但最近位置暂未保存。你可以安全重试。";
  } finally {
    if (generation === loadGeneration) positionSaving.value = false;
  }
}

async function retryPosition(): Promise<void> {
  if (positionNeedsRefresh.value) {
    await loadPoint();
    return;
  }
  await persistPosition(loadGeneration);
}

async function loadPoint(preserveQaState = false): Promise<void> {
  positionNeedsRefresh.value = false;
  const generation = ++loadGeneration;
  launchFailed.value = false;
  helpBusy.value = false;
  helpNotice.value = "";
  const requestedFullPath = route.fullPath;
  if (!preserveQaState) point.value = null;
  pointVisible.value = false;
  positionEventId.value = null;
  positionSaving.value = false;
  positionError.value = null;
  positionSaved.value = false;
  if (!pointId.value || !courseId.value || !stageId.value) {
    loading.value = false;
    error.value = "这个知识点地址缺少课程或阶段信息，请返回路线重新进入。";
    return;
  }

  loading.value = true;
  error.value = null;
  underReview.value = false;
  try {
    const loaded = await loadKnowledgePoint(
      props.accessToken,
      pointId.value,
      courseId.value,
      stageId.value,
      activePathType.value
    );
    if (generation !== loadGeneration) return;
    point.value = loaded;
    pointVisible.value = true;
    emit("readerContext", { courseId: loaded.course_id, version: loaded.content_version_id, binding: loaded.course_path_binding_id ?? null });
    if (loaded.access_mode !== "teacher_review_online") {
      positionEventId.value = nextPositionEventId();
      await persistPosition(generation);
    }
  } catch (caught) {
    if (generation !== loadGeneration) return;
    pointVisible.value = false;
    underReview.value = caught instanceof ApiError && caught.code === "content_under_review";
    if (!underReview.value) error.value = errorText(caught);
  } finally {
    if (generation === loadGeneration) {
      loading.value = false;
      await nextTick();
      if (
        generation !== loadGeneration ||
        route.fullPath !== requestedFullPath
      ) return;
      if (!route.hash) {
        await waitForPostPaint();
        if (
          generation !== loadGeneration ||
          route.fullPath !== requestedFullPath
        ) return;
        resetKnowledgePointScroll();
      }
      if (route.hash.startsWith("#past-exam-") && pastExamPanel.value) {
        pastExamPanel.value.open = true;
      }
      if (route.hash) scrollToKnowledgePointHash(route.hash);
      notifyKnowledgePointRendered(requestedFullPath);
    }
  }
}

function refreshPointForQa(): void {
  void loadPoint(true);
}

watch(
  [() => route.fullPath.split("#")[0], () => props.refreshKey],
  () => loadPoint(false),
  { immediate: true }
);
// A late chapter can move a citation or a past question after the original scroll.
watch([() => route.hash, activeUnifiedLesson], async ([hash, lesson], [oldHash]) => {
  if (!pointVisible.value || !hash || (hash === oldHash && (!lesson || loading.value))) return;
  await nextTick();
  if (hash.startsWith("#past-exam-") && pastExamPanel.value) pastExamPanel.value.open = true;
  scrollToKnowledgePointHash(hash);
});
</script>

<template>
  <section class="learning-page fusion-reader" :data-course-id="courseId" :data-ui-version="point?.content_version_id" :class="{ 'exam408-reader': activePathType === 'exam_408', 'exam408-focused': focusedReading, 'editorial-reader': hasReadingLayers, 'cpu-reader':cpuReader }" :style="{ '--exam408-reading-size': `${readingFont}px` }" aria-labelledby="knowledge-point-title">
    <nav class="learning-breadcrumb" aria-label="学习位置">
      <RouterLink v-if="!hasReadingLayers" to="/learn">学习首页</RouterLink>
      <span v-if="!hasReadingLayers" aria-hidden="true">/</span>
      <RouterLink
        :data-action="
          activePathType === 'final_review' && !fromRemediation
            ? 'back-to-path'
            : 'back-to-roadmap'
        "
        :to="pathReturnUrl()"
      >
        {{ hasReadingLayers ? `← ${pathReturnLabel()}` : pathReturnLabel() }}
      </RouterLink>
      <template v-if="point && !hasReadingLayers">
        <span aria-hidden="true">/</span>
        <span aria-current="page">{{ topicLabel(point.name) }}</span>
      </template>
    </nav>

    <aside
      v-if="fromRemediation"
      class="remediation-return-notice"
      aria-label="补弱学习返回入口"
    >
      <RouterLink
        data-action="back-to-remediation"
        class="learning-link"
        :to="practiceReturnUrl ?? stageUrl()"
      >
        {{ practiceReturnUrl ? "返回原练习继续补弱" : "返回阶段继续补弱" }}
      </RouterLink>
    </aside>

    <LearningAccessNotice v-if="underReview" mode="content_under_review" :course-id="courseId" />
    <div v-if="error" class="learning-state learning-state-error" role="alert">
      <p>{{ error }}</p>
      <div class="learning-actions">
        <RouterLink
          :data-action="
            activePathType === 'final_review' && !fromRemediation
              ? 'back-to-path'
              : 'back-to-roadmap'
          "
          class="learning-link"
          :to="pathReturnUrl()"
        >
          返回{{ pathReturnLabel() }}
        </RouterLink>
        <button
          v-if="pointId && courseId && stageId"
          type="button"
          :disabled="loading"
          @click="loadPoint(true)"
        >
          重新读取
        </button>
      </div>
    </div>

    <p v-if="loading && !pointVisible" class="learning-state" aria-live="polite">
      正在读取知识点与相邻学习位置…
    </p>

    <div v-if="point" v-show="pointVisible" class="knowledge-point-content" @click.capture="revealBeforeJump">
      <header class="knowledge-point-hero fusion-lesson-hero">
        <CourseCharacter v-if="!cpuReader" class="lesson-character" :variant="activePathType === 'exam_408' ? 'memory' : 'cpu'" />
        <div class="fusion-lesson-intro">
          <p class="eyebrow">{{ point.chapter }}<span v-if="cpuReader && !teacherReviewOnline && positionSaved && !positionError" role="status" class="cpu-saved">学习位置已保存</span></p>
          <h2 id="knowledge-point-title" tabindex="-1">{{ hasReadingLayers ? point.name : topicLabel(point.name) }}</h2>
          <details v-if="cpuReader" class="cpu-guide" data-ui-key="cpu-guide">
            <summary>目标与前置</summary>
            <div>
              <p v-if="point.learning_objective"><b>本课目标</b>　{{ point.learning_objective }}</p>
              <p v-if="point.aliases.length || topicLabel(point.name)!==point.name"><b>完整名称与别名</b>　{{ [point.name,...point.aliases].join('、') }}</p>
              <div v-for="previous in point.learning_order.required_predecessors" :key="previous.source_id">
                <b>需要先掌握</b>　<RouterLink :to="pointUrl(previous.source_id)">{{ topicLabel(previous.name) }}</RouterLink>
              </div>
              <div v-if="point.learning_order.recommended_predecessor">
                <b>建议接着学</b>　<RouterLink :to="pointUrl(point.learning_order.recommended_predecessor.source_id)">{{ topicLabel(point.learning_order.recommended_predecessor.name) }}</RouterLink>
              </div>
              <div v-for="item in point.prerequisites" :key="'remedy-'+item.source_id">
                <p>{{ item.explanation }}</p>
                <RouterLink :to="prerequisiteUrl(item.source_id,item.stage_source_id)">补学「{{ topicLabel(item.name) }}」再回来 →</RouterLink>
              </div>
            </div>
          </details>
          <details
            v-else-if="!hasReadingLayers && (point.aliases.length || topicLabel(point.name) !== point.name)"
            class="knowledge-point-aliases"
            aria-label="规范别名"
          >
            <summary>完整名称与别名</summary>
            <ul>
              <li v-if="topicLabel(point.name) !== point.name">{{ point.name }}</li>
              <li v-for="alias in point.aliases" :key="alias">{{ alias }}</li>
            </ul>
          </details>
          <template v-if="!studioEnabled || !cpuReader">
            <a v-if="!hasReadingLayers && (activePathType === 'exam_408' || point.teaching_blocks.length)" :class="cpuReader ? 'cpu-read-link' : 'fusion-begin-reading'" :href="collapsedA2 ? '#a2-lesson' : '#fusion-lesson-body'">开始阅读 <span aria-hidden="true">↓</span></a>
            <a v-if="cpuReader && activePathType==='beginner' && heroExample" class="fusion-explore-link cpu-read-link" href="#fusion-worked-title">例题推演 <span aria-hidden="true">↓</span></a>
          </template>
        </div>
        <details v-if="showSchedulingLab" class="exam408-scheduling-lab fusion-hero-object" data-ui-key="lesson-hero" :open="heroExpanded" @toggle="heroExpanded = ($event.target as HTMLDetailsElement).open">
          <summary>动手实验 · 比较 SJF 与 SRTF 的每次选择</summary>
          <p>单 CPU，A (0,7) · B (2,4) · C (4,1)。括号内依次为到达时刻与运行时长。无 I/O，忽略切换开销。实验不计分。</p>
          <SchedulingTrace lesson @inspect="exampleQuestion=$event" />
        </details>
        <details v-else-if="!cpuReader && !hasReadingLayers && heroExample" class="fusion-hero-object" data-ui-key="lesson-hero" :open="heroExpanded" @toggle="heroExpanded = ($event.target as HTMLDetailsElement).open">
          <summary>例题推演</summary>
          <a class="fusion-explore-link" :href="`#teaching-block-${heroExample.source_id}`">进入例题 →</a>
        </details>
        <span v-else-if="!cpuReader && !hasReadingLayers" class="position-badge">阶段内第 {{ point.position }} 项</span>
      </header>

      <Exam408ReadingTools
        v-if="!hasReadingLayers && (activePathType === 'exam_408' || point.teaching_blocks.length)"
        :pilot="cpuReader"
        :a2-lesson="collapsedA2"
        :has-questions="point.past_exam_questions.length > 0 && (!cpuReader || !teacherReviewOnline)"
        :has-qa="!teacherReviewOnline"
        :has-worked="collapsedA2 ? !!activeUnifiedLesson?.guided_predictions.length : hasWorkedExample"
        :has-checkpoints="hasCheckpoint"
        @change="(size, focused) => { readingFont = size; focusedReading = focused; }"
      />

      <LearningAccessNotice v-if="point.access_mode === 'review_qa'" mode="review_qa" />
      <aside
        v-if="teacherReviewOnline"
        class="teacher-review-banner"
        data-review-mode="teacher_review_online"
        role="status"
      >
        <strong>线上审核版 · 只读</strong>
        <p>
          本页供逐课审核，不记录进度，不开放答疑或测试。
        </p>
      </aside>

      <div
        v-if="!teacherReviewOnline && positionError"
        class="position-state position-state-warning"
        role="status"
      >
        <p>{{ positionError }}</p>
        <button
          type="button"
          data-action="retry-position"
          :disabled="positionSaving"
          @click="retryPosition"
        >
          {{ positionSaving ? "保存中…" : positionNeedsRefresh ? "刷新课程内容" : "重试保存位置" }}
        </button>
      </div>
      <p
        v-else-if="!teacherReviewOnline && positionSaved && !hasReadingLayers && !cpuReader"
        class="position-state"
        role="status"
      >
        学习位置已保存
      </p>

      <template v-if="!cpuReader">
      <component :is="hasReadingLayers ? 'details' : 'article'"
        v-if="
          point.learning_order.required_predecessors.length ||
          point.learning_order.recommended_predecessor
        "
        class="learning-order-card"
        aria-labelledby="learning-order-title"
      >
        <summary v-if="hasReadingLayers" id="learning-order-title">前置知识</summary>
        <h3 v-else id="learning-order-title">前置知识</h3>
        <div
          v-if="point.learning_order.required_predecessors.length"
          class="learning-order-row"
        >
          <span>需要先掌握</span>
          <ul class="learning-order-point-list">
            <li
              v-for="predecessor in point.learning_order.required_predecessors"
              :key="predecessor.source_id"
            >
              <RouterLink :to="pointUrl(predecessor.source_id)">
                {{ topicLabel(predecessor.name) }}
              </RouterLink>
            </li>
          </ul>
        </div>
        <div
          v-if="point.learning_order.recommended_predecessor"
          class="learning-order-row"
        >
          <span>建议从这里接着学</span>
          <RouterLink
            :to="pointUrl(point.learning_order.recommended_predecessor.source_id)"
          >
            {{ topicLabel(point.learning_order.recommended_predecessor.name) }}
          </RouterLink>
        </div>
      </component>

      <details v-if="point.prerequisites?.length" class="learning-section" data-ui-key="lesson-prerequisites">
        <summary class="fold-summary">卡住了？先补一个前置</summary>
        <div v-for="item in point.prerequisites" :key="item.source_id">
          <h3>{{ topicLabel(item.name) }}</h3><p>{{ item.explanation }}</p>
          <RouterLink :to="prerequisiteUrl(item.source_id, item.stage_source_id)">看这一个知识点 →</RouterLink>
        </div>
      </details>

      <article
        v-if="point.learning_objective && !hasReadingLayers"
        class="learning-objective-card"
        aria-labelledby="learning-objective-title"
      >
        <h3 id="learning-objective-title">本课目标</h3>
        <p class="learning-objective-text">{{ point.learning_objective }}</p>
      </article>
      </template>

      <section v-if="lessonReturnUrl" class="continue-panel">
        <p>补齐这一点后，回到刚才的题继续。作答草稿仍保留在当前标签页。</p>
        <RouterLink :to="lessonReturnUrl" class="learning-link">回到原题 →</RouterLink>
      </section>

      <aside v-if="pointVisible && !teacherReviewOnline && checkpointContext && (openLessonHelp || openAgentMode)"
        class="lesson-agent-bar" data-lesson-agent-bar aria-label="本课 AI 助教快捷入口">
        <strong>本课 AI 助教</strong>
        <button type="button" :disabled="helpBusy" @click="launchForLesson('chat')">就本课问助教</button>
        <button type="button" :disabled="helpBusy" @click="launchForLesson('picture')">拍照批改作业</button>
        <button type="button" :disabled="helpBusy" @click="launchForLesson('tools')">一起推演验算</button>
        <span v-if="launchFailed" role="status">暂时无法打开助教，请稍后再试或点击右上角「问助教」。</span>
      </aside>
      <ProcessUnitLesson v-if="isUnifiedLesson" :key="point.source_id" :lesson-id="point.source_id"
        :lesson-data="activeUnifiedLesson" :path-lens="activePathType"
        :can-request-help="Boolean(checkpointContext)" :help-busy="helpBusy" :help-notice="helpNotice"
        :reveal-explanation-key="revealExplanationKey" @request-help="handleA2Help" />
      <section id="formal-checkpoints" :class="{ 'a2-hide-exposition': collapsedA2 }">
        <TeachingBlockRenderer
          v-if="(!isUnifiedLesson && activePathType === 'exam_408') || point.teaching_blocks.length"
          id="fusion-lesson-body"
          tabindex="-1"
          :access-token="props.accessToken"
          :blocks="displayedTeachingBlocks"
          :dispatch-lab="cpuReader && point.source_id === 'KP-03-007' && activePathType==='beginner' && !teacherReviewOnline"
          @inspect-dispatch="exampleQuestion=$event"
          :path-type="activePathType"
          :interactive-examples="true"
          :fusion-sections="true"
          :focused="focusedReading"
          :reading-hash="route.hash"
          :checkpoint-scope="!teacherReviewOnline ? `${point.course_id}:${point.content_version_id}:${point.source_id}:${activePathType}` : undefined"
          :checkpoint-context="checkpointContext"
        >
          <template v-if="hasReadingLayers" #reading-tools>
            <Exam408ReadingTools compact :has-questions="point.past_exam_questions.length > 0" :has-qa="!teacherReviewOnline" @change="(size, focused) => { readingFont = size; focusedReading = focused; }" />
          </template>
        </TeachingBlockRenderer>
      </section>

      <LessonContentFeedback v-if="!teacherReviewOnline && point.course_path_binding_id && stageId"
        :access-token="accessToken" :context="{
          course_id: point.course_id, content_version_id: point.content_version_id,
          course_path_binding_id: point.course_path_binding_id, path_type: activePathType,
          stage_source_id: stageId, knowledge_point_source_id: point.source_id
        }" :blocks="point.teaching_blocks" />
      <aside v-if="activePathType === 'exam_408' && !teacherReviewOnline && practiceUrl" class="exam408-practice-bridge">
        <div><h3>本课练习</h3><p>作答保存到账号，做错后可回到本课补学。</p></div>
        <div class="exam408-practice-links">
          <RouterLink :to="practiceUrl" class="learning-link" data-action="practice-this-408-lesson">进入本课练习 →</RouterLink>
          <RouterLink :to="{ path: '/learn/mistakes', query: { courseId: point.course_id, pathType: 'exam_408' } }">回看我的 408 错题</RouterLink>
        </div>
      </aside>

      <details data-fold-section="practice-review-title"
        v-if="teacherReviewOnline && point.review_practice_questions.length"
        class="practice-review-section"
        aria-labelledby="practice-review-title"
      >
        <summary class="fold-summary"><h3 id="practice-review-title">
            本课 {{ point.review_practice_questions.length }} 道原创题
          </h3></summary>
        <header class="practice-review-section-heading">
          <p class="route-kicker">配套题池审核</p>

          <p>
            这里只供老师逐题检查，答案默认折叠且不会产生作答记录。学生通过正式阶段测试完成这批题。
          </p>
        </header>
        <PracticeQuestionReviewCard
          v-for="question in point.review_practice_questions"
          :key="question.source_id"
          :question="question"
          :review-mode="true"
        />
      </details>

      <details data-fold-section="course-question-review-title"
        v-if="teacherReviewOnline && point.review_course_questions?.length"
        class="practice-review-section"
        aria-labelledby="course-question-review-title"
        data-course-question-review
      >
        <summary class="fold-summary"><h3 id="course-question-review-title">本课配套习题 · 逐题审核 <small class="fold-count">{{ point.review_course_questions?.length }} 题</small></h3></summary>
        <header class="practice-review-section-heading">

          <p>可以展开答案与解析检查内容；这里的浏览不会产生作答或成绩。</p>
        </header>
        <article v-for="question in point.review_course_questions" :key="question.source_id" class="practice-review-card">
          <p>{{ question.source_type }} · {{ question.question_type }}</p>
          <h4 class="course-review-text">{{ question.prompt }}</h4>
          <ul v-if="Object.keys(question.options).length" class="past-exam-options">
            <li v-for="(option, key) in question.options" :key="key">{{ key }}. {{ option }}</li>
          </ul>
          <p v-else-if="question.option_text" class="course-review-text">{{ question.option_text }}</p>
          <p v-else-if="question.question_type.includes('选择')" role="note">这道题未附选项，请核对原题后再用于练习。</p>
          <details class="practice-review-answer">
            <summary>展开标准答案与解析</summary>
            <p class="course-review-text"><strong>标准答案：</strong>{{ question.standard_answer ?? '尚未提供，请核对课程资料。' }}</p>
            <p class="course-review-text">{{ question.explanation ?? '尚未提供解析，请记录为内容问题。' }}</p>
          </details>
        </article>
      </details>

      <details data-fold-section="past-exam-section-title"
        ref="pastExamPanel"
        v-if="activePathType === 'exam_408' && point.past_exam_questions.length"
        class="past-exam-section"
        aria-labelledby="past-exam-section-title"
      >
        <summary class="fold-summary"><h3 id="past-exam-section-title" tabindex="-1">历年真题 <small class="fold-count">{{ point.past_exam_questions.length }} 题</small></h3></summary>
        <header class="past-exam-section-heading">

          <p>
            题设据标注资料整理，解析为本站原创。综合题自查，争议题不判对错；课内练习不记正式成绩。
          </p>
        </header>
        <PastExamQuestionCard
          v-for="question in point.past_exam_questions"
          :key="question.source_id"
          :question="question"
          :access-token="accessToken"
        />
      </details>

      <article
        v-if="
          !isUnifiedLesson && activePathType !== 'exam_408' &&
          !point.teaching_blocks.length &&
          point.beginner_explanation
        "
        class="beginner-explanation-card"
        aria-labelledby="beginner-explanation-title"
      >
        <h3 id="beginner-explanation-title">{{ topicLabel(point.name) }}是什么？</h3>
        <p class="beginner-explanation-text">
          {{ point.beginner_explanation }}
        </p>
        <p class="content-provenance">
          <span>内容版本 {{ point.content_version_label }}</span>
          <span>来源：{{ sourceLabel }}</span>
        </p>
      </article>
      <article
        v-else-if="!isUnifiedLesson && activePathType !== 'exam_408' && !point.teaching_blocks.length"
        class="beginner-explanation-card content-unavailable"
      >
        <p class="route-kicker">讲解暂未开放</p>
        <h3>当前版本还没有可展示的通俗讲解</h3>
        <p>系统不会用未通过内容冒充正式讲解，请先继续查看学习路线。</p>
      </article>

      <article
        v-if="
          !isUnifiedLesson && activePathType !== 'exam_408' &&
          !point.teaching_blocks.length &&
          point.reinforcement_explanation
        "
        class="reinforcement-explanation-card"
        aria-labelledby="reinforcement-explanation-title"
      >
        <h3 id="reinforcement-explanation-title">
          课程讲解
        </h3>
        <p class="reinforcement-explanation-text">
          {{ point.reinforcement_explanation }}
        </p>
        <p class="content-provenance">
          <span>内容版本 {{ point.content_version_label }}</span>
          <span>来源：{{ sourceLabel }}</span>
        </p>
      </article>
      <article
        v-else-if="!isUnifiedLesson && activePathType !== 'exam_408' && !point.teaching_blocks.length"
        class="reinforcement-explanation-card content-unavailable"
      >
        <p class="route-kicker">课程巩固内容暂未开放</p>
        <h3>当前版本还没有可展示的课程巩固讲解</h3>
        <p>系统会保留已有通俗讲解，但不会临时拼接其他版本的课程内容。</p>
      </article>

      <article
        v-if="point.confusable_points.length"
        class="confusable-points-card"
        aria-labelledby="confusable-points-title"
      >
        <h3 id="confusable-points-title">易混概念</h3>
        <p class="relation-guidance">提醒比较，不代表学习先后。</p>
        <ul class="confusable-point-list">
          <li
            v-for="item in point.confusable_points"
            :key="`${item.name}:${item.comparison_version}`"
          >
            <p class="comparison-pair">{{ topicLabel(point.name) }} ↔ {{ topicLabel(item.name) }}</p>
            <section class="comparison-core">
              <span>核心区别</span>
              <p>{{ item.core_difference }}</p>
            </section>
            <div class="comparison-breakdown">
              <section>
                <span>当前概念 · {{ topicLabel(point.name) }}</span>
                <p>{{ item.current_point_explanation }}</p>
              </section>
              <section>
                <span>对照概念 · {{ topicLabel(item.name) }}</span>
                <p>{{ item.counterpart_explanation }}</p>
              </section>
            </div>
            <section class="comparison-judgment">
              <span>做题时这样判断</span>
              <p>{{ item.judgment_tip }}</p>
            </section>
            <p class="comparison-source">
              <span>{{ item.source_reference }}</span>
              <span>辨析版本 {{ item.comparison_version }}</span>
            </p>
          </li>
        </ul>
      </article>

      <h3 v-if="activePathType === 'exam_408' && !teacherReviewOnline" id="exam408-qa-anchor" tabindex="-1" class="exam408-qa-anchor">课程答疑</h3>
      <KnowledgePointQaCard
        v-if="!teacherReviewOnline"
        :id="activePathType === 'exam_408' ? undefined : 'exam408-qa-anchor'"
        tabindex="-1"
        :access-token="props.accessToken"
        :course-id="point.course_id"
        :content-version-id="point.content_version_id"
        :course-path-binding-id="point.course_path_binding_id"
        :stage-source-id="point.stage_source_id"
        :point-source-id="point.source_id"
        :point-name="point.name"
        :path-type="activePathType"
        @refresh-point="refreshPointForQa"
      />

      <nav class="point-neighbors" aria-label="相邻知识点">
        <RouterLink
          v-if="point.previous_point"
          data-action="previous-point"
          :to="pointUrl(point.previous_point.source_id)"
        >
          <span>← 上一项</span>
          <strong>{{ topicLabel(point.previous_point.name) }}</strong>
        </RouterLink>
        <RouterLink
          v-else-if="point.previous_lesson"
          data-action="previous-lesson"
          :to="pointUrl(
            point.previous_lesson.point_source_id,
            point.previous_lesson.stage_source_id
          )"
        >
          <span>← 上一课</span>
          <strong>{{ topicLabel(point.previous_lesson.name) }}</strong>
        </RouterLink>
        <span v-else class="neighbor-placeholder">这是本章第一课</span>

        <RouterLink
          v-if="point.next_point"
          data-action="next-point"
          :to="pointUrl(point.next_point.source_id)"
        >
          <span>下一项 →</span>
          <strong>{{ topicLabel(point.next_point.name) }}</strong>
        </RouterLink>
        <RouterLink
          v-else-if="point.next_lesson"
          data-action="next-lesson"
          :to="pointUrl(
            point.next_lesson.point_source_id,
            point.next_lesson.stage_source_id
          )"
        >
          <span>下一课 →</span>
          <strong>{{ topicLabel(point.next_lesson.name) }}</strong>
        </RouterLink>
        <span v-else class="neighbor-placeholder">这是本章最后一课</span>
      </nav>
      <details v-if="!sharedHelp" class="knowledge-point-context learning-context-details" data-ui-key="lesson-version">
        <summary>课程信息与版本</summary><p>{{ point.chapter }} · {{ point.learning_unit ?? '暂未分组' }} · {{ point.content_version_label }}</p>
        <p v-if="point.mastery_requirement">掌握要求：{{ point.mastery_requirement }}</p>
        <p v-if="point.teaching_scope">课程范围：{{ point.teaching_scope === 'full_operating_system_course' ? '操作系统全课程' : point.teaching_scope }}</p>
      </details>
    </div>
  </section>
</template>

<style scoped>
.lesson-agent-bar {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
  padding: 10px 12px;
  margin-block: 16px;
  border-radius: 12px;
  background: #f3f5ff;
  color: var(--ink);
  font-size: 14px;
}
.lesson-agent-bar strong { margin-inline: 4px auto; }
.lesson-agent-bar button {
  min-height: 44px;
  padding: 6px 12px;
  border-radius: 9px;
  background: var(--panel);
  border: 1px solid #c7cfeb;
  color: var(--accent);
  font: inherit;
  font-weight: 600;
  cursor: pointer;
}
.lesson-agent-bar button:hover:enabled { border-color: var(--accent); }
.lesson-agent-bar [role=status] { flex-basis: 100%; }
@media (max-width: 620px) {
  .lesson-agent-bar strong { flex-basis: 100%; }
  .lesson-agent-bar button { flex: 1 0 auto; padding-inline: 8px; }
}
#formal-checkpoints:not(.a2-hide-exposition) { display:contents }
#formal-checkpoints.a2-hide-exposition :deep(.lesson-reading-tabs),
#formal-checkpoints.a2-hide-exposition :deep([data-block-kind="exposition"]:not([data-dispatch-lab])),
#formal-checkpoints.a2-hide-exposition :deep(.fusion-reading-section:not(:has([data-block-kind="checkpoint"], [data-dispatch-lab]))) { display:none }
#formal-checkpoints.a2-hide-exposition :deep(.fusion-section-title > span) { display:none }
#formal-checkpoints.a2-hide-exposition :deep(.fusion-reading-section) {
  background:#fff; border:1px solid #dfe3f0; border-radius:18px;
  padding:clamp(14px, 3vw, 26px); margin:20px 0;
}
#formal-checkpoints.a2-hide-exposition :deep(.fusion-section-title) {
  color:#1e233b; border-bottom:1px solid #e6e9f4; padding-bottom:10px;
  margin:0 0 14px; font-size:clamp(19px, 2.5vw, 22px);
}
#formal-checkpoints.a2-hide-exposition :deep(.fusion-checkpoint-note) {
  color:#4b567a; font-size:14px; font-weight:600; margin:0 0 10px;
}
#formal-checkpoints.a2-hide-exposition :deep(.teaching-checkpoint-options strong) { color:#2845ce }
#formal-checkpoints.a2-hide-exposition :deep(.teaching-checkpoint-answer) {
  border:1px solid #d5dcf2; border-radius:12px; background:#fafbff;
}
#formal-checkpoints.a2-hide-exposition :deep(.teaching-checkpoint-answer summary) {
  color:#2845ce; font-weight:650; min-height:44px;
}
.course-review-text { white-space: pre-wrap; overflow-wrap: anywhere; }
</style>
