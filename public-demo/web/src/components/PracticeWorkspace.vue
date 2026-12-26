<script setup lang="ts">
import { onBeforeUnmount, ref, watch } from "vue";
import { RouterLink, useRoute, useRouter } from "vue-router";
import { captureSessionRequest, isSameUserTokenRotation } from "../authSession";
import { existingAssessment } from "../assessmentIntent";
import { finalScopeReviewPending } from "../finalReviewScope";

import {
  loadExam408,
  loadFinalReview,
  loadLearningOverview,
  type LearningStageOverview
} from "../api";
import StageTestPanel from "./StageTestPanel.vue";
import type { StageTestTarget } from "./stageTest";

const props = defineProps<{ accessToken: string }>();
const route = useRoute();
const router = useRouter();
const target = ref<StageTestTarget | null>(null);
const loading = ref(false);
const error = ref<string | null>(null);
let generation = 0;

function queryValue(key: string): string {
  const value = route.query[key];
  return typeof value === "string" ? value : "";
}

async function loadPractice(): Promise<void> {
  const current = ++generation;
  const courseId = queryValue("courseId");
  const stageId = route.params.stageId;
  const mode = queryValue("mode") || "stage";
  const pathType = queryValue("pathType") || "beginner";
  target.value = null;
  loading.value = false;
  error.value = null;
  if (!courseId || typeof stageId !== "string" ||
      !["stage", "final_review", "chapter_practice"].includes(mode) ||
      !["beginner", "final_review", "exam_408"].includes(pathType)) {
    error.value = "练习地址不完整，请从课程路线重新进入。";
    return;
  }
  const finalLaunch = pathType === "final_review" || mode === "final_review" || mode === "chapter_practice" || stageId.startsWith("FINAL-REVIEW");
  if (finalLaunch && finalScopeReviewPending(courseId, queryValue("version") || undefined)) {
    error.value = "旧期末题库正在按本校范围核对，请进入期末复习，使用已核实的本校讲解与习题。";
    return;
  }
  loading.value = true;
  try {
    const courses = await loadLearningOverview(props.accessToken);
    if (current !== generation) return;
    const course = courses.find((item) => item.course_id === courseId);
    if (!course || !course.available_paths.includes(pathType)) {
      error.value = "当前课程没有这条练习路线。";
      return;
    }
    // A supplied version is not proof of the current binding. Check the actual
    // overview before any final-pool request when the early route check differs.
    if (finalLaunch && finalScopeReviewPending(courseId, course.content_version_id)) {
      error.value = "旧期末题库正在按本校范围核对，请进入期末复习，使用已核实的本校讲解与习题。";
      return;
    }
    let stage: LearningStageOverview | undefined;
    let contentVersionId = course.content_version_id;
    let bindingId: string | null | undefined;
    let firstPointSourceId: string | undefined;
    let chapterOrder: number | undefined;
    let questionCount: number | undefined;
    if (pathType === "exam_408") {
      const exam = await loadExam408(props.accessToken, courseId);
      if (current !== generation) return;
      const examStage = exam.stages.find((item) => item.source_id === stageId);
      if (examStage) {
        contentVersionId = exam.content_version_id;
        bindingId = exam.course_path_binding_id;
        firstPointSourceId = examStage.points[0]?.source_id;
        stage = {
          source_id: examStage.source_id,
          stage_order: examStage.stage_order,
          chapter_order: examStage.chapter_order,
          chapter: examStage.chapter,
          difficulty_level: "408考研",
          objective: examStage.objective,
          question_count: examStage.question_count,
          retest_opportunities: examStage.question_count > 0 ? 1 : 0,
          attempts_used: 0,
          latest_passed: null,
          retests_remaining: examStage.question_count > 0 ? 1 : 0
        };
      }
    } else if (mode === "final_review" && stageId === "FINAL-REVIEW") {
      const review = await loadFinalReview(props.accessToken, courseId);
      if (current !== generation) return;
      stage = {
        source_id: stageId,
        stage_order: 0,
        chapter_order: null,
        chapter: "全课程期末诊断",
        difficulty_level: "综合",
        objective: "完成全课程诊断",
        question_count: review.diagnostic_question_count ?? review.diagnosis.required_stage_count * 3,
        retest_opportunities: 0,
        attempts_used: 0,
        latest_passed: null,
        retests_remaining: 0
      };
    } else if (mode === "chapter_practice") {
      const parsedChapter = Number(queryValue("chapterOrder"));
      const parsedCount = Number(queryValue("questionCount"));
      const review = await loadFinalReview(props.accessToken, courseId);
      if (current !== generation) return;
      const chapter = review.practice_chapters.find((item) => item.chapter_order === parsedChapter);
      let recoveringExactPractice = false;
      const owner = captureSessionRequest(props.accessToken);
      if (owner && !owner.expired && pathType === "final_review" && queryValue("version") === course.content_version_id) {
        try {
          const existing = existingAssessment({ userId: owner.userId, courseId,
            versionId: course.content_version_id, stageId, pathType: "final_review", mode: "chapter_practice",
            chapterOrder: parsedChapter, questionCount: parsedCount });
          recoveringExactPractice = Boolean(existing && existing.scope.mode === "chapter_practice" &&
            existing.scope.chapterOrder === parsedChapter && existing.scope.questionCount === parsedCount);
        } catch { /* Do not bypass current inventory without a verified receipt. */ }
      }
      if (chapter && Number.isInteger(parsedCount) && parsedCount > 0 &&
          (recoveringExactPractice || (chapter.available &&
            parsedCount >= chapter.minimum_question_count && parsedCount <= chapter.available_question_count)) &&
          stageId === `FINAL-REVIEW-CHAPTER-${parsedChapter}`) {
        chapterOrder = parsedChapter;
        questionCount = parsedCount;
        stage = {
          source_id: stageId,
          stage_order: parsedChapter,
          chapter_order: parsedChapter,
          chapter: `${chapter.chapter}章节刷题`,
          difficulty_level: "全难度",
          objective: `完成 ${parsedCount} 道章节练习`,
          question_count: parsedCount,
          retest_opportunities: 0,
          attempts_used: 0,
          latest_passed: null,
          retests_remaining: 0
        };
      }
    } else {
      stage = course.stages.find((item) => item.source_id === stageId);
    }
    if (!stage || !firstPointSourceId && pathType === "exam_408") {
      error.value = "这份练习已不在当前课程中，请从路线重新选择。";
      return;
    }
    if (queryValue("version") !== contentVersionId) {
      error.value = "课程版本已更新，旧答卷请到学习历史中查看。";
      return;
    }
    let startSnapshot: string | null | undefined;
    const owner = captureSessionRequest(props.accessToken);
    try {
      const raw: unknown = window.history.state?.assessmentNewRound;
      const marker = typeof raw === "string" ? JSON.parse(raw) : null;
      const saved = marker?.scope;
      if (owner && !owner.expired && mode === "chapter_practice" && saved?.userId === owner.userId &&
          saved.courseId === courseId && saved.versionId === contentVersionId && saved.stageId === stageId &&
          saved.pathType === pathType && saved.mode === mode && saved.chapterOrder === chapterOrder &&
          saved.questionCount === questionCount && (marker.snapshot === null || typeof marker.snapshot === "string"))
        startSnapshot = marker.snapshot;
    } catch { /* No verified explicit new-round marker. */ }
    target.value = {
      requestId: current,
      course: { ...course, content_version_id: contentVersionId },
      stage,
      mode: mode as StageTestTarget["mode"],
      pathType: pathType as StageTestTarget["pathType"],
      chapterOrder,
      questionCount,
      firstPointSourceId,
      coursePathBindingId: bindingId,
      ...(startSnapshot !== undefined ? { explicitNewRound: true, startSnapshot } : {})
    };
  } catch {
    if (current === generation) error.value = "暂时无法读取练习，请稍后重试。";
  } finally {
    if (current === generation) loading.value = false;
  }
}

