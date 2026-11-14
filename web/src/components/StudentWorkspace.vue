<script setup lang="ts">
import { ref, watch } from "vue";
import { RouterView, useRoute, useRouter } from "vue-router";
import type { LearningOverview } from "../api";
import type { StageTestLaunchStage } from "./stageTest";
import { captureSessionRequest } from "../authSession";
import { assessmentSnapshot, type AssessmentScope } from "../assessmentIntent";
import FusionLearnerNavigation from "./FusionLearnerNavigation.vue";

const props = defineProps<{ accessToken: string }>();
const router = useRouter();
const route = useRoute();
const readerContext = ref<{ version: string; binding: string | null } | null>(null);
watch(() => [route.name, route.params.pointId, route.query.courseId, route.query.pathType], () => { readerContext.value = null; });
function setReaderContext(context: { courseId: string; version: string; binding: string | null }): void {
  if (context.courseId === route.query.courseId) readerContext.value = context;
}

function openStageTest(
  course: LearningOverview,
  stage: StageTestLaunchStage,
  mode: "stage" | "final_review" | "chapter_practice" = "stage",
  chapterOrder?: number,
  questionCount?: number,
  startNew = false
): void {
  const pathType = stage.pathType ?? (mode === "final_review" || mode === "chapter_practice" ? "final_review" : "beginner");
  const owner = captureSessionRequest(props.accessToken);
  let state: { assessmentNewRound: string } | undefined;
  if (startNew && mode === "chapter_practice" && owner && !owner.expired) {
    const scope: AssessmentScope = { userId: owner.userId, courseId: course.course_id,
      versionId: course.content_version_id, stageId: stage.source_id, pathType, mode,
      chapterOrder, questionCount, bindingId: stage.coursePathBindingId };
    try { state = { assessmentNewRound: JSON.stringify({ scope, snapshot: assessmentSnapshot(scope) }) }; }
    catch { /* The practice page will stop safely if storage cannot be read. */ }
  }
  void router.push({
    name: "practice",
    params: { stageId: stage.source_id },
    state,
    query: {
      courseId: course.course_id,
      version: course.content_version_id,
      mode,
      pathType,
      ...(chapterOrder ? { chapterOrder: String(chapterOrder) } : {}),
      ...(questionCount ? { questionCount: String(questionCount) } : {})
    }
  });
}
</script>

<template>
  <section class="workspace student-workspace fusion-workspace">
    <FusionLearnerNavigation :access-token="props.accessToken" :expected-version="readerContext?.version" :expected-binding="readerContext?.binding" />
    <div class="fusion-route-content">
    <RouterView v-slot="{ Component }">
      <component
        :is="Component"
        :access-token="props.accessToken"
        :refresh-key="0"
        @start-test="openStageTest"
        @reader-context="setReaderContext"
      />
    </RouterView>
    </div>
  </section>
</template>
