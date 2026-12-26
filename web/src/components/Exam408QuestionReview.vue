<script setup lang="ts">
import { computed, nextTick, ref } from "vue";
import type { PastExamQuestion } from "../api";
import document from "../content/exam408Review.generated.json";
import PastExamQuestionCard from "./PastExamQuestionCard.vue";

type ReviewQuestion = PastExamQuestion & { lesson_title: string; point_source_id: string };
const questions = document.questions as unknown as ReviewQuestion[];
const years = [...new Set(questions.map(question => question.year))].sort((a, b) => b - a);
const choiceCount = questions.filter(q => q.question_type === "single_choice").length;
const comprehensiveCount = questions.filter(q => q.question_type === "comprehensive").length;
const disputedCount = questions.filter(q => q.answer_verification_status === "disputed").length;
const params = new URLSearchParams(location.search);
const initialYear = Number(params.get("year"));
const year = ref(years.includes(initialYear) ? initialYear : 2026);
const search = ref("");
const fontSize = ref(18);
const selectedNumber = ref(Number(params.get("question")) || 45);
const visible = computed(() => questions.filter(question => question.year === year.value
  && (!search.value.trim() || (
    question.prompt + question.lesson_title + question.capability_tags.join(" ")
    + question.exam_question_number
  ).toLowerCase().includes(search.value.trim().toLowerCase()))));
const selected = computed(() => visible.value.find(
  question => question.exam_question_number === selectedNumber.value
) ?? visible.value[0]);
const currentId = computed(() => selected.value?.source_id ?? "");

function chooseYear(value: number): void {
  year.value = value;
  search.value = "";
  selectedNumber.value = 23;
  updateAddress();
}
function updateAddress(): void {
  const url = new URL(location.href);
  url.searchParams.set("year", String(year.value));
  url.searchParams.set("question", String(selected.value?.exam_question_number ?? 23));
  history.replaceState(null, "", url);
}
async function chooseQuestion(value: number): Promise<void> {
  selectedNumber.value = value;
  updateAddress();
  await nextTick();
  const heading = window.document.getElementById(`past-exam-answer-${currentId.value}-title`);
  if (!heading) return;
  heading.setAttribute("tabindex", "-1");
  heading.focus({ preventScroll: true });
  heading.scrollIntoView({ block: "start", behavior: "auto" });
}
const readingUrl = computed(() => selected.value
  ? document.reading_base + "?theme=fusion&lesson="
    + selected.value.point_source_id.replace("-KP-", "-L")
  : document.reading_base + "?theme=fusion");
</script>

<template>
  <main class="exam-review" :style="{ '--review-font': `${fontSize}px` }">
    <header class="review-hero">
      <p class="review-kicker">OPERATING SYSTEMS / {{ years.at(-1) }}—{{ years[0] }}</p>
      <h1>{{ years.length }}年真题，<br />每一道都认真走过。</h1>
      <p class="review-lead">{{ choiceCount }} 道选择题 · {{ comprehensiveCount }} 道综合题。沿着条件推导，写下自己的答案，再对照原创解析。</p>
      <div class="review-receipt"><span>{{ questions.length }} 题面已收录</span><span>{{ disputedCount }} 题答案待核，不判对错</span><span>本机审阅 · 未发布</span></div>
      <p v-for="item in document.scope_exceptions ?? []" :key="`${item.year}-${item.number}`" class="review-boundary">范围说明：{{ item.year }}-{{ item.number }} · {{ item.note }}</p>
      <p class="review-boundary">这是无需账号的本机自查页，复用课程中的原生题卡；不调用模型、不写正式成绩。所供整理版本不是官方原卷认证；来源与差异随题保留。</p>
    </header>
    <nav class="review-years" aria-label="选择考试年份">
      <button v-for="value in years" :key="value" :aria-pressed="year === value" @click="chooseYear(value)">{{ value }}<small>{{ questions.filter(q => q.year === value).length }} 题</small></button>
    </nav>
    <div class="review-layout">
      <aside class="review-index" aria-label="本年题目目录">
        <label for="review-search">找一道题</label>
        <input id="review-search" v-model="search" type="search" placeholder="题号、机制或关键词" />
        <p role="status">{{ year }} 年 · {{ visible.length }} 题</p>
        <button v-for="question in visible" :key="question.source_id"
          :aria-pressed="currentId === question.source_id" @click="chooseQuestion(question.exam_question_number)">
          <strong>{{ String(question.exam_question_number).padStart(2, "0") }}</strong>
          <span>{{ question.capability_tags[0] }}<small>{{ question.question_type === "comprehensive" ? "综合题" : "选择题" }}<template v-if="question.answer_verification_status === 'disputed'"> · 答案待核</template></small></span>
        </button>
      </aside>
      <section class="review-question" aria-label="题目与自查练习">
        <div v-if="selected" class="review-reading-bar">
          <a :href="readingUrl" target="_blank" rel="noopener noreferrer">回到课程：{{ selected.lesson_title }} ↗</a>
          <label>字大小 <select v-model.number="fontSize" aria-label="调整题目字大小"><option :value="16">16</option><option :value="18">18</option><option :value="20">20</option></select></label>
        </div>
        <PastExamQuestionCard v-if="selected" :key="selected.source_id" :question="selected" />
        <p v-else class="review-empty">没有找到这道题。可以换个词或清空搜索。</p>
      </section>
    </div>
    <footer>完整课程和正式学习记录仍通过已授权的课程版本访问。此页只提供本地、自主、未计分的题目审阅。</footer>
  </main>
