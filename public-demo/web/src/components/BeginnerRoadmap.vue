<script setup lang="ts">
import { stageTopics, topicLabel } from "../learningLabels";
import { computed, ref, watch } from "vue";
import { useRoute } from "vue-router";
import LearningAccessNotice from "./LearningAccessNotice.vue";
import CourseSearch from "./CourseSearch.vue";
import TopicLines from "./TopicLines.vue";
import { findSections, suggestedTopics } from "../courseSearch";
import { studioEnabled } from "../motionStudio";
import { learningAccessMode, learningWritesAllowed } from "./learningAccess";
import {
  ApiError,
  loadLearningOverview,
  loadStageRoadmap,
  type LearningOverview,
  type LearningStageOverview,
  type RoadmapEdge,
  type StageRoadmap
} from "../api";
import { stageProgressState } from "./stageTest";
import type { StageTestLaunchStage } from "./stageTest";

const props = defineProps<{ accessToken: string; refreshKey: number }>();
const emit = defineEmits<{
  startTest: [course: LearningOverview, stage: StageTestLaunchStage];
}>();

const route = useRoute();
const currentCourse = ref<LearningOverview | null>(null);
const roadmap = ref<StageRoadmap | null>(null);
const loading = ref(false);
const error = ref<string | null>(null);
const underReview = ref(false);
const canWrite = computed(() => learningWritesAllowed(currentCourse.value));
let loadGeneration = 0;

const stageId = computed(() => {
  const value = route.params.stageId;
  return typeof value === "string" ? value : null;
});
const requestedCourseId = computed(() => {
  const value = route.query.courseId;
  return typeof value === "string" ? value : null;
});
const stageMode = computed(() => stageId.value !== null);
const activePathType = computed<"beginner" | "final_review" | "exam_408">(() => {
  if (route.query.pathType === "final_review") return "final_review";
  if (route.query.pathType === "exam_408") return "exam_408";
  return "beginner";
});
const pathHomeUrl = computed(() => {
  if (activePathType.value === "final_review") {
    const courseId = currentCourse.value?.course_id ?? requestedCourseId.value;
    return courseId
      ? `/learn/final?courseId=${encodeURIComponent(courseId)}`
      : "/learn/final";
  }
  if (activePathType.value === "exam_408") {
    const courseId = currentCourse.value?.course_id ?? requestedCourseId.value;
    return courseId
      ? `/learn/408?courseId=${encodeURIComponent(courseId)}`
      : "/learn/408";
  }
  const courseId = currentCourse.value?.course_id;
  return courseId
    ? `/learn/beginner?courseId=${encodeURIComponent(courseId)}`
    : "/learn/beginner";
});
const pathLabel = computed(() =>
  activePathType.value === "final_review"
    ? "期末复习"
    : activePathType.value === "exam_408"
      ? "408 路径"
      : "初学路线"
);

const stageGroups = computed(() => {
  const groups = new Map<
    string,
    {
      chapter: string;
      chapterOrder: number | null;
      stages: LearningStageOverview[];
    }
  >();
  const stages = [...(currentCourse.value?.stages ?? [])].sort(
    (left, right) =>
      (left.chapter_order ?? Number.MAX_SAFE_INTEGER) -
        (right.chapter_order ?? Number.MAX_SAFE_INTEGER) ||
      left.stage_order - right.stage_order ||
      left.source_id.localeCompare(right.source_id)
  );
  for (const stage of stages) {
    const existing = groups.get(stage.chapter);
    if (existing) {
      existing.stages.push(stage);
    } else {
      groups.set(stage.chapter, {
        chapter: stage.chapter,
        chapterOrder: stage.chapter_order,
        stages: [stage]
      });
    }
  }
  return [...groups.values()];
});

const search = ref("");
watch([requestedCourseId, stageId, () => props.accessToken], () => { search.value = ""; });
const searchable = computed(() => stageGroups.value.flatMap(group => group.stages.map((stage,index) => ({
  stage, number:index+1, chapter:stage.chapter, topics:[stage.objective,...stageTopics(stage.objective)]
}))));
const suggestions = computed(() => suggestedTopics(searchable.value.flatMap(item=>[item.chapter,...item.topics])));
const results = computed(() => findSections(searchable.value,search.value));

