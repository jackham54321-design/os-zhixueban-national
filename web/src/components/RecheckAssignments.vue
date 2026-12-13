<script setup lang="ts">
import { displayCourseTime } from "../courseTime";
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { useRoute } from "vue-router";
import { topicLabel } from "../learningLabels";
import {
  ApiError,
  loadStudentRecheckAssignments,
  type StudentRecheckAssignment
} from "../api";

const props = defineProps<{ accessToken: string; refreshKey: number }>();
const route = useRoute();
const assignments = ref<StudentRecheckAssignment[]>([]);
const loading = ref(false);
const error = ref<string | null>(null);
let refreshGeneration = 0;

const courseId = computed(() => {
  const value = route.query.courseId;
  return typeof value === "string" && value ? value : null;
});

function errorText(caught: unknown): string {
  if (caught instanceof ApiError) {
    if (
      ["course_scope_forbidden", "role_scope_required", "active_enrollment_required"].includes(
        caught.code
      )
    ) {
      return "你暂时没有这门课程的访问权限，请联系课程负责人。";
    }
  }
  return "暂时无法读取版本复核任务，请检查网络后重试。";
}

function assignmentStatusText(assignment: StudentRecheckAssignment): string {
  if (assignment.status === "completed") {
    return "已完成：系统已保存一次正式正确答题。";
  }
  if (assignment.cancellation_reason_code === "target_version_not_current") {
    return "课程内容已更新，原任务已取消。";
  }
  return "教师已更正复核安排，原任务已取消。";
}

async function refreshAssignments(): Promise<void> {
  const current = ++refreshGeneration;
  const currentCourseId = courseId.value;
  if (!currentCourseId) {
    loading.value = false;
    assignments.value = [];
    error.value = "缺少课程信息，暂时无法读取版本复核任务。";
    return;
  }
  loading.value = true;
  error.value = null;
  try {
    const loadedAssignments = await loadStudentRecheckAssignments(
      props.accessToken,
      currentCourseId
    );
    if (current !== refreshGeneration) return;
    assignments.value = loadedAssignments;
  } catch (caught) {
    if (current !== refreshGeneration) return;
    error.value = errorText(caught);
  } finally {
    if (current === refreshGeneration) loading.value = false;
  }
}

onMounted(refreshAssignments);
watch(() => props.refreshKey, refreshAssignments);
watch(courseId, refreshAssignments);
onBeforeUnmount(() => {
  refreshGeneration += 1;
});
</script>

<template>
  <section class="learning-page" aria-labelledby="recheck-assignments-title">
    <header class="learning-page-heading">
      <div>
        <h2 id="recheck-assignments-title">教师安排的版本复核</h2>
        <p>任务状态不代表已经完成或掌握。</p>
      </div>
      <button type="button" :disabled="loading" @click="refreshAssignments">
        {{ loading ? "读取中…" : "刷新任务" }}
      </button>
    </header>

    <div v-if="error" class="learning-state learning-state-error" role="alert">
      <p>{{ error }}</p>
      <button type="button" :disabled="loading" @click="refreshAssignments">
        重新读取
      </button>
    </div>
    <p v-else-if="loading && assignments.length === 0" class="learning-state">
      正在读取教师安排的版本复核任务…
    </p>
    <p v-else-if="assignments.length === 0" class="learning-state">
      当前没有待处理的版本复核任务。
    </p>
    <div v-else class="route-list">
      <template
        v-for="assignment in assignments"
      >
        <RouterLink
          v-if="assignment.target_url"
          :key="`${assignment.target_url}:${assignment.due_at}`"
          data-recheck-assignment
          class="route-card route-card-link"
          :to="assignment.target_url"
        >
          <span class="route-index">复核</span>
          <div>
            <p class="route-kicker">{{ assignment.content_version_label }}</p>
            <h3>{{ topicLabel(assignment.knowledge_point_name) }}</h3>
            <p>已安排学习</p>
            <p class="due-time">截止于 <time :datetime="assignment.due_at">{{ displayCourseTime(assignment.due_at) }}</time></p>
          </div>
          <span aria-hidden="true" class="route-card-arrow">去学习 →</span>
        </RouterLink>
        <article
          v-else
          :key="`${assignment.status}:${assignment.knowledge_point_name}:${assignment.due_at}`"
          class="route-card"
          data-recheck-assignment-status
        >
          <span class="route-index">复核</span>
          <div>
            <p class="route-kicker">{{ assignment.content_version_label }}</p>
            <h3>{{ topicLabel(assignment.knowledge_point_name) }}</h3>
            <p>{{ assignmentStatusText(assignment) }}</p>
          </div>
        </article>
      </template>
    </div>
  </section>
</template>
