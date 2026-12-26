<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { useRoute } from "vue-router";
import { useCourseAgentContext } from "../courseAgentContext";
import { schoolFinal, schoolFinalCourse } from "../schoolFinal";
import { ESSENTIAL_TO_CANONICAL_KP, useUnitLesson } from "../a2/unitRegistry";
import ZeroTypingCheck from "./ZeroTypingCheck.vue";
import TeachingBlockRenderer from "./TeachingBlockRenderer.vue";
import Exam408ReadingTools from "./Exam408ReadingTools.vue";
import SchoolFinalTopicProgress from "./SchoolFinalTopicProgress.vue";
import ProcessThreadWorkbench from "./ProcessThreadWorkbench.vue";
import CourseAssetLearningView from "./CourseAssetLearningView.vue";
import { guidedSchoolTopic, relatedSchoolQuestions, schoolTopicPracticeRoute, schoolScopeWriting } from "../schoolFinalPractice";
import fileHomework from "../data/schoolFinalFiles.json";
defineProps<{ accessToken: string }>();
const route = useRoute();
const topic = computed(() => schoolFinalCourse(route.query.courseId) ? schoolFinal.topics.find(t => t.id === route.params.topic) : undefined);
const lesson = useUnitLesson(() => topic.value && ESSENTIAL_TO_CANONICAL_KP[topic.value.id]);
const fontSize = ref(18), focused = ref(false);
const guidedRoot = ref<HTMLElement | null>(null);
const home = computed(() => ({path:'/learn/final',query:{courseId:route.query.courseId}}));
const guidedTopic = computed(() => topic.value && guidedSchoolTopic(topic.value.id));
const scopeWriting = computed(() => topic.value && schoolScopeWriting(topic.value.id));
const isDemo = (block: typeof schoolFinal.topics[number]['blocks'][number]) =>
  block.payload && !Array.isArray(block.payload) && block.payload.kind === 'supplemental_html_demo';
const demoBlocks = computed(() => topic.value?.blocks.filter(isDemo) ?? []);
const proseBlocks = computed(() => topic.value?.blocks.filter(block => !isDemo(block)) ?? []);
const readingOpen = ref(route.hash.startsWith('#teaching-block-'));
function toggleReading(event: Event) {
  readingOpen.value = (event.target as HTMLDetailsElement).open;
  if (!readingOpen.value) focused.value = false;
}
watch(() => route.hash, hash => { if (hash.startsWith('#teaching-block-')) readingOpen.value = true; });
watch(() => topic.value?.id, () => { readingOpen.value = route.hash.startsWith('#teaching-block-'); focused.value = false; });
const practiceLink = computed(() => topic.value && schoolTopicPracticeRoute(topic.value, String(route.query.courseId ?? '')));
const hasMatchingQuestions = computed(() => Boolean(topic.value && relatedSchoolQuestions(topic.value.id).length));
useCourseAgentContext(() => topic.value ? { label: topic.value.title,
  page: { course_id: String(route.query.courseId ?? ''), path_type: 'final_review',
    school_topic: `essential:${topic.value.id}` } } : null);
</script>