// Merge only a complete ordered match. An independent learning objective stays above the route.
const pointTitles = computed(() => {
  const current = roadmap.value;
  if (!studioEnabled || !current) return;
  const topics = stageTopics(current.stage.objective);
  const points = current.segments.flatMap(segment => segment.points);
  if (!points.length || topics.length !== points.length || !points.every((point,i) =>
    topicLabel(point.name) === topicLabel(topics[i])
  )) return;
  return new Map(points.map((point,i) => [point.source_id, topics[i]]));
});
const firstPointId = computed(
  () => roadmap.value?.ordered_source_ids[0] ?? null
);
const confusableEdges = computed(
  () => roadmap.value?.edges.filter((edge) => edge.kind === "confusable") ?? []
);
const currentSectionNumber = computed(() => {
  const currentStage = roadmap.value?.stage;
  if (!currentStage) return null;
  const chapterStages = [...(currentCourse.value?.stages ?? [])]
    .filter((stage) => stage.chapter === currentStage.chapter)
    .sort(
      (left, right) =>
        left.stage_order - right.stage_order ||
        left.source_id.localeCompare(right.source_id)
    );
  const sectionIndex = chapterStages.findIndex(
    (stage) => stage.source_id === currentStage.source_id
  );
  return sectionIndex >= 0 ? sectionIndex + 1 : currentStage.stage_order;
});

function errorText(caught: unknown): string {
  if (caught instanceof ApiError) {
    if (caught.code === "formal_relation_cycle") {
      return "课程路线存在相互冲突的正式先后关系，系统已安全停止生成路线。";
    }
    if (
      ["role_scope_required", "active_enrollment_required"].includes(
        caught.code
      )
    ) {
      return "你暂时没有这门课程的访问权限，请返回学习首页。";
    }
    if (caught.code === "content_version_not_published") {
      return "课程内容尚未发布，暂时不能查看路线。";
    }
    if (caught.code === "stage_not_found") {
      return "没有找到这个学习阶段，请返回初学路线重新选择。";
    }
  }
  if (caught instanceof Error && caught.message === "course_context_required") {
    return "这个阶段地址缺少课程信息，请返回初学路线重新进入。";
  }
  if (caught instanceof Error && caught.message === "course_unavailable") {
    return "当前没有可用的初学课程。";
  }
  return "暂时无法读取学习路线，请检查网络后重试。";
}

function stageState(stage: LearningStageOverview): string {
  const state = stageProgressState(stage);
  if (state === "in_progress") return "测试进行中";
  if (state === "passed") return "已通过";
  if (state === "exhausted") return "重测机会已用完";
  if (state === "retryable") return `已尝试 ${stage.attempts_used} 次`;
  return "未开始";
}

function stageTestActionLabel(stage: LearningStageOverview): string {
  const state = stageProgressState(stage);
  if (state === "in_progress") return "继续未完成的测试";
  if (state === "passed") return "该阶段已通过";
  if (state === "exhausted") return "重测机会已用完";
  if (state === "retryable") return "继续补弱或重测";
  return "开始阶段测试";
}

function edgeBetween(fromId: string, toId: string): RoadmapEdge | null {
  return (
    roadmap.value?.edges.find(
      (edge) =>
        (edge.kind === "formal" || edge.kind === "recommended") &&
        edge.from_source_id === fromId &&
        edge.to_source_id === toId
    ) ?? null
  );
}

function edgeLabel(edge: RoadmapEdge | null): string {
  return edge?.kind === "formal" ? "必须先学" : "建议接着学";
}

const orderedSegments = computed(() => new Set(roadmap.value?.segments.filter(({points}) =>
  studioEnabled && points.length > 2 && points.every((point,i) =>
    i === 0 || edgeBetween(points[i-1].source_id,point.source_id)?.kind !== "formal")
)));

function pointName(sourceId: string): string {
  for (const segment of roadmap.value?.segments ?? []) {
    const point = segment.points.find(
      (candidate) => candidate.source_id === sourceId
    );
    if (point) return point.name;
  }
  return "相关知识点";
}

function segmentEdge(segmentIndex: number): RoadmapEdge | null {
  const segments = roadmap.value?.segments ?? [];
  const currentPoints = segments[segmentIndex]?.points ?? [];
  const nextPoints = segments[segmentIndex + 1]?.points ?? [];
  const fromPoint = currentPoints[currentPoints.length - 1];
  const toPoint = nextPoints[0];
  if (!fromPoint || !toPoint) return null;
  return edgeBetween(fromPoint.source_id, toPoint.source_id);
}

