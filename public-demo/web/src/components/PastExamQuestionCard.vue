<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from "vue";

import { loadKnowledgePointAsset, type PastExamQuestion } from "../api";

const props = defineProps<{ question: PastExamQuestion; accessToken?: string }>();
const figureUrls = ref<Record<number, string>>({});
const figureErrors = ref<Record<number, boolean>>({});
const ownedFigureUrls = new Set<string>();
let figureGeneration = 0;
function releaseFigures(): void {
  for (const url of ownedFigureUrls) URL.revokeObjectURL(url);
  ownedFigureUrls.clear();
}
watch(() => [props.question.question_sha256, props.accessToken], async () => {
  const generation = ++figureGeneration;
  releaseFigures();
  figureUrls.value = {};
  figureErrors.value = {};
  await Promise.all((props.question.prompt_blocks ?? []).map(async (block, index) => {
    if (block.kind !== "image") return;
    if (!block.asset_url) { figureErrors.value[index] = true; return; }
    if (!props.accessToken) { figureUrls.value[index] = block.asset_url; return; }
    try {
      const blob = await loadKnowledgePointAsset(props.accessToken, block.asset_url);
      const url = URL.createObjectURL(blob);
      if (generation !== figureGeneration) { URL.revokeObjectURL(url); return; }
      ownedFigureUrls.add(url);
      figureUrls.value[index] = url;
    } catch {
      if (generation === figureGeneration) figureErrors.value[index] = true;
    }
  }));
}, { immediate: true });
onBeforeUnmount(() => { figureGeneration++; releaseFigures(); });
const expanded = ref(false);
const selectedAnswer = ref<string | null>(null);
const submitted = ref(false);
const transferAnswer = ref<string | null>(null);
const transferSubmitted = ref(false);
const writtenAnswers = ref<Record<number, string>>({});
const isComprehensive = computed(() => props.question.question_type === "comprehensive");
const isDisputed = computed(() => props.question.answer_verification_status === "disputed");
const canReveal = computed(() => isComprehensive.value
  ? (props.question.subquestions?.length ?? 0) > 0
    && props.question.subquestions!.every(part => writtenAnswers.value[part.number]?.trim())
  : Boolean(selectedAnswer.value));
const storageKey = computed(() => `os408-past-exam:${props.question.source_id}:${props.question.question_sha256}`);
const optionKeys = ["A", "B", "C", "D"] as const;
const answerPanelId = computed(
  () => `past-exam-answer-${props.question.source_id.replace(/[^a-zA-Z0-9_-]/g, "-")}`
);

function toggleAnswer(): void {
  if (!canReveal.value) return;
  submitted.value = true;
  expanded.value = !expanded.value;
}

watch(storageKey, () => {
  selectedAnswer.value = null;
  writtenAnswers.value = {};
  submitted.value = false;
  expanded.value = false;
  transferAnswer.value = null;
  transferSubmitted.value = false;
  try {
    const saved = JSON.parse(sessionStorage.getItem(storageKey.value) ?? "null");
    if (!saved || typeof saved !== "object") return;
    if (optionKeys.includes(saved.selectedAnswer)) selectedAnswer.value = saved.selectedAnswer;
    for (const part of props.question.subquestions ?? []) {
      if (typeof saved.writtenAnswers?.[part.number] === "string") {
        writtenAnswers.value[part.number] = saved.writtenAnswers[part.number];
      }
    }
    submitted.value = saved.submitted === true && canReveal.value;
    expanded.value = submitted.value && saved.expanded === true;
  } catch { /* Storage can be unavailable; the question remains usable. */ }
}, { immediate: true });
watch([selectedAnswer, writtenAnswers, submitted, expanded], () => {
  try {
    sessionStorage.setItem(storageKey.value, JSON.stringify({
      selectedAnswer: selectedAnswer.value, writtenAnswers: writtenAnswers.value,
      submitted: submitted.value, expanded: expanded.value
    }));
  } catch { /* This self-check never requires browser storage. */ }
}, { deep: true });
</script>

