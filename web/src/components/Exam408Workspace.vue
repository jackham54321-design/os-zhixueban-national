<script setup lang="ts">
import { stageTopics, topicLabel } from "../learningLabels";
import TopicLines from "./TopicLines.vue";
import {
  computed,
  nextTick,
  onMounted,
  ref,
  watch,
  type ComponentPublicInstance
} from "vue";
import { useRoute, useRouter } from "vue-router";

import {
  ApiError,
  loadExam408,
  loadLearningOverview,
  type Exam408,
  type Exam408Stage,
  type LearningOverview
} from "../api";
import type { StageTestLaunchStage } from "./stageTest";
import "../exam408Learning.css";
import { matchesCourse, suggestedTopics } from "../courseSearch";
import { studioEnabled } from "../motionStudio";
import CourseSearch from "./CourseSearch.vue";

const props = defineProps<{ accessToken: string; refreshKey: number }>();
const emit = defineEmits<{
  startTest: [
    course: LearningOverview,
    stage: StageTestLaunchStage
  ];
}>();
const route = useRoute();
const router = useRouter();
const workspace = ref<Exam408 | null>(null);
const currentCourse = ref<LearningOverview | null>(null);
const loading = ref(false);
const error = ref<string | null>(null);
const search = ref("");
const expandedChapters = ref(new Set([0]));
const selectedExamYear = ref(2026);
const examYears = computed(() => workspace.value?.past_exam_index ?? []);
const selectedExam = computed(() => examYears.value.find(year => year.year === selectedExamYear.value) ?? examYears.value[0]);
const examCount = computed(() => examYears.value.reduce((sum, year) => sum + year.available_count, 0));
const expectedExamCount = computed(() => examYears.value.reduce((sum, year) => sum + year.questions.length, 0));
const chapterElements = new Map<number, HTMLElement>();
let loadGeneration = 0;
const teacherReviewOnline = computed(
  () => workspace.value?.access_mode === "teacher_review_online"
);

const chapterGroups = computed(() => {
  const groups: Array<{
    chapterOrder: number;
    chapter: string;
    stages: Exam408["stages"];
  }> = [];
  const byChapter = new Map<string, (typeof groups)[number]>();
  const sortedStages = [...(workspace.value?.stages ?? [])].sort(
    (left, right) =>
      left.chapter_order - right.chapter_order ||
      left.stage_order - right.stage_order
  );
  for (const stage of sortedStages) {
    const chapterKey = `${stage.chapter_order}:${stage.chapter}`;
    let group = byChapter.get(chapterKey);
    if (!group) {
      group = {
        chapterOrder: stage.chapter_order,
        chapter: stage.chapter,
        stages: []
      };
      byChapter.set(chapterKey, group);
      groups.push(group);
    }
    group.stages.push(stage);
  }
  return groups;
});

function stageFields(stage: Exam408Stage) {
  return [stage.chapter,stage.section_title,stage.objective,...stage.points.map(point=>point.name)];
}
function distinctStageTitle(stage: Exam408Stage) {
  const title = topicLabel(stage.section_title ?? stage.chapter);
  return !studioEnabled || (title !== stage.chapter &&
    !(stage.points.length === 1 && title === topicLabel(stage.points[0].name)));
}
function distinctObjective(stage: Exam408Stage) {
  const goal = stage.objective?.trim();
  return goal && goal !== stage.section_title && goal !== stage.chapter &&
    !(stage.points.length === 1 && goal === stage.points[0].name);
}
const suggestions = computed(() => suggestedTopics(workspace.value?.stages.flatMap(stageFields) ?? []));
function stageMatchesSearch(stage: Exam408Stage): boolean {
  const query = search.value.trim().toLocaleLowerCase();
  if (!query) return true;
  return studioEnabled ? matchesCourse(query,stageFields(stage)) : stageFields(stage).join(" ").toLocaleLowerCase().includes(query);
}
const searchCount = computed(() => workspace.value?.stages.filter(stageMatchesSearch).length ?? 0);
const showModuleLinks = ref(false);
watch(search, () => {
  expandedChapters.value = search.value.trim()
    ? new Set(chapterGroups.value.map((_, index) => index))
    : new Set([0]);
});

function rememberChapterToggle(chapterIndex: number, event: Event): void {
  const expanded = new Set(expandedChapters.value);
  if ((event.target as HTMLDetailsElement).open) expanded.add(chapterIndex);
  else expanded.delete(chapterIndex);
  expandedChapters.value = expanded;
}

