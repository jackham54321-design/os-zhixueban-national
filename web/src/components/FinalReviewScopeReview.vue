<script setup lang="ts">
import { computed, ref } from "vue";
import { useRoute } from "vue-router";
import scope from "../data/finalReviewScope.json";
import { releasedSchoolFinalCourse } from "../schoolFinalRelease";
defineProps<{ accessToken?: string; refreshKey?: number }>();

type Decision = "pending" | "yes" | "no";
type ReviewItem = { id: string; year: string; number: number; kind: string; title: string;
  question: { text: string; parts: string[]; tables: { caption: string; headers: string[]; rows: string[][] }[] };
  filename: string; line_start: number; line_end: number; existing_slug: string | null; related_ids: string[] };
const items = scope.items as ReviewItem[];
const route = useRoute();
const courseId = typeof route.query.courseId === "string" ? route.query.courseId : scope.course_id;
const storageKey = `os-final-source-scope-v1:${courseId}`;
const adoptedReview = releasedSchoolFinalCourse(courseId) && scope.status === "scope_review_complete";
const decisions = ref<Record<string, Decision>>(Object.fromEntries(scope.items.map(item => [item.id, adoptedReview ? item.decision as Decision : "pending"])));
const note = ref("");
try {
  const stored = JSON.parse(localStorage.getItem(storageKey) ?? "null");
  if (stored && typeof stored === "object") for (const item of scope.items) {
    if (["yes", "no", "pending"].includes(stored[item.id])) decisions.value[item.id] = stored[item.id];
  }
} catch { note.value = "暂时无法读取上次审核，可以重新选择。"; }
const counts = computed(() => ({
  yes: Object.values(decisions.value).filter(x => x === "yes").length,
  no: Object.values(decisions.value).filter(x => x === "no").length
}));
function save() {
  try {
    localStorage.setItem(storageKey, JSON.stringify(decisions.value));
    note.value = "审核已保存在此浏览器。请回到聊天告诉我“已审完”；未确认的题目继续留在待审区。";
  } catch { note.value = "浏览器未能保存，请直接在聊天按题号告诉我哪些考、哪些不考。"; }
}
</script>

<template>
  <section class="learning-page" aria-labelledby="scope-review-title">
    <nav class="learning-breadcrumb"><RouterLink :to="{ path: '/learn/final', query: { courseId } }">← 期末复习</RouterLink></nav>
    <header class="learning-page-heading"><div>
      <p class="route-kicker">先确认本校考什么</p>
      <h2 id="scope-review-title">这16道网络题，哪些值得留下？</h2>
      <p v-if="adoptedReview" data-adopted-scope>本批审核已采用：6题保留为范围线索，10题剔除。讲解优先回到老师原练习；这些网络卷仍不标为本校真题。</p>
      <p>两份2022、2023整理卷来自网上，不是本校真题。请根据老师实际讲过、练过和考过的内容选择；不确定可以先跳过。</p>
      <p>先按老师明确的复习范围和布置的练习拿基础分，再做同范围变式冲高分。课件只补必要解释，出现过不等于必考。</p>
    </div></header>
    <p class="learning-section scope-count" aria-live="polite">确认考 {{ counts.yes }} 题 · 不考 {{ counts.no }} 题 · 待确认 {{ scope.items.length - counts.yes - counts.no }} 题</p>
    <section v-for="item in items" :key="item.id" class="learning-section scope-item" :data-scope-item="item.id">
      <div class="scope-item-heading">
        <h3>{{ item.id }} · {{ item.title }}</h3>
        <select v-model="decisions[item.id]" :aria-label="`${item.id}是否考查`" @change="note = ''">
          <option value="pending">待确认</option><option value="yes">考，保留</option><option value="no">不考，剔除</option>
        </select>
      </div>
      <p class="scope-origin">网络{{ item.year }}整理卷 · {{ item.kind }}第{{ item.number }}题{{ item.existing_slug ? ' · 已有独立页面，现移入待审区' : '' }}</p>
      <p v-if="item.related_ids?.length" class="scope-origin">主题相关：{{ item.related_ids.join('、') }}。问法不同，可对照判断，不作为两份独立必学负担。</p>
      <details><summary>查看完整题目和来源定位</summary>
        <p>{{ item.question.text }}</p>
        <div v-for="table in item.question.tables" :key="table.caption" class="scope-table" tabindex="0" :aria-label="table.caption">
          <table><caption>{{ table.caption }}</caption><thead><tr><th v-for="heading in table.headers" :key="heading">{{ heading }}</th></tr></thead>
            <tbody><tr v-for="(row, i) in table.rows" :key="i"><td v-for="(cell, j) in row" :key="j">{{ cell }}</td></tr></tbody></table>
        </div>
        <ol><li v-for="part in item.question.parts" :key="part">{{ part }}</li></ol>
        <p class="scope-origin">原文件：{{ item.filename }}；实际行{{ item.line_start }}—{{ item.line_end }}。没有原PDF，不把Markdown的“Page”标签当作物理页码。</p>
        <RouterLink v-if="item.existing_slug" :to="{ path: `/learn/final/problems/${item.existing_slug}`, query: { courseId } }">查看已有讲解</RouterLink>
      </details>
    </section>
    <div class="scope-save"><button type="button" @click="save">保存这批审核</button><p role="status">{{ note }}</p></div>
  </section>
</template>

<style scoped>
.scope-item-heading{display:flex;align-items:start;justify-content:space-between;gap:1rem}.scope-item-heading h3{margin:0;line-height:1.65}.scope-item select{width:auto;min-width:8em;flex-shrink:0}.scope-origin{font-size:14px;color:var(--muted);overflow-wrap:anywhere}.scope-item details{margin-top:1rem}.scope-item details p,.scope-item li{line-height:1.9;overflow-wrap:anywhere}.scope-item summary{cursor:pointer;color:var(--accent);font-weight:700}.scope-table{overflow-x:auto}table{border-collapse:collapse;min-width:100%}th,td{padding:.65rem;border:1px solid var(--line)}.scope-save{position:sticky;bottom:0;background:var(--paper,#faf9f3);padding:1rem;border-top:1px solid var(--line)}.scope-save p:empty{display:none}.scope-count{font-weight:700;color:var(--accent)}@media(max-width:540px){.scope-item-heading{flex-direction:column}.scope-item select{width:100%}}
</style>