<template>
  <article :id="`past-exam-${question.source_id}`" class="past-exam-card" :aria-labelledby="`${answerPanelId}-title`">
    <header class="past-exam-card-heading">
      <div>
        <p class="past-exam-kicker">{{ isComprehensive ? "综合题" : "选择题" }}</p>
        <h4 :id="`${answerPanelId}-title`">
          {{ question.year }} 年 · 第 {{ question.exam_question_number }} 题
        </h4>
      </div>
      <div class="past-exam-provenance" aria-label="题目来源说明">
        <span>{{ question.provenance_kind === "supplied_documents" ? "所供资料核对" : "双源核验" }}</span>
        <span v-if="isDisputed">答案待核 · 不判对错</span>
        <span>原创解析</span>
      </div>
    </header>

    <p v-if="question.version_note" class="past-exam-version-note">版本说明：{{ question.version_note }}</p>
    <div v-if="question.prompt_blocks?.length" class="past-exam-prompt">
      <template v-for="(block, index) in question.prompt_blocks" :key="index">
        <div v-if="block.kind === 'table'" class="past-exam-table-scroll" tabindex="0" aria-label="题设数据表，可横向滚动">
          <table><thead><tr><th v-for="(header, column) in block.headers" :key="column">{{ header }}</th></tr></thead>
            <tbody><tr v-for="(row, rowIndex) in block.rows" :key="rowIndex"><td v-for="(cell, column) in row" :key="column">{{ cell }}</td></tr></tbody>
          </table>
        </div>
        <pre v-else-if="block.kind === 'code'" class="past-exam-code"><code>{{ block.text }}</code></pre>
        <figure v-else-if="block.kind === 'image'">
          <img v-if="figureUrls[index]" :src="figureUrls[index]" :alt="block.text ?? ''" loading="lazy" />
          <p v-else-if="figureErrors[index]" role="alert">图示载入失败，请刷新重试；文字与表格题设仍保留在本题中。</p>
          <p v-else role="status">正在读取题设图示…</p>
          <figcaption>{{ block.text }}</figcaption>
          <a v-if="figureUrls[index]" :href="figureUrls[index]" target="_blank" rel="noopener noreferrer">查看完整图示 ↗</a>
        </figure>
        <p v-else>{{ block.text }}</p>
      </template>
    </div>
    <p v-else class="past-exam-prompt">{{ question.prompt }}</p>
    <fieldset v-if="!isComprehensive" class="past-exam-options" aria-label="题目选项">
      <label v-for="key in optionKeys" :key="key">
        <input v-model="selectedAnswer" type="radio" :name="`${answerPanelId}-choice`" :value="key" :disabled="submitted" />
        <span>{{ `${key}. ${question.options[key]}` }}</span>
      </label>
    </fieldset>
    <section v-else class="past-exam-subquestions" aria-label="综合题分问作答">
      <div v-for="part in question.subquestions" :key="part.number">
        <label :for="`${answerPanelId}-part-${part.number}`">{{ part.label ?? `（${part.number}）` }}{{ part.prompt }}</label>
        <textarea :id="`${answerPanelId}-part-${part.number}`" v-model="writtenAnswers[part.number]" rows="4" placeholder="写下计算、理由或伪代码；不必与参考答案逐字相同" />
      </div>
    </section>
    <p class="past-exam-self-check-note">课内自查，不记正式成绩。作答保存在当前浏览器会话，不同步到账号。</p>

    <ul class="past-exam-tags" aria-label="能力标签">
      <li v-for="tag in question.capability_tags" :key="tag">{{ tag }}</li>
    </ul>

    <button
      type="button"
      class="past-exam-reveal"
      data-action="reveal-past-exam-answer"
      :aria-expanded="expanded"
      :aria-controls="answerPanelId"
      :disabled="!canReveal"
      @click="toggleAnswer"
    >
      {{ expanded ? "收起解析" : isComprehensive ? "完成分问，查看参考答案与自查要点" : "确认选择，查看答案与原创解析" }}
    </button>

    <p v-if="submitted && !isComprehensive">你的选择：{{ selectedAnswer }} · {{ isDisputed ? "答案存在争议，暂不判对错" : selectedAnswer === question.standard_answer ? "答对了" : "再看看解析" }}</p>

    <section v-if="expanded" :id="answerPanelId" class="past-exam-answer">
      <p v-if="!isComprehensive && !isDisputed" class="past-exam-standard-answer">
        标准答案：<strong>{{ question.standard_answer }}</strong>
      </p>
      <p v-if="isDisputed">参考版本列出的选项：{{ question.answer_candidates?.join("／") }}。疑点未闭合，不提供确定的评分答案。</p>
      <section v-if="isComprehensive" class="past-exam-reference-parts" aria-label="逐问参考答案">
        <div v-for="part in question.subquestions" :key="part.number">
          <h5>{{ part.label ?? `第 ${part.number} 问` }} · 对照你的推导</h5>
          <p class="past-exam-reference-text">{{ part.reference_answer }}</p>
          <ul><li v-for="checkpoint in part.checkpoints" :key="checkpoint">{{ checkpoint }}</li></ul>
        </div>
        <p>自查关注条件、步骤和结论，不是自动评分，也不以关键词匹配代替推导。</p>
      </section>
      <div class="past-exam-logic">
        <h5>这题到底在考什么</h5>
        <p>{{ question.original_explanation.answer_logic }}</p>
      </div>
      <div class="past-exam-rule">
        <h5>考场判断口令</h5>
        <p>{{ question.original_explanation.decision_rule }}</p>
      </div>
      <dl v-if="!isComprehensive" class="past-exam-option-analysis">
        <div v-for="key in optionKeys" :key="key">
          <dt>{{ `${key} · ${question.original_explanation.option_analysis[key]}` }}</dt>
        </div>
      </dl>

      <section v-if="question.original_transfer_question" class="past-exam-transfer" aria-label="原创迁移题">
        <p class="past-exam-kicker">迁移练习</p>
        <h5>{{ question.original_transfer_question.prompt }}</h5>
        <fieldset class="past-exam-options" aria-label="迁移题选项">
          <label v-for="key in optionKeys" :key="key">
            <input v-model="transferAnswer" type="radio" :name="`${answerPanelId}-transfer`" :value="key" :disabled="transferSubmitted" />
            <span>{{ `${key}. ${question.original_transfer_question.options[key]}` }}</span>
          </label>
        </fieldset>
        <button type="button" data-action="submit-transfer-answer" :disabled="!transferAnswer || transferSubmitted" @click="transferSubmitted = true">
          提交迁移题
        </button>
        <p v-if="transferSubmitted">
          你的选择：{{ transferAnswer }} · 参考答案：<strong>{{ question.original_transfer_question.standard_answer }}</strong>
          · {{ question.original_transfer_question.explanation }}
        </p>
      </section>
    </section>

    <details class="past-exam-verification">
      <summary>{{ question.provenance_kind === "supplied_documents" ? "查看所供资料与物理页码" : question.material_sources?.length ? "查看公开核验及本机对照页码" : "查看两条核验记录" }}</summary>
      <ul>
        <li v-for="source in question.verification_sources" :key="source.url">
          <a :href="source.url" target="_blank" rel="noopener noreferrer">
            {{ source.publisher }}
          </a>
          <span>核验于 {{ source.accessed_at }}</span>
        </li>
      </ul>
      <ul v-if="question.material_sources?.length">
        <li v-for="(source, index) in question.material_sources" :key="index">
          {{ source.role === "question" ? "题设" : "参考答案" }}：{{ source.title }} · {{ source.pages.length === source.document_page_count ? "PDF全卷" : `PDF第 ${source.pages.join("、")} 页` }} / 共 {{ source.document_page_count }} 页
          <span>资料指纹 {{ source.document_sha256.slice(0, 12) }}…</span>
        </li>
      </ul>
      <p>题面指纹 {{ question.question_sha256.slice(0, 12) }}…</p>
    </details>
  </article>
