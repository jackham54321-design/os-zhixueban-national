<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { RouterLink, useRoute } from "vue-router";

import { loadWrongBook, type WrongBookItem } from "../api";
import { topicLabel } from "../learningLabels";
import ExamTrainingReviewList from "./ExamTrainingReviewList.vue";
import { useLayoutSample } from "../uiPreferences";
const layoutSample = useLayoutSample();

const props = defineProps<{ accessToken: string }>();
const route = useRoute();
const items = ref<WrongBookItem[]>([]);
const loading = ref(false);
const error = ref<string | null>(null);
const pathFilter = ref("");
const chapterFilter = ref("");
const pointFilter = ref("");
const typeFilter = ref("");
const showFilters = ref(false);
const filterCount = computed(() => [pathFilter.value, chapterFilter.value, pointFilter.value, typeFilter.value].filter(Boolean).length);
const category = ref("course");
let generation = 0;

const courseId = computed(() => typeof route.query.courseId === "string" ? route.query.courseId : "");
watch(() => route.query.category, value => { category.value = value === "true_exam" ? "true_exam" : "course"; }, { immediate: true });
watch(() => route.query.pathType, value => {
  pathFilter.value = typeof value === "string" && ["beginner", "final_review", "exam_408"].includes(value) ? value : "";
}, { immediate: true });
const chapters = computed(() => [...new Set(items.value.map((item) => item.chapter))]);
const points = computed(() => [...new Set(items.value.flatMap((item) => item.knowledge_point_names))]);
const questionTypes = computed(() => [...new Set(items.value.map((item) => item.question_type))]);
const filtered = computed(() => items.value.filter((item) =>
  (!pathFilter.value || item.path_type === pathFilter.value) &&
  (!chapterFilter.value || item.chapter === chapterFilter.value) &&
  (!pointFilter.value || item.knowledge_point_names.includes(pointFilter.value)) &&
  (!typeFilter.value || item.question_type === typeFilter.value)
));

function answerText(value: unknown): string {
  return typeof value === "string" ? value : JSON.stringify(value);
}
function withOption(value: unknown, options: unknown) {
  const key = answerText(value);
  if (!options || Array.isArray(options) || typeof options !== "object" || !Object.hasOwn(options,key)) return key;
  const text = (options as Record<string,unknown>)[key];
  return typeof text === "string" ? key + " · " + text : key;
}

async function load(): Promise<void> {
  const current = ++generation;
  items.value = [];
  error.value = null;
  if (!courseId.value) {
    error.value = "缺少课程信息，请从学习首页重新进入。";
    return;
  }
  loading.value = true;
  try {
    const response = await loadWrongBook(props.accessToken, courseId.value);
    if (current === generation) items.value = response.items;
  } catch {
    if (current === generation) error.value = "暂时无法读取错题，请稍后重试。";
  } finally {
    if (current === generation) loading.value = false;
  }
}

watch(() => [props.accessToken, courseId.value], () => { void load(); }, { immediate: true });
</script>

