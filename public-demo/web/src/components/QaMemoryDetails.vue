<script setup lang="ts">
import { onBeforeUnmount, ref, watch } from "vue";
import { readKnowledgePointQaMemory, type KnowledgePointQaResponse } from "../api";
import QaAnswerText from "./QaAnswerText.vue";

const props = defineProps<{
  interactionId: string; accessToken: string; courseId: string; contentVersionId: string;
  pathType: "beginner" | "final_review" | "exam_408";
}>();
const answer = ref<KnowledgePointQaResponse | null>(null);
const loading = ref(false);
const error = ref(false);
const opened = ref(false);
let generation = 0;

async function load() {
  if (loading.value || answer.value) return;
  const current = ++generation;
  loading.value = true; error.value = false;
  try {
    const result = await readKnowledgePointQaMemory(
      props.accessToken, props.interactionId, props.courseId, props.contentVersionId, props.pathType
    );
    if (current === generation) answer.value = result;
  } catch {
    if (current === generation) error.value = true;
  } finally {
    if (current === generation) loading.value = false;
  }
}
function toggle(event: Event) {
  const next = (event.target as HTMLDetailsElement).open;
  const changed = next !== opened.value;
  opened.value = next;
  if (next && changed) void load();
}
watch(() => [props.accessToken, props.courseId, props.contentVersionId, props.pathType, props.interactionId], () => {
  generation++; answer.value = null; loading.value = false; error.value = false; opened.value = false;
});
onBeforeUnmount(() => { generation++; });
</script>

<template>
  <details :open="opened" class="qa-memory-details" @toggle="toggle">
    <summary>查看完整回答（不会重新调用模型）</summary>
    <p v-if="loading" role="status">正在读取原回答…</p>
    <div v-else-if="error" role="alert">
      <p>暂时无法读取原回答；记录可能已删除或课程权限已变化。</p>
      <button type="button" class="secondary-button" @click="load">重试读取</button>
    </div>
    <template v-else-if="answer">
      <QaAnswerText :text="answer.answer" />
      <p v-if="answer.boundary_message">{{ answer.boundary_message }}</p>
      <p v-if="answer.clarification_prompt">{{ answer.clarification_prompt }}</p>
      <ul v-if="answer.citations.length" class="qa-history-citations">
        <li v-for="citation in answer.citations" :key="citation.evidence_id">
          {{ citation.label }} · {{ citation.source_reference }} · {{ citation.content_version_label }}
        </li>
      </ul>
    </template>
  </details>
</template>

<style scoped>
.qa-memory-details { margin: .75rem 0; }
summary { cursor: pointer; line-height: 1.6; padding: .5rem 0; }
summary:focus-visible { outline: 2px solid currentColor; outline-offset: 3px; }
</style>