const courseId = computed(() => {
  const value = route.query.courseId;
  return typeof value === "string" ? value.trim() : "";
});

function chapterAnchorId(chapterIndex: number): string {
  return `exam-408-chapter-${chapterIndex}`;
}

function chapterHeadingId(chapterIndex: number): string {
  return `${chapterAnchorId(chapterIndex)}-title`;
}

function setChapterElement(
  element: Element | ComponentPublicInstance | null,
  chapterIndex: number
): void {
  if (element instanceof HTMLElement) {
    chapterElements.set(chapterIndex, element);
  } else {
    chapterElements.delete(chapterIndex);
  }
}

async function scrollToCurrentChapterHash(): Promise<void> {
  const match = /^#exam-408-chapter-(\d+)$/.exec(route.hash);
  if (!match) return;
  const chapterIndex = Number(match[1]);
  expandedChapters.value = new Set([...expandedChapters.value, chapterIndex]);
  await nextTick();
  const target =
    chapterElements.get(chapterIndex) ??
    document.getElementById(route.hash.slice(1));
  if (!target) return;
  target.scrollIntoView?.({ block: "start" });
  (target.querySelector("summary") ?? target).focus({ preventScroll: true });
}

async function jumpToChapter(chapterIndex: number): Promise<void> {
  search.value = "";
  await nextTick();
  const hash = `#${chapterAnchorId(chapterIndex)}`;
  if (route.hash !== hash) {
    await router.push({ path: route.path, query: route.query, hash });
    return;
  }
  await scrollToCurrentChapterHash();
}

function readableError(caught: unknown): string {
  if (caught instanceof ApiError) {
    if (caught.code === "exam_408_content_binding_unavailable") {
      return "当前课程的 408 原创内容尚未完成绑定，系统不会回退到旧版本。";
    }
    if (caught.code === "exam_408_unavailable") {
      return "当前课程尚未开放 408 路径，请返回学习首页。";
    }
    if (caught.code === "exam_408_scope_incomplete") {
      return "408 路径范围尚未准备完整，系统没有开放半成品入口。";
    }
    if (caught.code === "content_version_not_published") {
      return "课程内容尚未发布，暂时不能开始 408 路径。";
    }
  }
  return "暂时无法读取 408 路径，请检查网络后重试。";
}

function examStageOverview(stage: Exam408Stage): StageTestLaunchStage {
  return {
    source_id: stage.source_id,
    stage_order: stage.stage_order,
    chapter_order: stage.chapter_order,
    chapter: stage.chapter,
    difficulty_level: "408考研",
    objective: stage.objective,
    question_count: stage.question_count,
    retest_opportunities: stage.question_count > 0 ? 1 : 0,
    attempts_used: 0,
    latest_passed: null,
    retests_remaining: stage.question_count > 0 ? 1 : 0,
    pathType: "exam_408",
    firstPointSourceId: stage.points[0]?.source_id
  };
}

function startStageTest(stage: Exam408Stage): void {
  const course = currentCourse.value;
  const content = workspace.value;
  const firstPointSourceId = stage.points[0]?.source_id;
  if (
    teacherReviewOnline.value ||
    !course ||
    !content ||
    !firstPointSourceId ||
    stage.question_count <= 0
  ) {
    return;
  }
  emit(
    "startTest",
    {
      ...course,
      content_version_id: content.content_version_id,
      content_version_label: content.content_version_label
    },
    { ...examStageOverview(stage), coursePathBindingId: content.course_path_binding_id }
  );
}

async function refresh(): Promise<void> {
  loading.value = true;
  error.value = null;
  search.value = "";
  const generation = ++loadGeneration;
  try {
    const overview = await loadLearningOverview(props.accessToken);
    if (generation !== loadGeneration) return;
    currentCourse.value = overview.find(
      (item) => item.course_id === courseId.value
    ) ?? null;
    if (!currentCourse.value) {
      workspace.value = null;
      error.value = "课程地址已经失效，请返回学习首页重新进入 408 路径。";
      return;
    }
    if (!currentCourse.value?.available_paths.includes("exam_408")) {
      workspace.value = null;
      error.value = "当前课程尚未开放 408 路径，请返回学习首页。";
      return;
    }
    const loaded = await loadExam408(
      props.accessToken,
      currentCourse.value.course_id
    );
    if (generation !== loadGeneration) return;
    workspace.value = loaded;
    expandedChapters.value = new Set([0]);
  } catch (caught) {
    if (generation !== loadGeneration) return;
    workspace.value = null;
    error.value = readableError(caught);
  } finally {
    if (generation === loadGeneration) {
      loading.value = false;
      if (workspace.value) await scrollToCurrentChapterHash();
    }
  }
}

