<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { useRoute } from "vue-router";
import { useCourseAgentContext } from "../courseAgentContext";
import type { SchoolPracticeAnswer } from "../api";
import { schoolFinal, schoolFinalCourse } from "../schoolFinal";
import { guidedSchoolTopic, relatedSchoolQuestions, schoolQuestionReviewHash, schoolQuestionReviewTopic, schoolScopeWriting, type SchoolPracticeQuestion } from "../schoolFinalPractice";
const props = defineProps<{ accessToken?: string; refreshKey?: number;
  bankQuestions?: SchoolPracticeQuestion[]; bankTitle?: string; bankReturnPath?: string;
  restoreResponses?: Record<string,SchoolPracticeAnswer>; persistent?: boolean }>();
const emit=defineEmits<{answerChange:[id:string,response:SchoolPracticeAnswer]}>();
const route = useRoute();
const chapters = [...new Set(schoolFinal.bank.map(q=>q.chapter))];
const chapter = ref(chapters[0]);
const selections = ref<Record<string,string>>({});
const writtenResponses = ref<Record<string,string>>({});
const checked = ref<Record<string,boolean>>({});
function restore(){
  selections.value={};writtenResponses.value={};checked.value={};
  for(const [id,response] of Object.entries(props.restoreResponses??{})){
    if(props.bankQuestions?.find(q=>q.id===id)?.response_kind==='written')writtenResponses.value[id]=response.answer;
    else selections.value[id]=response.answer;
    checked.value[id]=response.checked;
  }
}
const topicMode = computed(() => route.query.topic !== undefined);
const independent = computed(() => route.query.mode === 'independent');
const scopeMode = computed(() => route.query.mode === 'scope');
const topic = computed(() => schoolFinalCourse(route.query.courseId) && typeof route.query.topic === 'string'
  ? schoolFinal.topics.find(t => t.id === route.query.topic) : undefined);
const guidedTopic = computed(() => topic.value && guidedSchoolTopic(topic.value.id));
const scopeWriting = computed(() => scopeMode.value && topic.value ? schoolScopeWriting(topic.value.id) : undefined);
const practiceCopy = computed(() => scopeWriting.value?.copy ?? guidedTopic.value?.copy);
const questions = computed<SchoolPracticeQuestion[]>(() => {
  if (props.bankQuestions !== undefined) return props.bankQuestions;
  if (!schoolFinalCourse(route.query.courseId) || (route.query.mode !== undefined && !independent.value && !scopeMode.value)) return [];
  if (scopeMode.value) return scopeWriting.value ? [scopeWriting.value.independent] : [];
  if (topicMode.value) return topic.value ? relatedSchoolQuestions(topic.value.id, independent.value) : [];
  return independent.value ? [] : schoolFinal.bank.filter(q => q.chapter === chapter.value);
});
const total = computed(() => props.bankQuestions !== undefined || topicMode.value ? questions.value.length : schoolFinal.bank.length);
const focusedQuestionId = ref('');
const agentQuestion = computed(() => questions.value.find(q => q.id === focusedQuestionId.value) ?? questions.value[0]);
useCourseAgentContext(() => agentQuestion.value && schoolFinalCourse(route.query.courseId) ? {
  label: `${topic.value?.title ?? '本校练习'} · ${agentQuestion.value.question.slice(0, 60)}`,
  page: { course_id: String(route.query.courseId), path_type: 'final_review',
    ...(topic.value ? { school_topic: `essential:${topic.value.id}` } : {}),
    ...(props.bankQuestions ? { school_question_id: agentQuestion.value.id } : {}),
    school_practice_mode: independent.value ? 'independent' : 'scope' },
  getSharedAnswer: () => {
    const q = agentQuestion.value;
    return q ? (q.response_kind === 'written' ? writtenResponses.value[q.id] : selections.value[q.id]) ?? '' : '';
  }
} : null);
const checkedCount = computed(()=>Object.values(checked.value).filter(Boolean).length);
watch([() => route.query.courseId, () => route.query.topic, () => route.query.mode], () => { selections.value={}; writtenResponses.value={}; checked.value={}; });
watch(() => [props.bankQuestions,props.restoreResponses], restore, {immediate:true});
const returnToTopic = computed(() => props.bankReturnPath ? {path:props.bankReturnPath,query:{courseId:route.query.courseId}}
  : topic.value && ({ path:`/learn/final/essentials/${topic.value.id}`,query:{courseId:route.query.courseId} }));
