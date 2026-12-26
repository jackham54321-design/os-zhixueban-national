<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from "vue";
import { useRoute } from "vue-router";
import { useCourseAgentContext } from "../courseAgentContext";
import { finalProblemPages, teacherFinalProblems, extraFinalProblemSlugs, finalProblemPastExams, guidedFinalProblem, finalProblemVariant, type FinalProblem } from "../finalReviewProblems";
import TeachingBlockRenderer from "./TeachingBlockRenderer.vue";
import Exam408ReadingTools from "./Exam408ReadingTools.vue";
import { correctedFinalSource, networkFinalProblemSlugs } from "../finalReviewScope";
import type { SchoolPracticeScope } from "../api";
import { useSchoolFinalProgress } from "../useSchoolFinalProgress";
import SchoolFinalSaveStatus from "./SchoolFinalSaveStatus.vue";
import SchoolFinalTopicProgress from "./SchoolFinalTopicProgress.vue";
import DiskLearningView from "./DiskLearningView.vue";
import CourseAssetLearningView from "./CourseAssetLearningView.vue";

const props = defineProps<{ accessToken: string; fixedSlug?: string }>();
const route = useRoute();
const pages = finalProblemPages;
const fontSize = ref(18);
const focused = ref(false);
const guidedRoot = ref<HTMLElement | null>(null);
const problem = computed(() => pages.find(page => page.slug === (props.fixedSlug ?? route.params.slug)));
const guidedProblem = computed(() => problem.value && guidedFinalProblem(problem.value.slug));
const variant = computed(() => problem.value && finalProblemVariant(problem.value.slug));
const variantMode = computed(() => Boolean(variant.value && route.query.mode === "variant"));
const independent = computed(() => Boolean(guidedProblem.value && (route.query.mode === "independent" || variantMode.value)));
const exercise = computed(() => variantMode.value ? variant.value : guidedProblem.value?.independent);
const question = computed(() => independent.value ? exercise.value?.question : problem.value?.question);
const pageTitle = computed(() => variantMode.value ? variant.value?.title : independent.value && guidedProblem.value && question.value?.text !== problem.value?.question.text
  ? guidedProblem.value.copy.independent_label : problem.value?.title);
const readingOpen = ref(route.hash.startsWith("#teaching-block-"));
const writtenResponse = ref("");
const checked = ref(false);
const progress=useSchoolFinalProgress();
const {status:saveStatus,message:saveMessage}=progress;
const saveReady=ref(false);
const saveEnabled=computed(()=>independent.value && (problem.value?.slug==='pipeline' || teacherFinalProblems.some(p=>p.slug===problem.value?.slug)));
const savedQuestionId=computed(()=>`SF-${variantMode.value?'VARIANT':'PROBLEM'}-${problem.value?.slug}`);
let savingGeneration=0;
async function restoreSaved(){
  const current=++savingGeneration;saveReady.value=false;
  if(!saveEnabled.value)return;
  try{
    const scope:SchoolPracticeScope={course_id:String(route.query.courseId??''),topic_id:problem.value!.slug,
      practice_mode:variantMode.value?'variant':'independent'};
    const saved=await progress.open(scope,undefined,props.accessToken);
    if(current!==savingGeneration || !saved)return;
    const response=saved.snapshot?.responses[savedQuestionId.value];
    writtenResponse.value=response?.answer??'';checked.value=response?.checked??false;saveReady.value=true;
    if(saveStatus.value==='pending')void progress.flush();
  }catch{if(current===savingGeneration){saveStatus.value='error';saveMessage.value='暂时无法恢复已保存作答，请重试后继续。';}}
}
function saveWritten(){
  if(saveReady.value)progress.update({selection:null,question_ids:[savedQuestionId.value],
    responses:{[savedQuestionId.value]:{answer:writtenResponse.value,checked:checked.value}}});
}
function writeWritten(){checked.value=false;saveWritten();}
const isDemo = (block: FinalProblem["blocks"][number]) =>
  block.payload && !Array.isArray(block.payload) && block.payload.kind === "supplemental_html_demo";