function closePractice(): void {
  const courseId = queryValue("courseId");
  const pathType = queryValue("pathType");
  if (pathType === "exam_408") {
    void router.push({ name: "exam-408", query: { courseId } });
  } else if (pathType === "final_review") {
    void router.push({ name: "final-review", query: { courseId } });
  } else {
    void router.push({ name: "stage-roadmap", params: { stageId: route.params.stageId }, query: { courseId } });
  }
}

watch(() => [route.fullPath, props.accessToken] as const, (current, previous) => {
  if (previous && current[0] === previous[0] && isSameUserTokenRotation(previous[1], current[1])) {
    generation++;
    loading.value = false;
    if (!target.value) error.value = "登录已恢复，请从课程路线重新进入练习。";
    return;
  }
  void loadPractice();
}, { immediate: true });
window.addEventListener("os-agent:resume-assessment", loadPractice);
onBeforeUnmount(() => window.removeEventListener("os-agent:resume-assessment", loadPractice));
</script>

<template>
  <main class="practice-workspace" aria-labelledby="practice-title">
    <header class="learning-page-heading"><h2 id="practice-title">{{ queryValue('mode') === 'final_review' ? '综合诊断' : queryValue('mode') === 'chapter_practice' ? '章节练习' : queryValue('pathType') === 'exam_408' ? '408 课后练习' : '阶段练习' }}</h2></header>
    <p v-if="loading" role="status">正在恢复练习…</p>
    <div v-else-if="error" role="alert">
      <p>{{ error }}</p>
      <button type="button" @click="loadPractice">重新读取练习</button>
      <RouterLink :to="`/learn/history?courseId=${encodeURIComponent(queryValue('courseId'))}`">查看学习历史</RouterLink>
      <RouterLink v-if="finalScopeReviewPending(queryValue('courseId'))" :to="{path:'/learn/final',query:{courseId:queryValue('courseId')}}">进入本校期末复习</RouterLink>
    </div>
    <StageTestPanel v-else-if="target" :access-token="accessToken" :target="target" @closed="closePractice" />
  </main>
</template>