function pointUrl(pointId: string): string {
  const courseId = currentCourse.value?.course_id ?? requestedCourseId.value ?? "";
  const currentStageId = roadmap.value?.stage.source_id ?? stageId.value ?? "";
  const base =
    `/learn/points/${encodeURIComponent(pointId)}` +
    `?courseId=${encodeURIComponent(courseId)}` +
    `&stageId=${encodeURIComponent(currentStageId)}`;
  return activePathType.value === "final_review"
    ? `${base}&pathType=final_review`
    : activePathType.value === "exam_408"
      ? `${base}&pathType=exam_408`
      : base;
}

function stageUrl(targetStageId: string): string {
  const courseId = currentCourse.value?.course_id ?? requestedCourseId.value ?? "";
  const base =
    `/learn/stages/${encodeURIComponent(targetStageId)}` +
    `?courseId=${encodeURIComponent(courseId)}`;
  return activePathType.value === "final_review"
    ? `${base}&pathType=final_review`
    : activePathType.value === "exam_408"
      ? `${base}&pathType=exam_408`
      : base;
}

function startCurrentStageTest(): void {
  if (!currentCourse.value || !roadmap.value || !canWrite.value || loading.value) return;
  const state = stageProgressState(roadmap.value.stage);
  if (state === "passed" || state === "exhausted") return;
  const launchStage: StageTestLaunchStage =
    activePathType.value === "beginner"
      ? roadmap.value.stage
      : {
          ...roadmap.value.stage,
          pathType: activePathType.value,
          coursePathBindingId: roadmap.value.course_path_binding_id,
          firstPointSourceId: firstPointId.value ?? undefined
        };
  emit("startTest", {
    ...currentCourse.value, content_version_id: roadmap.value.content_version_id
  }, launchStage);
}

async function loadRoute(): Promise<void> {
  loading.value = true;
  error.value = null;
  underReview.value = false;
  const generation = ++loadGeneration;
  try {
    if (stageId.value !== null && requestedCourseId.value === null) {
      throw new Error("course_context_required");
    }

    const overviewRequest = loadLearningOverview(props.accessToken);
    const roadmapRequest =
      stageId.value === null || requestedCourseId.value === null
        ? null
        : loadStageRoadmap(
            props.accessToken,
            stageId.value,
            requestedCourseId.value,
            activePathType.value
          );
    const [overview, loadedRoadmap] = await Promise.all([
      overviewRequest,
      roadmapRequest
    ]);
    const course =
      overview.find(
        (candidate) => candidate.course_id === requestedCourseId.value
      ) ?? overview.find((candidate) => candidate.available_paths.includes("beginner"));
    if (!course) throw new Error("course_unavailable");
    if (generation !== loadGeneration) return;
    if (learningAccessMode(course) === "content_under_review") {
      currentCourse.value = course;
      roadmap.value = null;
      underReview.value = true;
      return;
    }

    currentCourse.value =
      activePathType.value === "exam_408" && loadedRoadmap
        ? {
            ...course,
            content_version_id: loadedRoadmap.content_version_id
          }
        : course;
    roadmap.value = loadedRoadmap;
  } catch (caught) {
    if (generation !== loadGeneration) return;
    currentCourse.value = null;
    roadmap.value = null;
    underReview.value = caught instanceof ApiError && caught.code === "content_under_review";
    if (!underReview.value) error.value = errorText(caught);
  } finally {
    if (generation === loadGeneration) {
      loading.value = false;
    }
  }
}

watch(
  () => [route.fullPath, props.refreshKey],
  loadRoute,
  { immediate: true }
);
</script>