const demoBlocks = computed(() => problem.value?.blocks.filter(isDemo) ?? []);
const proseBlocks = computed(() => problem.value?.blocks.filter(block => !isDemo(block)) ?? []);
const problemUrl = computed(() => ({path: props.fixedSlug === "pipeline" ? "/learn/final/sample" : `/learn/final/problems/${problem.value?.slug}`, query: {courseId: route.query.courseId}}));
const independentUrl = computed(() => ({...problemUrl.value, query: {...problemUrl.value.query, mode: "independent"}}));
const variantUrl = computed(() => ({...problemUrl.value, query: {...problemUrl.value.query, mode: "variant"}}));
const reviewUrl = computed(() => ({...problemUrl.value, hash: guidedProblem.value?.review_hash}));
const pastExam = computed(() => problem.value && finalProblemPastExams[problem.value.slug]);
const pastExamLabel = computed(() => {
  const match = pastExam.value?.questionId.match(/-TRUE-(\d{4})-(\d{2})$/);
  return match ? `${match[1]} 年第 ${Number(match[2])} 题` : "";
});
const pastExamUrl = computed(() => {
  const target = pastExam.value;
  const courseId = route.query.courseId;
  if (!target || !pastExamLabel.value || typeof courseId !== "string" || !courseId) return null;
  return {
    name: "knowledge-point", params: { pointId: target.pointId },
    query: { courseId, stageId: target.stageId, pathType: "exam_408" },
    hash: `#past-exam-${target.questionId}`
  };
});
function toggleReading(event: Event) {
  readingOpen.value = (event.target as HTMLDetailsElement).open;
  if (!readingOpen.value) focused.value = false;
}
function checkWritten() { if (writtenResponse.value.trim()){checked.value=true;saveWritten();} }
watch(() => route.hash, hash => { if (hash.startsWith("#teaching-block-")) readingOpen.value = true; });
const practiceScope = [() => problem.value?.slug, () => route.query.mode, () => route.query.courseId];
watch(practiceScope, () => {
  writtenResponse.value = ""; checked.value = false; focused.value = false;
  readingOpen.value = route.hash.startsWith("#teaching-block-");
});
watch([() => props.accessToken,...practiceScope],()=>{void restoreSaved();},{immediate:true});
onBeforeUnmount(() => { savingGeneration++; });
const isNetworkReference = computed(() => Boolean(problem.value && networkFinalProblemSlugs.has(problem.value.slug)));
const returnUrl = computed(() => ({ path: "/learn/final", query: { courseId: route.query.courseId } }));
const adjacent = computed(() => {
  const required = teacherFinalProblems;
  const index = required.findIndex(page => page.slug === problem.value?.slug);
  return index < 0 ? [] : [required[index - 1], required[index + 1]].filter((p): p is FinalProblem => Boolean(p));
});
useCourseAgentContext(() => problem.value && !isNetworkReference.value ? {
  label: pageTitle.value ?? problem.value.title,
  page: { course_id: String(route.query.courseId ?? ''), path_type: 'final_review',
    school_topic: `problem:${problem.value.slug}`,
    school_practice_mode: variantMode.value ? 'variant' : independent.value ? 'independent' : 'scope' },
  ...(independent.value ? { getSharedAnswer: () => writtenResponse.value } : {})
} : null);
</script>

