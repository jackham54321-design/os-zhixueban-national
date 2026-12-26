<script setup lang="ts">
import type { ExamProgramQuestionVerification } from "../api";
defineProps<{ verification: ExamProgramQuestionVerification }>();
function statusLabel(status: string): string {
  return ({ verified_scoped: "已识别片段核验通过", counterexample: "已识别片段存在反例", partial: "仅部分片段或条件核验", unsupported: "未覆盖，不判对错" } as Record<string, string>)[status] ?? "未覆盖，不判对错";
}
</script>

<template>
  <section class="exam-training-reference" aria-label="程序核验结果">
    <h5>{{ statusLabel(verification.status) }}</h5>
    <p>{{ verification.coverage_note }}</p>
    <section v-for="part in verification.parts" :key="part.number">
      <h6>第 {{ part.number }} 问 · {{ statusLabel(part.status) }}</h6>
      <ul><li v-for="fact in part.facts" :key="fact">{{ fact }}</li></ul>
      <p v-if="part.scope.length">核验范围：{{ part.scope.join('、') }}</p>
      <ul aria-label="核验假设"><li v-for="assumption in part.assumptions" :key="assumption">{{ assumption }}</li></ul>
      <p v-if="part.state_count">已检查 {{ part.state_count }} 个有限状态，不代表任意程序证明。</p>
      <details v-if="part.counterexample.length"><summary>查看可复现的有限交错反例</summary><ol><li v-for="(step, index) in part.counterexample" :key="index"><code>{{ step }}</code></li></ol></details>
    </section>
    <p>来源：受限程序核验，不调用模型，不产生正式分数或掌握度。</p>
  </section>
</template>
