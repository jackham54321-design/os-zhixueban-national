<script setup lang="ts">
import { computed, ref } from "vue";

import type { PracticeReviewQuestion } from "../api";

const props = withDefaults(defineProps<{ question: PracticeReviewQuestion; reviewMode?: boolean }>(), {
  reviewMode: false
});
const expanded = ref(false);
const selectedAnswer = ref<string | null>(null);
const submitted = ref(false);
const optionKeys = ["A", "B", "C", "D"] as const;
const answerPanelId = computed(
  () => `practice-review-${props.question.source_id.replace(/[^a-zA-Z0-9_-]/g, "-")}`
);
</script>

<template>
  <article class="practice-review-card" :data-question-id="question.source_id">
    <header class="practice-review-heading">
      <div>
        <p class="past-exam-kicker">原创配套题 · {{ question.difficulty }}</p>
        <h4>{{ question.prompt }}</h4>
      </div>
      <span>可自动评分</span>
    </header>

    <ol v-if="reviewMode" class="past-exam-options" aria-label="原创题选项">
      <li v-for="key in optionKeys" :key="key">
        <span>{{ `${key}. ${question.options[key]}` }}</span>
      </li>
    </ol>
    <fieldset v-else class="past-exam-options" aria-label="原创题选项">
      <label v-for="key in optionKeys" :key="key">
        <input v-model="selectedAnswer" type="radio" :name="`${answerPanelId}-choice`" :value="key" :disabled="submitted" />
        <span>{{ `${key}. ${question.options[key]}` }}</span>
      </label>
    </fieldset>

    <ul class="past-exam-tags" aria-label="错因标签">
      <li v-for="tag in question.misconception_tags" :key="tag">{{ tag }}</li>
    </ul>

    <button
      type="button"
      class="practice-review-reveal"
      data-action="reveal-practice-review-answer"
      :aria-expanded="expanded"
      :aria-controls="answerPanelId"
      :disabled="!reviewMode && !selectedAnswer"
      @click="submitted = true; expanded = !expanded"
    >
      {{ expanded ? "收起答案，检查下一题" : "展开标准答案与逐项原创解析" }}
    </button>

    <section v-if="expanded" :id="answerPanelId" class="practice-review-answer">
      <p v-if="!reviewMode">你的选择：{{ selectedAnswer }} · {{ selectedAnswer === question.standard_answer ? "答对了" : "再看看解析" }}</p>
      <p>标准答案：<strong>{{ question.standard_answer }}</strong></p>
      <p>{{ question.original_explanation.answer_logic }}</p>
      <ul>
        <li v-for="key in optionKeys" :key="key">
          {{ `${key} · ${question.original_explanation.option_analysis[key]}` }}
        </li>
      </ul>
    </section>
  </article>
</template>
