<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { RouterLink, useRoute } from "vue-router";

import { memoryUnitCandidates } from "../content/memoryModuleCandidate";
import { memoryTrueExamCandidate } from "../content/memoryTrueExamCandidate";
import PastExamQuestionCard from "./PastExamQuestionCard.vue";

const props = defineProps<{ unitNumber: number }>();
const route = useRoute();
const unit = computed(() => memoryUnitCandidates.find((item) => item.number === props.unitNumber));
const trueExam = computed(() => memoryTrueExamCandidate(props.unitNumber));
const diagramUrl = computed(() => unit.value?.diagram
  ? `${import.meta.env.BASE_URL}diagrams/${unit.value.diagram.filename}`
  : "");
const selected = ref("");
const submitted = ref(false);
const courseId = computed(() => typeof route.query.courseId === "string" ? route.query.courseId : "");

function unitTarget(number: number) {
  return { name: "memory-module-sample", query: { courseId: courseId.value, unit: String(number) } };
}

watch(() => props.unitNumber, () => {
  selected.value = "";
  submitted.value = false;
});
</script>

<template>
  <main v-if="unit" class="memory-unit-page learning-page">
    <nav class="memory-unit-nav" aria-label="内存管理样板单元">
      <RouterLink :to="{ name: 'exam-408', query: { courseId } }">← 408 路线</RouterLink>
      <ol>
        <li v-for="number in 8" :key="number">
          <RouterLink :to="unitTarget(number)" :aria-current="number === unitNumber ? 'page' : undefined">{{ number }}</RouterLink>
        </li>
      </ol>
    </nav>

    <header class="memory-unit-header">
      <p class="route-kicker">408 原创教学样板 · 内存管理 · 单元 {{ unit.number }}／8</p>
      <h1>{{ unit.title }}</h1>
      <p>{{ unit.question }}</p>
      <small>待教学审核的原创候选；自测不计入正式成绩。适用考试年份的考纲尚需独立核验。</small>
    </header>

    <article class="memory-unit-article">
      <section aria-labelledby="memory-unit-explain">
        <h2 id="memory-unit-explain">把这件事讲透</h2>
        <p v-for="paragraph in unit.explanation" :key="paragraph">{{ paragraph }}</p>
      </section>

      <figure v-if="unit.diagram" class="memory-unit-diagram">
        <img :src="diagramUrl" :alt="unit.diagram.alt" />
        <figcaption>{{ unit.diagram.caption }}<span>窄屏可横向滑动查看。</span></figcaption>
      </figure>

      <section class="memory-unit-worked" aria-labelledby="memory-unit-worked-title">
        <h2 id="memory-unit-worked-title">一步一步做一题</h2>
        <p class="memory-unit-problem">{{ unit.workedProblem }}</p>
        <ol><li v-for="step in unit.workedSteps" :key="step">{{ step }}</li></ol>
        <p><strong>结论：</strong>{{ unit.conclusion }}</p>
      </section>

      <aside class="memory-unit-boundary"><strong>适用边界：</strong>{{ unit.boundary }}</aside>

      <section v-if="trueExam" class="memory-unit-exam" aria-labelledby="memory-unit-exam-title">
        <h2 id="memory-unit-exam-title">用已核验真题检查理解</h2>
        <p>题面来自现有双源核验台账，解析与迁移题为原创；此处只作随堂自测，不写入正式成绩。</p>
        <PastExamQuestionCard :key="trueExam.source_id" :question="trueExam" />
      </section>

      <section class="memory-unit-check" aria-labelledby="memory-unit-check-title">
        <h2 id="memory-unit-check-title">换一道题，自己试试</h2>
        <p>原创随堂自测。选定后再提交，解析不会提前展开。</p>
        <fieldset :disabled="submitted">
          <legend>{{ unit.check.prompt }}</legend>
          <label v-for="option in unit.check.options" :key="option.key">
            <input v-model="selected" type="radio" :value="option.key" :name="`memory-unit-${unit.number}`" />
            <span>{{ option.key }}. {{ option.text }}</span>
          </label>
        </fieldset>
        <button v-if="!submitted" type="button" :disabled="!selected" @click="submitted = true">提交这题</button>
        <div v-else class="memory-unit-result" role="status">
          <p>{{ selected === unit.check.answer ? "答对了。" : "再看一步机制。" }}正确选项是 {{ unit.check.answer }}。</p>
          <p>{{ unit.check.explanation }}</p>
          <button type="button" class="secondary-button" @click="selected = ''; submitted = false">重新作答</button>
        </div>
      </section>

      <nav class="memory-unit-next" aria-label="前后单元">
        <RouterLink :to="unitTarget(unit.number - 1)">← 上一单元</RouterLink>
        <RouterLink v-if="unit.number < 8" :to="unitTarget(unit.number + 1)">下一单元 →</RouterLink>
        <RouterLink v-else :to="{ name: 'exam-408', query: { courseId } }">返回正式 408 路线</RouterLink>
      </nav>
    </article>
  </main>