<template>
  <section v-if="problem" class="learning-page fusion-reader editorial-reader"
    :class="{ 'exam408-focused': focused }" :style="{ '--exam408-reading-size': `${fontSize}px` }"
    aria-labelledby="final-problem-title">
    <nav class="learning-breadcrumb" aria-label="学习位置">
      <RouterLink v-if="independent" :to="problemUrl">← 回到本题</RouterLink>
      <RouterLink :to="returnUrl">← 期末复习</RouterLink>
    </nav>
    <header class="learning-page-heading">
      <div><p class="route-kicker">{{ variantMode ? '本校题型变式（改编） · 选做' : independent ? '老师原题 · 独立完成' : isNetworkReference ? '网络参考题 · 已剔除出期末路线' : problem.category }}</p><h2 id="final-problem-title">{{ pageTitle }}</h2></div>
    </header>
    <section v-if="isNetworkReference" class="learning-section" data-network-source-notice>
      <p>本题来自网上整理卷，不是本校真题。你已确认这类综合题不考，本页只保留旧参考，不再作为期末复习任务。</p>
      <RouterLink :to="returnUrl">返回本校期末复习 →</RouterLink>
    </section>
    <section v-if="extraFinalProblemSlugs.has(problem.slug)" class="learning-section" data-extra-school-problem>
      <RouterLink :to="{path:'/learn/final/problems/address-homework',query:{courseId:route.query.courseId}}">先做老师作业中的分页、分段原题 →</RouterLink>
      <p>本页作为同范围补充练习，按需选做。</p>
    </section>
    <details v-if="question" open class="learning-section final-problem-question" :key="problem.slug + (variantMode ? '-variant' : independent ? '-independent' : '-guided')">
      <summary class="fold-summary"><strong>题目</strong></summary>
      <p>{{ question.text }}</p>
      <div v-for="table in question.tables" :key="table.caption" class="question-table-scroll"
        tabindex="0" :aria-label="table.caption">
        <table>
          <caption>{{ table.caption }}</caption>
          <thead><tr><th v-for="heading in table.headers" :key="heading" scope="col">{{ heading }}</th></tr></thead>
          <tbody><tr v-for="(row, index) in table.rows" :key="index">
            <td v-for="(cell, column) in row" :key="column">{{ cell }}</td>
          </tr></tbody>
        </table>
      </div>
      <ol v-if="question.parts.length"><li v-for="part in question.parts" :key="part">{{ part }}</li></ol>
    </details>
    <section v-if="independent && guidedProblem && exercise" class="learning-section homework-written" data-original-written>
      <h3>{{ variantMode ? '换一组条件，再独立完成' : guidedProblem.copy.independent_label }}</h3>
      <p>{{ variantMode ? '本题依据老师原题改编，只改变少量条件，供做稳原题后选练。先写过程，再对照参考解。' : guidedProblem.copy.independent_intro }}</p>
      <p>{{ saveEnabled ? '作答随账号保存，刷新或重新登录后可继续；仍只作书面自查，不计入正式成绩。' : '本轮是书面自查，不计入正式成绩；刷新页面后重新开始。' }}</p>
      <SchoolFinalSaveStatus v-if="saveEnabled" :status="saveStatus" :message="saveMessage" @retry="!saveReady?restoreSaved():saveStatus==='conflict'?progress.saveCurrentVersion():progress.flush()" />
      <label>我的作答<textarea v-model="writtenResponse" rows="8" maxlength="10000"
        :disabled="saveEnabled && !saveReady" @input="writeWritten" /></label>
      <button type="button" :disabled="!writtenResponse.trim() || (saveEnabled && !saveReady)" @click="checkWritten">对照参考解</button>
      <div v-if="checked" role="status" class="homework-reference">
        <strong>对照参考解，自查过程</strong>
        <p data-written-reference>{{ exercise.answer }}</p>
        <p>{{ exercise.explanation }}</p>
        <ol><li v-for="step in exercise.steps" :key="step">{{ step }}</li></ol>
        <RouterLink data-problem-review :to="reviewUrl">回看本题对应的讲解步骤 →</RouterLink>
        <p v-if="variant && !variantMode"><RouterLink data-problem-variant :to="variantUrl">原题已做稳？选做一道同题型变式 →</RouterLink></p>
        <p v-if="variantMode"><RouterLink data-problem-original :to="independentUrl">回到老师原题 →</RouterLink></p>
      </div>
      <details><summary>{{ checked ? '原题与参考解来源' : '原题来源' }}</summary>
        <p v-for="source in exercise.sources.filter((_,i)=>checked || i===0)" :key="source.source">
          <strong>{{ source.source }}</strong> · {{ source.locator }}
        </p>
      </details>
    </section>
    <template v-else>
      <section v-if="guidedProblem" ref="guidedRoot" class="learning-section editorial-lab" data-guided-problem>
        <DiskLearningView v-if="problem.slug === 'file-bitmap' || problem.slug === 'disk-rotation' || problem.slug === 'disk-seek'"
          :key="problem.slug" :topic="problem.slug" :source-root="guidedRoot" />
        <CourseAssetLearningView v-if="problem.slug === 'partition-homework' || problem.slug === 'address-homework' || problem.slug === 'file-linked' || problem.slug === 'bridge'" :key="problem.slug" :topic="problem.slug" :source-root="guidedRoot" />
        <TeachingBlockRenderer class="homework-guided-renderer" :access-token="accessToken" :blocks="demoBlocks"
          path-type="final_review" :fusion-sections="true" :interactive-examples="true" />
      </section>
      <details v-if="guidedProblem" class="learning-section" data-problem-reading
        :open="readingOpen" @toggle="toggleReading">
        <summary class="fold-summary"><strong>{{ guidedProblem.copy.reading_label }}</strong></summary>
        <TeachingBlockRenderer v-if="readingOpen" :key="problem.slug" :access-token="accessToken" :blocks="proseBlocks"
          path-type="final_review" :interactive-examples="true" :fusion-sections="true" :focused="focused" :reading-hash="route.hash">
          <template #reading-tools><Exam408ReadingTools compact :has-questions="false" :has-qa="false"
            @change="(size,focus)=>{fontSize=size;focused=focus;}" /></template>
        </TeachingBlockRenderer>
      </details>
      <TeachingBlockRenderer v-else :key="problem.slug" :access-token="accessToken" :blocks="problem.blocks"
        path-type="final_review" :interactive-examples="true" :fusion-sections="true" :focused="focused">
        <template #reading-tools>
          <Exam408ReadingTools compact :has-questions="false" :has-qa="false"
            @change="(size, focus) => { fontSize = size; focused = focus; }" />
        </template>
      </TeachingBlockRenderer>
      <section v-if="guidedProblem" class="learning-section">
        <p>{{ guidedProblem.copy.independent_intro }}</p>
        <RouterLink data-problem-practice :to="independentUrl">{{ guidedProblem.copy.independent_label }} →</RouterLink>
      </section>
      <details class="learning-section" :key="`${problem.slug}-check`">
        <summary class="fold-summary"><strong>答题自查</strong></summary>
        <ul><li v-for="item in problem.scoring_points.items" :key="item.criterion">
          <strong>{{ item.criterion }}</strong>：{{ item.self_check }}
        </li></ul>
      </details>
      <details class="learning-section" :key="`${problem.slug}-source`">
        <summary class="fold-summary"><strong>本题来源</strong></summary>
        <ul v-if="guidedProblem"><li v-for="source in guidedProblem.independent.sources" :key="source.source">
          <strong>{{ source.source }}</strong> · {{ source.locator }}
        </li></ul>
        <ul v-else><li v-for="source in problem.source_notes" :key="`${source.source}:${source.locator}`">
          <strong>{{ correctedFinalSource(source.source) }}</strong> · {{ source.locator.replaceAll('校卷', '网络整理卷') }}
        </li></ul>
      </details>
      <nav v-if="adjacent.length" class="learning-breadcrumb" aria-label="相邻大题">
        <RouterLink v-for="page in adjacent" :key="page.slug"
          :to="{ path: `/learn/final/problems/${page.slug}`, query: { courseId: route.query.courseId } }">{{ page.title }} →</RouterLink>
      </nav>
    </template>
    <section v-if="pastExamUrl" class="learning-section" aria-label="408 真题练习">
      <RouterLink data-final-408-link class="final-past-exam-link" :to="pastExamUrl">选做相关 408 真题：{{ pastExamLabel }} →</RouterLink>
    </section>
    <SchoolFinalTopicProgress v-if="!independent && !isNetworkReference && !extraFinalProblemSlugs.has(problem.slug)"
      :access-token="accessToken" :course-id="String(route.query.courseId ?? '')" :topic-id="problem.slug" />
  </section>
  <section v-else class="learning-page learning-state" role="status">
    <h2>未找到这道题</h2><RouterLink :to="returnUrl">返回期末复习</RouterLink>
  </section>