<template>
  <section v-if="topic" class="learning-page fusion-reader editorial-reader" :class="{'exam408-focused':focused}"
    :style="{'--exam408-reading-size':`${fontSize}px`}" aria-labelledby="school-essential-title">
    <nav class="learning-breadcrumb"><RouterLink :to="home">← 期末复习</RouterLink></nav>
      <header class="learning-page-heading"><div><p class="route-kicker">基础考点 · 本校练习与确认范围</p><h2 id="school-essential-title">{{ topic.title }}</h2></div></header>
    <section class="learning-section"><h3>题目</h3><p>{{ topic.question }}</p></section>
    <section v-if="guidedTopic" ref="guidedRoot" :id="`school-guided-${topic.id}`" class="learning-section editorial-lab" data-guided-topic
      :data-guided-deadlock="topic.id==='deadlock-handling' ? '' : undefined">
      <p v-if="topic.id==='deadlock-handling'">{{ guidedTopic.copy.intro }}</p>
      <CourseAssetLearningView v-if="topic.id==='buffering-basics'||topic.id==='storage-hierarchy'||topic.id==='process-thread'||topic.id==='io-control'||topic.id==='page-fault-interrupt'||topic.id==='linking-modes'" :key="topic.id" :topic="topic.id" :source-root="guidedRoot">
        <template v-if="topic.id === 'process-thread'" #workbench="{ snapshot, control }">
          <ProcessThreadWorkbench :snapshot="snapshot" @control="control" />
        </template>
      </CourseAssetLearningView>
      <TeachingBlockRenderer class="school-guided-renderer" :access-token="accessToken" :blocks="demoBlocks" path-type="final_review" :fusion-sections="true" :interactive-examples="true" />
    </section>
    <details v-if="guidedTopic" class="learning-section" data-guided-reading
      :data-deadlock-reading="topic.id==='deadlock-handling' ? '' : undefined" :open="readingOpen"
      @toggle="toggleReading">
      <summary class="fold-summary"><strong>{{ guidedTopic.copy.reading_label }}</strong></summary>
      <TeachingBlockRenderer v-if="readingOpen" :access-token="accessToken" :blocks="proseBlocks" path-type="final_review"
        :fusion-sections="true" :focused="focused" :reading-hash="route.hash">
        <template #reading-tools><Exam408ReadingTools compact :has-questions="false" :has-qa="false"
          @change="(size,focus)=>{fontSize=size;focused=focus;}" /></template>
      </TeachingBlockRenderer>
    </details>
    <TeachingBlockRenderer v-else :key="topic.id" :access-token="accessToken" :blocks="topic.blocks" path-type="final_review"
      :reading-hash="route.hash"
      :interactive-examples="true" :fusion-sections="true" :focused="focused">
      <template #reading-tools><Exam408ReadingTools compact :has-questions="false" :has-qa="false"
        @change="(size,focus)=>{fontSize=size;focused=focus;}" /></template>
    </TeachingBlockRenderer>
    <section v-if="lesson" :key="topic.id + '-check'" class="school-check" aria-labelledby="school-check-title">
      <h3 id="school-check-title">本节免打字因果自测</h3>
      <ZeroTypingCheck :check="lesson.zero_typing_check" />
    </section>
    <details id="school-answer" class="learning-section" :key="topic.id+'-answer'" :open="route.hash==='#school-answer'"><summary class="fold-summary"><strong>合上讲解，自己答一遍</strong></summary>
      <ul><li v-for="point in topic.answer_points" :key="point">{{ point }}</li></ul><p><strong>易错点：</strong>{{ topic.pitfall }}</p>
    </details>
    <details class="learning-section" :key="topic.id+'-sources'"><summary class="fold-summary"><strong>来源定位</strong></summary>
      <ul><li v-for="source in topic.sources" :key="source.source+source.locator"><strong>{{ source.source }}</strong> · {{ source.locator }}</li></ul>
    </details>
    <section class="learning-section">
      <p v-if="scopeWriting">{{ scopeWriting.copy.independent_intro }}</p>
      <p v-else-if="guidedTopic">{{ guidedTopic.copy.independent_intro }}</p>
      <p v-else-if="!hasMatchingQuestions">本课暂未收录配套选择题。先按上方题目自己写出要点，再展开核对。</p>
      <nav class="learning-breadcrumb"><RouterLink v-if="practiceLink" data-topic-practice :to="practiceLink">{{ scopeWriting ? scopeWriting.copy.independent_label+' →' : guidedTopic ? guidedTopic.copy.independent_label+' →' : hasMatchingQuestions ? '练本课对应习题 →' : '自己答，再核对要点 →' }}</RouterLink><RouterLink :to="home">返回期末复习</RouterLink></nav>
    </section>
    <section v-if="topic.id==='file-basics'" class="learning-section" data-file-homework-links>
      <h3>继续做老师的文件作业</h3>
      <RouterLink v-for="problem in fileHomework.pages" :key="problem.slug" class="route-card route-card-link"
        :to="{path:`/learn/final/problems/${problem.slug}`,query:{courseId:route.query.courseId}}">
        <strong>{{ problem.title }}</strong><span>原题与解题步骤 →</span>
      </RouterLink>
    </section>
    <SchoolFinalTopicProgress :access-token="accessToken" :course-id="String(route.query.courseId ?? '')" :topic-id="topic.id" />
  </section>
  <section v-else class="learning-page learning-state"><h2>未找到这项复习内容</h2><RouterLink :to="home">返回期末复习</RouterLink></section>
</template>

<style scoped>
.editorial-reader { color:#1e233b; background:#faf9f3; --review-ink:#1e233b; --review-rule:#dfe3f0 }
.editorial-reader > .learning-section { border:1px solid #dfe3f0; border-radius:18px; background:#fff; padding:clamp(14px,3vw,26px) }
.editorial-reader > .learning-section :is(p,li) { color:#1e233b; font-size:var(--exam408-reading-size,18px); line-height:1.9; overflow-wrap:anywhere }
li { margin-block:.75rem }
.editorial-reader .fold-summary,.school-check h3 { color:#2845ce }
.school-check { min-width:0; margin-block:24px; font-size:var(--exam408-reading-size,18px); line-height:1.85; overflow-wrap:anywhere }
.school-guided-renderer :deep(.fusion-section-title){display:none}
.editorial-reader .school-guided-renderer{margin-top:10px;padding:0}
.school-guided-renderer :deep(.fusion-reading-section){margin:0}
.school-guided-renderer :deep(.teaching-block-example){padding:0}
</style>