<template>
  <main class="learning-page learning-mistakes">
    <header class="learning-section-heading">
      <p class="route-kicker">学习记录</p>
      <h1>我的错题</h1>
      <p>只显示自己的记录。课程与真题练习分开保存，正式成绩不受影响。</p>
      <RouterLink v-if="route.query.pathType === 'exam_408' && courseId" :to="{path:'/learn/408', query:{courseId}}">返回 408 课程</RouterLink>
      <RouterLink v-else to="/learn">返回学习首页</RouterLink>
    </header>
    <div v-if="courseId" class="learning-actions" role="group" aria-label="错题分类">
      <button type="button" :aria-pressed="category === 'course'" @click="category = 'course'">课程练习</button>
      <button type="button" :aria-pressed="category === 'true_exam'" @click="category = 'true_exam'">真题练习</button>
    </div>
    <ExamTrainingReviewList v-if="category === 'true_exam'" :access-token="accessToken" :course-id="courseId" />
    <template v-else>
    <p v-if="loading" role="status">正在读取错题…</p>
    <div v-else-if="error" role="alert"><p>{{ error }}</p><button v-if="courseId" type="button" @click="load">重新读取错题</button></div>
    <template v-else>
      <button type="button" class="mistake-filter-toggle" :aria-expanded="showFilters" aria-controls="mistake-filters"
        @click="showFilters = !showFilters">
        <span>{{ filterCount ? `已选 ${filterCount} 项 · ` : "" }}共 {{ filtered.length }} 道</span>
        <span>{{ showFilters ? "收起筛选 −" : "筛选 ＋" }}</span>
      </button>
      <div id="mistake-filters" class="mistake-filters" :class="{ 'filters-open': showFilters }">
        <label>学习路径
          <select v-model="pathFilter">
            <option value="">全部</option>
            <option value="beginner">初学者</option>
            <option value="final_review">期末复习</option>
            <option value="exam_408">考研 408</option>
          </select>
        </label>
        <label>章节
          <select v-model="chapterFilter"><option value="">全部</option><option v-for="chapter in chapters" :key="chapter">{{ chapter }}</option></select>
        </label>
        <label>知识点
          <select v-model="pointFilter"><option value="">全部</option><option v-for="point in points" :key="point" :value="point">{{ topicLabel(point) }}</option></select>
        </label>
        <label>题型
          <select v-model="typeFilter"><option value="">全部</option><option v-for="type in questionTypes" :key="type">{{ type }}</option></select>
        </label>
      </div>
      <p v-if="!items.length">还没有需要回看的错题。</p>
      <p v-else-if="!filtered.length">当前筛选条件下没有错题。</p>
      <details data-fold-section="wrong-question" :data-ui-key="`wrong-question-${item.entry_id}`" v-for="item in filtered" :key="item.entry_id" class="mistake-card">
        <summary class="fold-summary"><h2>{{ item.prompt }} <small class="fold-count">{{ item.content_version_label }} · 累计出错 {{ item.error_count }} 次</small></h2></summary>
        <p>{{ item.chapter }} · {{ item.question_type }} · {{ item.content_version_label }}</p>

        <p v-if="item.knowledge_point_names.length">相关知识点：{{ item.knowledge_point_names.map(topicLabel).join("、") }}</p>
        <dl v-if="layoutSample" class="answer-pair">
          <div><dt>我的答案</dt><dd>{{ withOption(item.response,item.options) }}</dd></div>
          <div><dt>参考答案</dt><dd>{{ item.standard_answer === null ? '暂未提供' : withOption(item.standard_answer,item.options) }}</dd></div>
        </dl>
        <template v-else>
          <p>我的答案：{{ answerText(item.response) }}</p>
          <p>参考答案：{{ item.standard_answer ?? "暂未提供" }}</p>
        </template>
        <p>{{ item.explanation ?? "这道题的逐步解析还在补充中。" }}</p>

        <RouterLink v-if="item.target_url" :to="item.target_url">返回当前课程补学</RouterLink>
        <p v-else>这是历史版本记录，可回看但不能在当前课程直接续做。</p>
      </details>
    </template>
    </template>
  </main>
</template>

<style scoped>
.mistake-filter-toggle { display: none; }
@media (max-width: 700px) {
  .learning-mistakes .mistake-filter-toggle {
    display: flex; justify-content: space-between; align-items: center;
    width: 100%; min-height: 44px; margin: 12px 0; padding: 10px 12px;
    background: var(--panel); color: var(--accent); border: 1px solid var(--line);
  }
  .learning-mistakes .mistake-filters:not(.filters-open) { display: none; }
  .learning-mistakes .learning-section-heading { gap: 4px; margin: 0 0 10px; }
  .learning-mistakes .learning-section-heading :is(p,h1) { margin-block: 0; }
  .learning-mistakes .learning-actions { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin: 0; }
  .learning-mistakes .learning-actions button { padding: 6px; min-height: 44px; }
  .learning-mistakes .learning-actions button[aria-pressed=false] { background: var(--panel); color: var(--accent); }
}
</style>