onMounted(refresh);
watch(() => [courseId.value, props.refreshKey], refresh);
watch(
  () => route.hash,
  () => {
    void scrollToCurrentChapterHash();
  }
);
</script>

<template>
  <section class="learning-page exam408-catalog" data-path="exam_408" aria-labelledby="exam-408-title">
    <header class="learning-page-heading">
      <div>
        <h2 id="exam-408-title">408 考研路径</h2>
        <p>
          按模块学习操作系统，结合例题推演与历年真题练习。
        </p>
      </div>
      <div class="learning-actions">
        <RouterLink v-if="courseId && !teacherReviewOnline" class="learning-link" :to="{ path: '/learn/408/practice', query: { courseId } }">按年／专题训练</RouterLink>
        <RouterLink v-if="courseId && !teacherReviewOnline" class="learning-link" :to="{ path: '/learn/mistakes', query: { courseId, pathType: 'exam_408' } }">我的 408 错题</RouterLink>
        <RouterLink v-if="!studioEnabled" class="learning-link" to="/learn">返回学习首页</RouterLink>
      </div>
    </header>

    <div v-if="error" class="learning-state learning-state-error" role="alert">
      <p>{{ error }}</p>
      <button
        type="button"
        class="learning-link"
        data-action="retry-exam-408"
        :disabled="loading"
        @click="!loading && refresh()"
      >重新读取 408 路径</button>
    </div>
    <p v-else-if="loading" class="learning-state">正在读取 408 路径…</p>
    <section v-else-if="workspace" class="learning-section" :data-prompt-family="workspace.prompt_family">
      <aside
        v-if="teacherReviewOnline"
        class="teacher-review-banner"
        data-review-mode="teacher_review_online"
        role="status"
      >
        <strong>线上审核版 · 只读</strong>
        <p>
          供教师逐课检查，不记录进度，不开放答疑或测试；审核发布前学生不可见。
        </p>
      </aside>
      <div class="learning-section-heading">
        <h3>{{ workspace.course_title }}</h3>
        <details class="learning-context-details"><summary>课程版本</summary><p>{{ workspace.content_version_label }}</p></details>
      </div>
      <div
        class="exam408-course-summary"
        data-exam-408-course-summary
        aria-label="408 课程规模"
      >
        <strong>{{ chapterGroups.length }} 个模块</strong>
        <span>{{ workspace.stages.length }} 课</span>
      </div>
      <CourseSearch v-if="studioEnabled" class="exam408-course-search" id="exam408-course-search" v-model="search"
        :terms="suggestions" :count="searchCount" :total="workspace.stages.length" unit="课" />
      <div v-else class="exam408-course-search">
        <label for="exam408-course-search">查找课程</label>
        <input id="exam408-course-search" v-model="search" type="search" placeholder="搜索课程、知识点或学习目标" />
        <p v-if="search.trim()" role="status">找到 {{ searchCount }} 课</p>
        <button v-if="search" type="button" @click="search = ''">清除搜索</button>
      </div>
      <button v-if="chapterGroups.length" type="button" class="module-toggle" :class="{'during-search':studioEnabled && search.trim()}" :aria-expanded="showModuleLinks"
        aria-controls="exam408-module-jump" @click="showModuleLinks = !showModuleLinks">
        <span>快速跳到课程模块</span><span>{{ showModuleLinks ? "收起 −" : "展开 ＋" }}</span>
      </button>
      <nav
        v-if="chapterGroups.length"
        id="exam408-module-jump"
        :class="{ 'links-open': showModuleLinks, 'during-search':studioEnabled && search.trim() }"
        class="exam408-module-jump"
        aria-label="快速跳到课程模块"
      >
        <a
          v-for="(group, chapterIndex) in chapterGroups"
          :key="`jump:${group.chapterOrder}:${group.chapter}`"
          data-exam-408-module-jump
          :href="`#${chapterAnchorId(chapterIndex)}`"
          :aria-current="
            route.hash === `#${chapterAnchorId(chapterIndex)}`
              ? 'location'
              : undefined
          "
          @click.prevent="jumpToChapter(chapterIndex)"
          @keydown.enter.prevent="jumpToChapter(chapterIndex)"
        >
          <span>M{{ String(group.chapterOrder).padStart(2, "0") }}</span>
          {{ group.chapter }}
        </a>
      </nav>
      <div class="exam408-chapter-list">
        <details
          v-for="(group, chapterIndex) in chapterGroups"
          :key="`${group.chapterOrder}:${group.chapter}`"
          :id="chapterAnchorId(chapterIndex)"
          :ref="(element) => setChapterElement(element, chapterIndex)"
          v-show="group.stages.some(stageMatchesSearch)"
          class="exam408-chapter"
          data-exam-408-chapter
          :data-ui-key="`exam408-chapter-${group.chapterOrder}`"
          :data-ui-transient="search.trim() ? '' : undefined"
          :data-course-id="courseId"
          :data-ui-version="workspace?.content_version_id"
          :open="expandedChapters.has(chapterIndex)"
          @toggle="rememberChapterToggle(chapterIndex, $event)"
          tabindex="-1"
          :aria-labelledby="chapterHeadingId(chapterIndex)"
        >
          <summary class="exam408-chapter-toggle">
            <h3 :id="chapterHeadingId(chapterIndex)">
              <span class="exam408-module-number">第 {{ group.chapterOrder }} 章</span>
              {{ group.chapter }}
              <small>{{ studioEnabled && search.trim() ? group.stages.filter(stageMatchesSearch).length : group.stages.length }} 课</small>
            </h3>
          </summary>
          <div class="exam408-stage-list">
            <section
              v-for="stage in group.stages"
              v-show="stageMatchesSearch(stage)"
              :key="stage.source_id"
              class="exam408-stage"
              :data-exam-408-stage="stage.source_id"
            >
              <div class="exam408-stage-heading">
                <p class="route-kicker">
                  第 {{ stage.stage_order }} 阶段 · {{ stage.question_count }} 道测试题
                </p>
                <h4 v-if="distinctStageTitle(stage)">{{ topicLabel(stage.section_title ?? stage.chapter) }}</h4>
                <details v-if="distinctObjective(stage)" class="learning-context-details"><summary>本课目标</summary>
                  <TopicLines v-if="stage.objective && stageTopics(stage.objective).length>1" compact :items="stageTopics(stage.objective)" />
                  <p v-else>{{ stage.objective }}</p>
                </details>
              </div>
              <div class="roadmap-points">
                <RouterLink
                  v-for="(point, index) in stage.points"
                  :key="point.source_id"
                  data-exam-408-point
                  class="roadmap-point-card"
                  :to="point.target_url"
                >
                  <span v-if="!studioEnabled || stage.points.length > 1" class="route-index">{{
                    String(index + 1).padStart(2, "0")
                  }}</span>
                  <div>
                    <h4>{{ topicLabel(point.name) }}</h4>
                  </div>
                  <span aria-hidden="true" class="route-card-arrow">进入知识点 →</span>
                </RouterLink>
              </div>
              <button
                v-if="
                  !teacherReviewOnline &&
                  stage.question_count > 0 &&
                  stage.points.length > 0
                "
                type="button"
                class="secondary-action exam408-test-action"
                data-action="start-exam-408-stage-test"
                @click="startStageTest(stage)"
              >
                开始本节配套习题（{{ stage.question_count }} 题）
              </button>
            </section>
          </div>
        </details>
      </div>
      <details data-fold-section="exam408-year-library-title" v-if="selectedExam" class="exam408-year-library" aria-labelledby="exam408-year-library-title">
        <summary class="fold-summary"><h3 id="exam408-year-library-title">2009—2026 历年真题 <small class="fold-count" data-exam-coverage>本站已收录 {{ examCount }} / {{ expectedExamCount }} 题</small></h3></summary>
        <p class="exam408-library-note">含选择题和综合题。外部链接不计收录；“待补齐”不能在本站作答。整理版本不认证官方原文或答案；存在争议的题可学习对照，但不自动判对错。</p>
        <div class="exam408-year-picker" aria-label="选择真题年份">
          <button v-for="year in examYears" :key="year.year" type="button" :aria-pressed="selectedExam.year === year.year" @click="selectedExamYear = year.year">{{ year.year }}<small>{{ year.available_count }}/{{ year.questions.length }}</small></button>
        </div>
        <div class="exam408-exam-index" :aria-label="`${selectedExam.year}年真题收录情况`">
          <article v-for="question in selectedExam.questions" :key="`${selectedExam.year}-${question.number}`" :data-exam-number="question.number" :class="{ 'exam408-index-available': question.learning_url }">
            <div><strong>第 {{ question.number }} 题</strong><small>{{ question.question_type === 'comprehensive' ? '综合题' : '选择题' }} · {{ question.learning_url ? '本站已收录' : '待补齐' }}<span v-if="question.answer_verification_status === 'disputed'"> · 答案待核</span></small></div>
            <RouterLink v-if="question.learning_url" :to="question.learning_url">进入对应课程做题 →</RouterLink>
            <a :href="question.source_url" target="_blank" rel="noopener noreferrer">查看外部题源 ↗</a>
          </article>
        </div>
        <p><a href="https://www.xit.edu.cn/yjsfk/kyzykwtkw/list.htm" target="_blank" rel="noopener noreferrer">厦门工学院：2009—2025 原卷与解析 PDF ↗</a></p>
      </details>
    </section>
  </section>