function reviewQuestion(id: string) {
  const reviewTopic = topic.value ?? schoolQuestionReviewTopic(id);
  return reviewTopic && ({path:`/learn/final/essentials/${reviewTopic.id}`,query:{courseId:route.query.courseId},hash:schoolQuestionReviewHash(reviewTopic,id)});
}
function reviewLinks(id: string) {
  const remote = props.bankQuestions?.find(q => q.id === id);
  if (remote) return (remote.reviews ?? []).map(review => ({label:'回看本题对应的讲解步骤 →',
    to:{path:review.path,query:{courseId:route.query.courseId},hash:review.hash}}));
  if (scopeWriting.value?.independent.id === id) return scopeWriting.value.reviews.map(review => ({
    label:review.label, to:{path:`/learn/final/essentials/${review.topic_id}`,query:{courseId:route.query.courseId},hash:`#teaching-block-${review.source_id}`}
  }));
  const to=reviewQuestion(id);
  return to ? [{label:'回看本题对应的讲解步骤 →',to}] : [];
}
function choose(id:string,answer:string){ selections.value[id]=answer; checked.value[id]=false; emit('answerChange',id,{answer,checked:false}); }
function write(id:string){checked.value[id]=false;emit('answerChange',id,{answer:writtenResponses.value[id]??'',checked:false});}
function canCheck(question:SchoolPracticeQuestion){ return question.response_kind==='written' ? Boolean(writtenResponses.value[question.id]?.trim()) : Boolean(selections.value[question.id]); }
function check(question:SchoolPracticeQuestion){ if(canCheck(question)){checked.value[question.id]=true;emit('answerChange',question.id,{answer:question.response_kind==='written'?writtenResponses.value[question.id]:selections.value[question.id],checked:true});} }
</script>

<template>
  <section class="learning-page school-practice" aria-labelledby="school-practice-title">
    <nav class="learning-breadcrumb"><RouterLink v-if="returnToTopic" data-return-to-topic :to="returnToTopic">← 回到本课</RouterLink><RouterLink :to="{path:'/learn/final',query:{courseId:route.query.courseId}}">← 期末复习</RouterLink></nav>
    <header class="learning-page-heading"><div><p class="route-kicker">{{ questions[0]?.response_kind==='written' ? '老师原题 · 书面自查' : '老师自测原题 · 基础练习' }}</p><h2 id="school-practice-title">{{ bankTitle ?? ((independent || scopeMode) && practiceCopy ? practiceCopy.independent_label : '先把基础小题做稳') }}</h2><p v-if="topic">{{ topic.title }} · {{ (independent || scopeMode) && practiceCopy ? practiceCopy.independent_intro : '只练与本课对应的原题，答完再核对。' }}</p><p v-else-if="bankReturnPath">只练与本课对应的原题，答完再核对。</p><p v-else>按章选练，答完马上核对原因。</p><p>{{ persistent ? '作答随账号保存，刷新或重新登录后可继续；不计入正式成绩。' : '本轮练习不计入正式成绩，刷新页面后重新开始。' }}</p></div></header>
    <slot name="filters" />
    <section v-if="bankQuestions === undefined && questions.length && !topicMode" class="learning-section school-practice-filter">
      <label>选择章节<select v-model="chapter" aria-label="选择练习章节"><option v-for="c in chapters" :key="c">{{ c }}</option></select></label>
      <p aria-live="polite">本轮已核对 {{ checkedCount }} / {{ total }} 题</p>
    </section>
    <p v-else-if="questions.length" aria-live="polite">本轮已核对 {{ checkedCount }} / {{ total }} 题</p>
    <section v-for="question in questions" :key="question.id" class="learning-section" :data-school-question="question.id"
      @focusin="focusedQuestionId = question.id" @pointerdown="focusedQuestionId = question.id">
      <fieldset><legend>{{ question.question }}</legend>
        <ol v-if="question.parts?.length" class="school-question-parts"><li v-for="part in question.parts" :key="part">{{ part }}</li></ol>
        <p v-if="question.tables?.length" class="school-table-hint">窄屏下可左右滑动查看表格。</p>
        <div v-for="table in question.tables ?? []" :key="table.caption" class="school-question-table" tabindex="0" :aria-label="table.caption || '题目数据表'">
          <table><caption>{{ table.caption }}</caption><thead><tr><th v-for="(header,i) in table.headers" :key="i" scope="col">{{ header }}</th></tr></thead><tbody><tr v-for="(row,i) in table.rows" :key="i"><td v-for="(cell,j) in row" :key="j">{{ cell }}</td></tr></tbody></table>
        </div>
        <label v-if="question.response_kind==='written'" class="school-written">我的作答
          <textarea v-model="writtenResponses[question.id]" :name="question.id" rows="5" :maxlength="question.response_limit ?? 2000" @input="write(question.id)" />
        </label>
        <label v-for="(option,i) in question.response_kind==='written' ? [] : question.options" :key="i" class="school-option" :class="{'is-selected':selections[question.id]===String.fromCharCode(65+i)}">
          <input type="radio" :name="question.id" :value="String.fromCharCode(65+i)" :checked="selections[question.id]===String.fromCharCode(65+i)" @change="choose(question.id,String.fromCharCode(65+i))" />
          <span>{{ String.fromCharCode(65+i) }}. {{ option }}</span>
        </label>
      </fieldset>
      <button type="button" :disabled="!canCheck(question)" @click="check(question)">{{ question.response_kind==='written' ? '对照参考要点' : '核对答案' }}</button>
      <div v-if="checked[question.id]" role="status" class="school-answer" :class="{'is-written':question.response_kind==='written','is-correct':question.response_kind!=='written' && selections[question.id]===question.answer}">
        <strong v-if="question.response_kind==='written'">对照要点，自查作答</strong>
        <strong v-else>{{ selections[question.id]===question.answer ? '答对了' : `再看一眼：正确答案是${question.answer}` }}</strong>
        <p v-if="question.response_kind==='written'" data-written-reference>{{ question.answer }}</p>
        <p v-if="question.response_kind!=='written' && question.feedback">{{ question.feedback[selections[question.id]!] }}</p>
        <p>{{ question.explanation }}</p>
        <ol v-if="question.steps"><li v-for="step in question.steps" :key="step">{{ step }}</li></ol>
        <ul class="school-review-links"><li v-for="review in reviewLinks(question.id)" :key="review.to.path+review.to.hash"><RouterLink data-question-review :to="review.to">{{ review.label }}</RouterLink></li></ul>
      </div>
      <details><summary>{{ !checked[question.id] ? '原题来源' : question.response_kind==='written' ? '原题与参考要点来源' : '原题与答案来源' }}</summary><p v-for="source in question.sources.filter((_,i)=>checked[question.id] || i===0)" :key="source.source"><strong>{{ source.source }}</strong> · {{ source.locator }}</p></details>
    </section>
    <p v-if="!questions.length" class="learning-state">{{ topic ? '本课暂未收录配套选择题，请回到本课，先按题目独立作答，再核对要点。' : '未找到这组对应练习，请从期末复习入口重新打开。' }}</p>
  </section>