</template>

<style scoped>
.exam-review { max-width: 1240px; margin: auto; padding: 56px 36px 32px; color: #2f392e; }
.review-hero { padding-bottom: 32px; border-bottom: 1px solid #d7dccf; }
.review-kicker { color: #567349; font-size: 12px; letter-spacing: .17em; }
h1 { font: 600 clamp(34px, 4.8vw, 62px)/1.35 "Songti SC", STSong, serif; letter-spacing: -.035em; margin: 22px 0; }
.review-lead { font-size: 18px; line-height: 1.9; max-width: 760px; color: #5c6756; }
.review-receipt { display: flex; flex-wrap: wrap; gap: 10px; margin-block: 24px; }
.review-receipt span { border: 1px solid #d2ddc4; background: #eff4e6; border-radius: 24px; padding: 8px 14px; font-size: 13px; }
.review-boundary { color: #73796b; font-size: 13px; line-height: 1.8; max-width: 840px; }
.review-years { display: flex; gap: 8px; flex-wrap: wrap; padding: 22px 0; }
button, select, input { font: inherit; color: inherit; }
button { cursor: pointer; background: #fffef8; border: 1px solid #d7dccf; border-radius: 10px; min-height: 48px; padding: 10px 14px; }
button[aria-pressed="true"] { background: #3d6149; color: #fff; border-color: #3d6149; }
.review-years button { min-width: 84px; text-align: center; font-weight: 600; }
small { display: block; margin-top: 4px; font-weight: 400; font-size: 11px; opacity: .75; }
.review-layout { display: grid; grid-template-columns: 240px minmax(0, 1fr); gap: 28px; align-items: start; }
.review-index { position: sticky; top: 20px; display: flex; flex-direction: column; gap: 8px; font-size: 13px; }
.review-index > label { font-weight: 600; }
.review-index input { width: 100%; box-sizing: border-box; padding: 12px; min-height: 48px; border: 1px solid #d7dccf; border-radius: 10px; background: #fffef8; }
.review-index > p { font-size: 12px; color: #73796b; }
.review-index button { display: flex; text-align: left; align-items: center; gap: 12px; }
.review-index strong { font: 600 20px/1.5 "Songti SC", serif; min-width: 28px; }
.review-index button span { line-height: 1.6; }
.review-question { min-width: 0; font-size: var(--review-font); }
.review-reading-bar { display: flex; justify-content: space-between; align-items: center; gap: 14px; padding: 12px 0 20px; flex-wrap: wrap; font-size: 13px; }
.review-reading-bar a { color: #436344; line-height: 1.7; }
.review-reading-bar select { min-height: 44px; padding: 6px; border: 1px solid #d7dccf; border-radius: 8px; background: #fffef8; }
.review-question :deep(.past-exam-card) { margin: 0; padding: 32px; background: #fffef8; border: 1px solid #d7dccf; border-radius: 16px; }
.review-question :deep(.past-exam-prompt) { font-size: var(--review-font); line-height: 1.95; }
.review-question :deep(.past-exam-options label) { font-size: var(--review-font); line-height: 1.8; }
.review-question :deep(.past-exam-reveal) { background: #3d6149; color: #fff; border-color: #3d6149; }
.review-question :deep(.past-exam-answer p) { line-height: 1.95; }
.review-empty { padding: 36px; border: 1px dashed #cbd5c0; border-radius: 16px; }
footer { margin-top: 44px; color: #73796b; font-size: 12px; line-height: 1.8; }
button:focus-visible, input:focus-visible, select:focus-visible, a:focus-visible { outline: 3px solid #448063; outline-offset: 3px; }
@media (max-width: 800px) {
  .exam-review { padding: 28px 16px; }
  .review-layout { grid-template-columns: 1fr; gap: 20px; }
  .review-index { position: static; display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .review-index > label, .review-index > input, .review-index > p { grid-column: 1 / -1; }
  .review-index button { padding: 10px; gap: 8px; }
  .review-question :deep(.past-exam-card) { padding: 20px 16px; }
  .review-years button { min-width: 0; flex: 1 0 16%; padding-inline: 8px; }
}
@media (prefers-reduced-motion: reduce) { * { scroll-behavior: auto; transition: none; } }
</style>
