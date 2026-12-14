<script setup lang="ts">
import { ref, watch } from 'vue';
import { ApiError, loadLessonPracticeMetrics, type LessonPracticeMetrics } from '../api';
const props = defineProps<{accessToken: string; courseId: string}>();
const metrics = ref<LessonPracticeMetrics | null>(null);
const error = ref('');
const loading = ref(false);
let generation = 0;
async function refresh(): Promise<void> {
  const current = generation;
  loading.value = true; error.value = '';
  try {
    const value = await loadLessonPracticeMetrics(props.accessToken, props.courseId);
    if (current === generation) metrics.value = value;
  } catch (caught) {
    if (current !== generation) return;
    if (caught instanceof ApiError && [401,403].includes(caught.status)) {
      metrics.value = null;
      error.value = '当前无法查看本课程的练习统计，请刷新教师工作台。';
    } else error.value = '练习观察暂未读取，可稍后重试。';
  }
  finally { if (current === generation) loading.value = false; }
}
watch(() => [props.courseId, props.accessToken], () => {
  generation++; metrics.value = null; error.value = ''; loading.value = false;
}, { immediate: true });
function open(event: Event): void {
  if ((event.target as HTMLDetailsElement).open && !metrics.value && !loading.value) void refresh();
}
</script>
<template>
  <details class="learning-section" data-ui-key="teacher-practice-metrics" :data-course-id="courseId" @toggle="open">
    <summary class="fold-summary">课内学习观察</summary>
    <button type="button" :disabled="loading" @click="refresh">{{ loading ? '读取中…' : '刷新观察' }}</button>
    <p v-if="error" role="alert">{{ error }}</p>
    <template v-if="metrics">
      <p>已提交首课练习 {{ metrics.first_lesson_started_count }} 人，完成概念与迁移练习 {{ metrics.first_lesson_completed_count }} 人。</p>
      <p>排除有技术验收授权、QA/fixture/acceptance班级和已停用的账号，只观察当前课程版本。</p>
      <p>{{ metrics.interpretation }}</p>
      <p v-if="!metrics.points.length">当前还没有符合范围的课内练习记录。</p>
      <ol class="practice-observations">
        <li v-for="point in metrics.points" :key="`${point.path_type}:${point.knowledge_point_source_id}`">
          <strong>{{ point.knowledge_point_source_id }}</strong> · {{ point.path_type === 'exam_408' ? '408 考研' : point.path_type === 'final_review' ? '期末复习' : '初学路线' }} · {{ point.content_version_label }}
          <p>未用提示答对迁移题 {{ point.independent_transfer_count }} / {{ point.transfer_attempted_count }} 人；隔日复习通过 {{ point.delayed_passed_count }} / {{ point.delayed_attempted_count }} 人；已到隔日 {{ point.delayed_due_count }} 人。</p>
          <p v-if="point.wrong_attempt_count">共 {{ point.wrong_attempt_count }} 次错答，结合内容反馈查看具体卡点。</p>
        </li>
      </ol>
    </template>
  </details>
</template>
<style scoped>
.practice-observations { padding-left: 1.4rem; } li { padding-block: .8rem; border-bottom: 1px solid var(--line); overflow-wrap: anywhere; } li p { margin-block: .4rem; }
</style>
