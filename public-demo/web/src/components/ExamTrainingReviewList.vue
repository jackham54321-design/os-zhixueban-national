<script setup lang="ts">
import { onBeforeUnmount, ref, watch } from "vue";
import { loadExamTrainingReviewItems, type ExamTrainingReviewItem } from "../api";
const props = defineProps<{ accessToken: string; courseId: string }>();
const items = ref<ExamTrainingReviewItem[]>([]);
const loading = ref(false); const failed = ref(false);
let generation = 0;
watch(() => [props.accessToken, props.courseId], async () => {
  const current = ++generation; items.value = []; failed.value = false; loading.value = false;
  if (!props.courseId) return;
  loading.value = true;
  try {
    const result = await loadExamTrainingReviewItems(props.accessToken, props.courseId);
    if (current === generation) items.value = result.items;
  } catch { if (current === generation) failed.value = true; }
  finally { if (current === generation) loading.value = false; }
}, { immediate: true });
onBeforeUnmount(() => { generation++; });
</script>

<template>
  <section class="exam-training-review-list" aria-labelledby="exam-training-review-title">
    <h2 id="exam-training-review-title">真题练习复盘</h2>
    <p>核验选择错题自动收录；综合题来自自己的复习标记。独立记录，不改正式成绩或掌握度。</p>
    <p v-if="loading" role="status">正在读取真题复习记录…</p>
    <p v-else-if="failed" role="alert">暂时无法读取真题记录，请重新打开本页。</p>
    <p v-else-if="!items.length">暂无需要复盘的真题。可以从年份或专题开始练习。</p>
    <article v-for="item in items" :key="item.id" class="mistake-card">
      <h3>{{ item.question_source_id }} · {{ item.item_type === 'incorrect_mc' ? '选择错题' : '综合题复习标记' }}</h3>
      <p>{{ item.reason }}</p>
      <div class="learning-actions">
        <RouterLink v-if="item.attempt_id" :to="{ path: '/learn/408/practice', query: { courseId, attempt: item.attempt_id, question: item.question_source_id } }">回看该次提交</RouterLink>
        <RouterLink v-if="item.remediation_url" :to="item.remediation_url">返回准确课程补学</RouterLink>
        <RouterLink :to="{ path: '/learn/408/practice', query: { courseId, question: item.question_source_id, retryOf: item.submission_id } }">在当前版本重练</RouterLink>
      </div>
    </article>
    <RouterLink :to="{ path: '/learn/408/practice', query: { courseId } }">进入年份／专题训练</RouterLink>
  </section>
</template>
