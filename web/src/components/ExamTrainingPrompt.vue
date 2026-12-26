<script setup lang="ts">
import { onBeforeUnmount, ref, watch } from "vue";
import { loadKnowledgePointAsset, type ExamTrainingQuestion } from "../api";

const props = defineProps<{ question: ExamTrainingQuestion; accessToken: string }>();
const imageUrls = ref<Record<number, string>>({});
const failures = ref<Record<number, boolean>>({});
const ownedUrls = new Set<string>();
let generation = 0;
function release(): void {
  for (const url of ownedUrls) URL.revokeObjectURL(url);
  ownedUrls.clear();
}
watch(() => [props.question, props.accessToken], async () => {
  const current = ++generation;
  release(); imageUrls.value = {}; failures.value = {};
  await Promise.all((props.question.prompt_blocks ?? []).map(async (block, index) => {
    if (block.kind !== "image") return;
    if (!block.asset_url) { failures.value[index] = true; return; }
    try {
      const blob = await loadKnowledgePointAsset(props.accessToken, block.asset_url);
      const url = URL.createObjectURL(blob);
      if (generation !== current) { URL.revokeObjectURL(url); return; }
      ownedUrls.add(url); imageUrls.value[index] = url;
    } catch { if (generation === current) failures.value[index] = true; }
  }));
}, { immediate: true });
onBeforeUnmount(() => { generation++; release(); });
</script>

<template>
  <div class="exam-training-prompt">
    <template v-if="question.prompt_blocks?.length">
      <template v-for="(block, index) in question.prompt_blocks" :key="index">
        <div v-if="block.kind === 'table'" class="exam-training-table" tabindex="0" aria-label="题设表格，可横向滚动">
          <table><thead><tr><th v-for="(header, column) in block.headers" :key="column">{{ header }}</th></tr></thead>
            <tbody><tr v-for="(row, rowIndex) in block.rows" :key="rowIndex"><td v-for="(cell, column) in row" :key="column">{{ cell }}</td></tr></tbody>
          </table>
        </div>
        <pre v-else-if="block.kind === 'code'" tabindex="0"><code>{{ block.text }}</code></pre>
        <figure v-else-if="block.kind === 'image'">
          <img v-if="imageUrls[index]" :src="imageUrls[index]" :alt="block.text ?? '题设图示'" />
          <p v-else-if="failures[index]" role="alert">图示读取失败，请重新打开本练习；不要在缺少必要图示时猜答。</p>
          <p v-else role="status">正在读取图示…</p>
          <figcaption>{{ block.text }}</figcaption>
          <a v-if="imageUrls[index]" :href="imageUrls[index]" target="_blank" rel="noopener noreferrer">查看完整图示</a>
        </figure>
        <p v-else>{{ block.text }}</p>
      </template>
    </template>
    <p v-else>{{ question.prompt }}</p>
  </div>
</template>