</template>

<style scoped>
.school-practice legend,.school-answer p{white-space:pre-line}
.school-answer.is-written [data-written-reference]{white-space:pre-wrap}
.school-question-parts{line-height:1.8;white-space:pre-line}.school-table-hint{font-size:14px;color:var(--muted)}.school-question-table{overflow-x:auto;max-width:100%;margin-block:1rem}.school-question-table table{border-collapse:collapse;width:100%;min-width:600px;font:inherit}.school-question-table th,.school-question-table td{border:1px solid var(--line);padding:.6rem;text-align:left;white-space:nowrap;overflow-wrap:normal}.school-question-table caption{line-height:1.8;margin-bottom:.5rem}
.school-review-links{padding-left:1.2rem}.school-review-links li{margin:.6rem 0;line-height:1.8}
.school-answer.is-written{background:#eef1ff}
.school-written{display:block;line-height:1.8}.school-written textarea{display:block;box-sizing:border-box;width:100%;min-width:0;margin-top:.6rem;padding:.8rem;border:1px solid var(--line);border-radius:14px;background:var(--surface,#fff);color:inherit;font:inherit;line-height:1.8;overflow-wrap:anywhere;resize:vertical}.school-written textarea:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
.school-practice p{line-height:1.8;overflow-wrap:anywhere}.school-practice-filter{display:flex;justify-content:space-between;align-items:center;gap:1rem}.school-practice-filter label{display:flex;gap:1rem;align-items:center}.school-practice-filter select{width:auto}fieldset{border:0;padding:0;margin:0 0 1rem;min-width:0}legend{font-size:18px;font-weight:700;line-height:1.8;margin-bottom:1rem;overflow-wrap:anywhere}.school-option{display:flex;gap:.8rem;align-items:baseline;border:1px solid var(--line);padding:.8rem;border-radius:14px;margin-block:.6rem;cursor:pointer;line-height:1.8;overflow-wrap:anywhere}.school-option input{width:auto;flex-shrink:0}.school-option.is-selected{background:#eef1ff;border-color:var(--accent)}.school-answer{background:#fff1e3;border-radius:14px;padding:1rem;margin-top:1rem}.school-answer.is-correct{background:#e8f6ee}.school-practice details{margin-top:1rem}.school-practice summary{cursor:pointer;color:var(--accent)}@media(max-width:620px){.school-practice-filter,.school-practice-filter label{display:block}.school-practice-filter select{width:100%;margin-top:.6rem}}
</style>