<template>
  <section class="learning-page" :data-course-id="currentCourse?.course_id" :data-ui-version="currentCourse?.content_version_id" aria-labelledby="roadmap-title">
    <nav class="learning-breadcrumb" aria-label="学习位置">
      <RouterLink to="/learn">学习首页</RouterLink>
      <span aria-hidden="true">/</span>
      <RouterLink
        data-action="back-to-path"
        :to="pathHomeUrl"
      >
        {{ pathLabel }}
      </RouterLink>
      <template v-if="stageMode && roadmap">
        <span aria-hidden="true">/</span>
        <span aria-current="page">第 {{ currentSectionNumber }} 节</span>
      </template>
    </nav>

    <header class="learning-page-heading">
      <div>
        <h2 id="roadmap-title">
          {{ stageMode && roadmap ? roadmap.stage.chapter : "初学者完整课程路线" }}
        </h2>
        <TopicLines v-if="stageMode && roadmap && !pointTitles" class="route-topics route-topics-heading" aria-label="本节知识点"
          :items="stageTopics(roadmap.stage.objective)" />
        <p v-else-if="!stageMode">按章节学习，展开小节查看知识点。</p>
      </div>
      <button type="button" :disabled="loading" @click="loadRoute">
        {{ loading ? "读取中…" : "刷新路线" }}
      </button>
    </header>

    <LearningAccessNotice v-if="underReview" mode="content_under_review" :course-id="requestedCourseId" />
    <LearningAccessNotice v-else-if="currentCourse && !loading" :mode="learningAccessMode(currentCourse)" />
    <div v-if="error" class="learning-state learning-state-error" role="alert">
      <p>{{ error }}</p>
      <div class="learning-actions">
        <RouterLink class="learning-link" to="/learn/beginner">
          返回初学路线
        </RouterLink>
        <button type="button" :disabled="loading" @click="loadRoute">
          重新读取
        </button>
      </div>
    </div>

    <p
      v-else-if="loading && !currentCourse"
      class="learning-state"
      aria-live="polite"
    >
      正在读取学习路线…
    </p>

    <template v-else-if="currentCourse && !stageMode">
      <CourseSearch v-if="studioEnabled && searchable.length" id="beginner-course-search" v-model="search"
        :terms="suggestions" :count="results.length" :total="searchable.length" unit="小节" />
      <div v-if="studioEnabled && search.trim()" class="finder-results route-list">
        <RouterLink v-for="{stage,number} in results" :key="stage.source_id"
          class="route-card route-card-link" :to="stageUrl(stage.source_id)">
          <div>
            <small>{{stage.chapter}} · <span>第 {{number}} 节</span> · <span>{{stageState(stage)}}</span></small>
            <TopicLines class="route-topics" :items="stageTopics(stage.objective || stage.chapter)" />
          </div>
          <span aria-hidden="true" class="route-card-arrow">→</span>
        </RouterLink>
      </div>
      <details
        v-for="(group, groupIndex) in stageGroups"
        v-show="!search.trim()"
        :key="group.chapter"
        class="learning-section beginner-chapter"
        :open="groupIndex === 0"
        data-beginner-chapter
        :data-ui-key="`beginner-chapter-${group.chapterOrder}`"
      >
        <summary class="learning-section-heading beginner-chapter-summary">
          <span class="route-index">
            {{ String(group.chapterOrder ?? "—").padStart(2, "0") }}
          </span>
          <span>
            <strong>{{ group.chapter }}</strong>
            <small>{{ group.stages.length }} 个小节</small>
          </span>
        </summary>
        <div class="route-list macro-route-list" data-beginner-sections>
          <template v-for="(stage, index) in group.stages" :key="stage.source_id">
            <RouterLink
              data-stage-card
              class="route-card route-card-link stage-route-card"
              :to="stageUrl(stage.source_id)"
            >
              <span class="route-index">{{ String(index + 1).padStart(2, "0") }}</span>
              <div>
                <div class="route-card-meta">
                  <span>{{ stageState(stage) }}</span>
                  <span>{{ stage.question_count }} 道测试题</span>
                </div>
                <TopicLines class="route-topics" :items="stageTopics(stage.objective)" />
              </div>
              <span aria-hidden="true" class="route-card-arrow">查看知识点 →</span>
            </RouterLink>
            <div
              v-if="index < group.stages.length - 1"
              data-macro-arrow
              class="route-arrow macro-route-arrow"
              data-kind="formal"
              aria-label="下一个小节"
            >
              <span aria-hidden="true">↓</span>
            </div>
          </template>
        </div>
      </details>
    </template>

    <template v-else-if="currentCourse && roadmap">
      <template
        v-for="(segment, segmentIndex) in roadmap.segments"
        :key="segment.key"
      >
        <section class="roadmap-segment learning-section">
          <div class="learning-section-heading">
            <h3 v-if="!studioEnabled || segment.title !== roadmap.stage.chapter">{{ segment.title }}</h3>
            <p>{{ segment.points.length }} 个知识点<template v-if="orderedSegments.has(segment)"> · 建议按顺序学习</template></p>
          </div>
          <div class="roadmap-points" :class="{ 'ordered-points': orderedSegments.has(segment) }">
            <template v-for="(point, index) in segment.points" :key="point.source_id">
              <RouterLink
                data-roadmap-point
                class="roadmap-point-card"
                :class="{ current: point.learning_state === 'current' }"
                :to="pointUrl(point.source_id)"
              >
                <span class="route-index">{{ String(point.position).padStart(2, "0") }}</span>
                <div>
                  <h4>{{ pointTitles?.get(point.source_id) || topicLabel(point.name) }}</h4>
                  <span
                    v-if="point.learning_state === 'current'"
                    class="relation-tag current-position-tag"
                  >
                    当前学习位置
                  </span>
                  <span v-if="point.learning_unit && (!studioEnabled || ![segment.title,roadmap.stage.chapter].includes(point.learning_unit))" class="relation-tag">
                    所属主题 · {{ point.learning_unit }}
                  </span>
                </div>
                <span aria-hidden="true" class="route-card-arrow">→</span>
              </RouterLink>
              <div
                v-if="index < segment.points.length - 1 && !orderedSegments.has(segment)"
                class="route-arrow"
                :data-edge-kind="
                  edgeBetween(point.source_id, segment.points[index + 1]?.source_id ?? '')
                    ?.kind ?? 'recommended'
                "
                :data-kind="
                  edgeBetween(point.source_id, segment.points[index + 1]?.source_id ?? '')
                    ?.kind ?? 'recommended'
                "
              >
                <span aria-hidden="true">↓</span>
                <small>
                  {{
                    edgeLabel(
                      edgeBetween(
                        point.source_id,
                        segment.points[index + 1]?.source_id ?? ""
                      )
                    )
                  }}
                </small>
              </div>
            </template>
          </div>
        </section>
        <div
          v-if="segmentIndex < roadmap.segments.length - 1"
          data-segment-arrow
          class="route-arrow segment-route-arrow"
          :data-kind="segmentEdge(segmentIndex)?.kind ?? 'recommended'"
        >
          <span aria-hidden="true">↓</span>
          <small>{{ edgeLabel(segmentEdge(segmentIndex)) }}</small>
        </div>
      </template>

      <aside v-if="confusableEdges.length" data-confusable class="relation-notice">
        <p class="route-kicker">侧向关系，不改变主路线</p>
        <h3>易混淆提醒</h3>
        <ul>
          <li v-for="edge in confusableEdges" :key="edge.source_id">
            {{ pointName(edge.from_source_id) }} ↔ {{ pointName(edge.to_source_id) }}：学习时注意区别
          </li>
        </ul>
      </aside>

      <div class="learning-actions stage-learning-actions">
        <RouterLink
          v-if="firstPointId"
          data-action="enter-learning"
          class="learning-link learning-link-primary"
          :to="pointUrl(firstPointId)"
        >
          进入第一个知识点
        </RouterLink>
        <button
          type="button"
          data-action="start-test"
          class="secondary-action"
          :disabled="
            !canWrite || loading || ['passed', 'exhausted'].includes(
              stageProgressState(roadmap.stage)
            )
          "
          @click="startCurrentStageTest"
        >
          {{ canWrite ? stageTestActionLabel(roadmap.stage) : '审核模式 · 不提交作答' }}
        </button>
      </div>

      <nav class="stage-neighbors" aria-label="相邻阶段">
        <RouterLink
          v-if="roadmap.previous_stage"
          :to="stageUrl(roadmap.previous_stage.source_id)"
        >
          ← 上一阶段：{{ roadmap.previous_stage.chapter }}
        </RouterLink>
        <RouterLink
          v-if="roadmap.next_stage"
          :to="stageUrl(roadmap.next_stage.source_id)"
        >
          下一阶段：{{ roadmap.next_stage.chapter }} →
        </RouterLink>
      </nav>
    </template>
  </section>
</template>
