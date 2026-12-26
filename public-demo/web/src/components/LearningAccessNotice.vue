<script setup lang="ts">
import type { LearningAccessMode } from "./learningAccess";

defineProps<{ mode: LearningAccessMode; courseId?: string | null }>();
</script>

<template>
  <aside
    v-if="mode !== 'public'"
    class="learning-state access-notice"
    :data-review-mode="mode"
    role="status"
  >
    <template v-if="mode === 'teacher_review_online'">
      <strong>在线审核 · 只读</strong>
      <p>可以逐课检查讲解、插图和习题解析。本账号不记录学习进度，也不提交作答；预览不会把课程开放给普通学生。</p>
    </template>
    <template v-else-if="mode === 'review_qa'">
      <strong>验收账号 · 体验学习流程</strong>
      <p>可以在授权范围内学习、作答和补弱。内容仍在审核，请把发现的问题交给课程负责人。</p>
    </template>
    <template v-else>
      <strong>课程内容正在审核</strong>
      <p>老师正在检查新版讲解和习题。审核完成后，这里会开放学习；你之前的作答记录仍会保留。</p>
      <RouterLink v-if="courseId" class="learning-link" :to="`/learn/history?courseId=${encodeURIComponent(courseId)}`">查看历史作答</RouterLink>
      <RouterLink v-else class="learning-link" to="/learn">返回学习首页</RouterLink>
    </template>
  </aside>
</template>

<style scoped>
.access-notice { border-inline-start: 4px solid var(--color-primary, #1d6459); }
.access-notice strong { display: block; }
.access-notice p { margin: 0.5rem 0; line-height: 1.7; }
</style>
