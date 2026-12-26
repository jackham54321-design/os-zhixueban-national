<script setup lang="ts">
import { computed, ref } from "vue";
import type { ExamProgramQuestionVerification } from "../api";
import document from "../content/examVerificationReview.generated.json";
import ExamProgramVerification from "./ExamProgramVerification.vue";
const selected = ref(0);
const narrow = ref(false);
const verification = computed(() => document.cases[selected.value]!.verification as ExamProgramQuestionVerification);
</script>

<template>
  <main class="learning-page exam408-training">
    <h1>程序核验 · 本地组件审阅</h1>
    <p>公开真题和合成作答的程序结果。不登录、不调用模型、不写成绩；不是完整学习流程或教师验收。</p>
    <label for="verification-example">选择正负示例</label>
    <select id="verification-example" v-model.number="selected"><option v-for="(item, index) in document.cases" :key="item.label" :value="index">{{ item.label }}</option></select>
    <label><input v-model="narrow" type="checkbox" />以 390px 内容宽度审阅</label>
    <div :style="{ maxWidth: narrow ? '390px' : '960px', width: '100%' }">
      <ExamProgramVerification :verification="verification" />
    </div>
  </main>
</template>