</template>

<style scoped>
.memory-unit-page { max-width: 1040px; }
.memory-unit-nav { display: flex; justify-content: space-between; align-items: center; gap: 1rem; margin-bottom: 2.5rem; }
.memory-unit-nav ol { display: flex; flex-wrap: wrap; gap: .35rem; margin: 0; padding: 0; list-style: none; }
.memory-unit-nav ol a { display: grid; place-items: center; min-width: 2.3rem; min-height: 2.3rem; border: 1px solid #bed0bf; border-radius: 50%; color: #245c48; text-decoration: none; }
.memory-unit-nav ol a[aria-current="page"] { background: #245c48; color: white; }
.memory-unit-header { max-width: 820px; padding-bottom: 2rem; border-bottom: 1px solid #bfcfc3; }
.memory-unit-header h1 { font-size: clamp(2.3rem, 5vw, 4.2rem); line-height: 1.12; letter-spacing: -.04em; }
.memory-unit-header > p:not(.route-kicker) { font-size: 1.1rem; line-height: 1.75; }
.memory-unit-header small { color: #71543b; line-height: 1.6; }
.memory-unit-article { max-width: 740px; margin: 3rem auto 0; }
.memory-unit-article section { margin-bottom: 3rem; }
.memory-unit-diagram { max-width: 100%; overflow-x: auto; margin: 0 0 3rem; padding: 1rem; border: 1px solid #c7d6c8; border-radius: 1rem; background: #f9fbf7; }
.memory-unit-diagram img { display: block; width: 100%; min-width: 650px; height: auto; margin: auto; }
.memory-unit-diagram figcaption { margin-top: .65rem; color: #526257; line-height: 1.6; }
.memory-unit-diagram figcaption span { display: none; }
.memory-unit-article h2 { font-size: clamp(1.55rem, 3vw, 2rem); line-height: 1.3; }
.memory-unit-article p, .memory-unit-article li { font-size: 1.04rem; line-height: 1.95; }
.memory-unit-worked { border-top: 1px solid #c7d6c8; border-bottom: 1px solid #c7d6c8; padding: 2rem 0; }
.memory-unit-worked ol { padding-left: 1.5rem; }
.memory-unit-worked li { padding-left: .3rem; margin-bottom: .8rem; }
.memory-unit-problem { font-weight: 700; }
.memory-unit-boundary { padding: 1.15rem 1.3rem; margin-bottom: 3rem; background: #f6efe8; border-left: 3px solid #a5653e; line-height: 1.8; }
.memory-unit-check fieldset { border: 0; padding: 0; margin: 0 0 1rem; }
.memory-unit-check legend { font-weight: 700; line-height: 1.75; margin-bottom: .75rem; }
.memory-unit-check label { display: flex; align-items: flex-start; gap: .7rem; margin: .55rem 0; line-height: 1.7; cursor: pointer; }
.memory-unit-check input { margin-top: .4rem; }
.memory-unit-result { margin-top: 1rem; padding: 1rem 1.2rem; background: #edf4ed; border-left: 3px solid #245c48; }
.memory-unit-result p { margin-bottom: .7rem; }
.memory-unit-next { display: flex; justify-content: space-between; gap: 1rem; border-top: 1px solid #c7d6c8; padding-top: 1.5rem; margin-bottom: 2rem; }
@media (max-width: 600px) {
  .memory-unit-nav { align-items: flex-start; flex-direction: column; }
  .memory-unit-nav ol { gap: .5rem; }
  .memory-unit-article { margin-top: 2rem; }
  .memory-unit-article p, .memory-unit-article li { font-size: 1rem; }
  .memory-unit-diagram figcaption span { display: inline; margin-left: .4rem; }
}
</style>