</template>

<style scoped>
.past-exam-card { min-width: 0; scroll-margin-top: 128px; font-size: var(--exam408-reading-size, inherit); }
.past-exam-prompt { font-weight: 400; font-size: inherit; line-height: 1.95; }
.past-exam-version-note, .past-exam-self-check-note { font-size: .85em; line-height: 1.7; color: #655e51; }
.past-exam-version-note { padding: .9rem; border-left: 3px solid #a17c35; background: #fbf3df; }
.past-exam-table-scroll { max-width: 100%; overflow-x: auto; margin: 1rem 0; }
table { border-collapse: collapse; width: 100%; font-size: .92em; }
th, td { padding: .6rem; border: 1px solid #dad6ca; text-align: left; }
.past-exam-code { max-width: 100%; padding: 1rem; white-space: pre-wrap; overflow-wrap: anywhere; background: #f3f2ed; font-size: .86em; line-height: 1.6; }
.past-exam-subquestions > div, .past-exam-reference-parts > div { margin: 1.25rem 0; }
.past-exam-subquestions label { display: block; line-height: 1.75; margin-bottom: .6rem; }
textarea { width: 100%; min-height: 8rem; box-sizing: border-box; padding: .85rem; font: inherit; line-height: 1.7; border: 1px solid #b9bdb1; border-radius: .65rem; background: #fffefb; resize: vertical; }
.past-exam-reference-text { white-space: pre-wrap; overflow-wrap: anywhere; }
figure { margin: 20px 0; }
img { max-width: 100%; height: auto; }
textarea:focus-visible, .past-exam-table-scroll:focus-visible { outline: 3px solid #346e55; outline-offset: 3px; }
</style>