</template>

<style scoped>
.module-toggle { display: none; }
@media (max-width: 700px) {
  .exam408-catalog .module-toggle {
    display: flex; align-items: center; justify-content: space-between; width: 100%;
    margin: 0 0 10px; padding: 8px 12px; min-height: 44px;
    background: var(--panel); color: var(--accent); border: 1px solid var(--line);
  }
  .system-fusion .exam408-catalog .exam408-module-jump:not(.links-open) { display: none; }
  .system-fusion .access-page .exam408-catalog .learning-page-heading { gap: 6px; padding-block: 0; margin-bottom: 12px; }
  .system-fusion .access-page .exam408-catalog .learning-page-heading :is(h2,p) { margin: 0; }
  .system-fusion .access-page .exam408-catalog .learning-page-heading h2::after { display: none; }
  .system-fusion .access-page .exam408-catalog .learning-page-heading p { font-size: 14px; line-height: 1.5; }
  .system-fusion .exam408-catalog .learning-actions { display: flex; flex-flow: row wrap; gap: 4px 10px; margin: 0; }
  .system-fusion .access-page .exam408-catalog .learning-actions .learning-link {
    align-items: center; width: auto; min-height: 44px; font-size: 13px;
    padding: 4px 0; border: 0; background: transparent; box-shadow: none; color: var(--accent);
  }
  .system-fusion .access-page .exam408-catalog :is(.learning-section,.learning-section-heading,.exam408-chapter-list) {
    margin-block: 0; padding-block: 0; gap: 8px;
  }
  .exam408-catalog .learning-section-heading { display: flex; flex-wrap: wrap; align-items: center; }
  .exam408-catalog .learning-section-heading :is(h3,details) { margin: 0; }
  .system-fusion .access-page .exam408-catalog .exam408-course-summary {
    display: flex; flex-direction: row; align-items: center; justify-content: start; gap: 14px;
    margin: 0; padding: 0; border: none; background: transparent; box-shadow: none;
  }
  .system-fusion .exam408-catalog .exam408-course-summary :is(strong,span) { font-size: 14px; }
  .system-fusion .access-page .exam408-catalog .exam408-course-search { margin: 8px 0; padding: 0; gap: 6px; }
  .exam408-course-search label {
    position: absolute;
    width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%);
  }
  .system-fusion .access-page .exam408-catalog .exam408-chapter { margin-top: 0; }
  .system-fusion .access-page .exam408-catalog .exam408-chapter-toggle { padding: 10px; }
  .system-fusion .access-page .exam408-catalog .exam408-stage-list { padding: 8px; }
  .system-fusion .access-page .exam408-catalog .exam408-stage { padding: 10px; gap: 8px; }
  .exam408-stage-heading { display: flex; flex-wrap: wrap; gap: 4px 10px; align-items: center; margin: 0 0 6px; }
  .exam408-stage-heading :is(p, h4, details) { margin: 0; }
  .exam408-stage-heading h4 { font-size: 16px; }
}
</style>