</template>

<style scoped>
.final-problem-question p, .final-problem-question li { font-size: 16px; line-height: 1.95; overflow-wrap: anywhere; }
.learning-section li { margin-block: 12px; overflow-wrap: anywhere; }
.question-table-scroll { max-width: 100%; overflow-x: auto; margin-block: 1rem; }
table { border-collapse: collapse; min-width: 100%; background: var(--panel); color: var(--ink); }
caption { text-align: left; padding-block: .5rem; }
th, td { padding: .65rem; border: 1px solid var(--line); text-align: left; white-space: nowrap; }
.homework-guided-renderer :deep(.fusion-section-title){display:none}
.editorial-reader .homework-guided-renderer{margin-top:10px;padding:0}
.homework-guided-renderer :deep(.fusion-reading-section){margin:0}
.homework-guided-renderer :deep(.teaching-block-example){padding:0}
.homework-written p,.homework-written li{line-height:1.8;overflow-wrap:anywhere}
.homework-written label{display:block;line-height:1.8}
.homework-written textarea{display:block;box-sizing:border-box;width:100%;min-width:0;margin:.6rem 0 1rem;padding:.8rem;border:1px solid var(--line);border-radius:14px;background:var(--surface,#fff);color:inherit;font:inherit;line-height:1.8;overflow-wrap:anywhere;resize:vertical}
.homework-written textarea:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
.homework-reference{background:#eef1ff;border-radius:14px;padding:1rem;margin-top:1rem}
.homework-reference [data-written-reference]{white-space:pre-wrap}
.homework-written details{margin-top:1rem}
.homework-written summary{cursor:pointer;color:var(--accent)}
.final-past-exam-link{display:inline-flex;align-items:center;min-height:44px}
</style>
