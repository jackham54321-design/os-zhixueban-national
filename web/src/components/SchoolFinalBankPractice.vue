<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from "vue";
import { useRoute } from "vue-router";
import { ApiError, loadSchoolBank, selectSchoolBank, type SchoolBankCatalog, type SchoolBankMode, type SchoolPracticeSnapshot, type SchoolPracticeAnswer, type SchoolPracticeScope } from "../api";
import { useSchoolFinalProgress } from "../useSchoolFinalProgress";
import SchoolFinalSaveStatus from "./SchoolFinalSaveStatus.vue";
import { schoolFinalCourse } from "../schoolFinal";
import { guidedSchoolTopic, schoolScopeWriting, type SchoolPracticeQuestion } from "../schoolFinalPractice";
import SchoolFinalPractice from "./SchoolFinalPractice.vue";

const props = defineProps<{accessToken: string; refreshKey: number}>();
const route = useRoute();
const catalog = ref<SchoolBankCatalog>();
const questions = ref<SchoolPracticeQuestion[]>([]);
const loading = ref(false);
const error = ref('');
const mode = ref<SchoolBankMode>('foundation');
const chapter = ref('all');
const seed = ref(Math.floor(Math.random() * 2 ** 32));
const progress=useSchoolFinalProgress();
const {status:saveStatus,message:saveMessage}=progress;
const restoreResponses=ref<Record<string,SchoolPracticeAnswer>>({});
let snapshot:SchoolPracticeSnapshot|null=null;
let generation = 0;
const courseId = computed(() => typeof route.query.courseId === 'string' ? route.query.courseId : '');
const topicId = computed(() => typeof route.query.topic === 'string' ? route.query.topic : '');
const topic = computed(() => catalog.value?.topics.find(t => t.id === topicId.value));
const title = computed(() => topic.value ? `${topic.value.title} · 独立作答` :
  mode.value === 'foundation' ? '先把基础小题做稳' : mode.value === 'writing' ? '本校简答与填空判断 · 书面自查' : '本校老师大题 · 独立列出过程');

async function refresh(restore=true) {
  const current = ++generation;
  loading.value = true; error.value = ''; questions.value = [];
  try {
    if (!props.accessToken || !schoolFinalCourse(courseId.value)) throw new Error('请从本校期末复习入口重新打开。');
    if ((route.query.mode !== undefined && !['scope','independent'].includes(String(route.query.mode))) ||
        (route.query.topic !== undefined && !topicId.value)) throw new Error('未找到这组对应练习。');
    const data = await loadSchoolBank(courseId.value, props.accessToken);
    if (current !== generation) return;
    catalog.value = data;
    if (route.query.topic !== undefined && !topic.value) throw new Error('未找到这个考点的本校练习。');
    let chosenMode = mode.value;
    if (topic.value) {
      if (route.query.mode === 'scope' && !schoolScopeWriting(topicId.value)) throw new Error('本课没有对应的简答范围原题，请从本课重新进入。');
      chosenMode = route.query.mode === 'scope' || (route.query.mode === 'independent' && guidedSchoolTopic(topicId.value)?.independent.response_kind === 'written') ? 'writing'
        : topic.value.counts.foundation ? 'foundation' : topic.value.counts.writing ? 'writing' : 'problem';
    }
    const scope:SchoolPracticeScope={course_id:courseId.value,topic_id:topicId.value,
      practice_mode:(route.query.mode as 'scope'|'independent'|undefined)??'default'};
    const saved=await progress.open(scope,data.bank_sha256,props.accessToken);
    if(current!==generation || !saved)return;
    const previous=restore?saved.snapshot:null;
    if(previous?.selection){
      mode.value=previous.selection.mode;chosenMode=mode.value;
      chapter.value=previous.selection.chapter_order?.toString()??'all';seed.value=previous.selection.random_seed;
    }
    const available = topic.value ? topic.value.counts[chosenMode] : chapter.value === 'all'
      ? data.counts[chosenMode] : data.chapters.find(c => c.chapter_order === Number(chapter.value))?.counts[chosenMode] ?? 0;
    if (!available) throw new Error('本组暂未收录这种题型，请选择其他章节或题型；不会用其他来源补题。');
    const count = topic.value ? (route.query.mode ? 1 : available)
      : chosenMode === 'foundation' ? (chapter.value === 'all' ? Math.min(8, available) : available) : 1;
    const selection=previous?.selection??{course_id:courseId.value, mode:chosenMode, question_count:count,
      random_seed:seed.value, ...(topic.value ? {topic_ids:[topic.value.id]} :
        chapter.value === 'all' ? {} : {chapter_order:Number(chapter.value)})};
    const result = await selectSchoolBank(selection, props.accessToken);
    if (current !== generation) return;
    if (result.bank_id !== data.bank_id || result.bank_sha256 !== data.bank_sha256 || result.formal_grading !== false)
      throw new Error('题库版本发生变化，请重新读取后再练习。');
    if(previous && JSON.stringify(previous.question_ids)!==JSON.stringify(result.questions.map(q=>q.id)))
      throw new Error('已保存题组与当前版本不一致，请重新打开本课。');
    snapshot=previous??{selection,question_ids:result.questions.map(q=>q.id),responses:{}};
    restoreResponses.value=snapshot.responses;
    questions.value = result.questions.map(q => ({
      id:q.id, chapter:q.chapter, question:q.prompt.text, parts:q.prompt.parts, tables:q.prompt.tables,
      options:q.options.map(o=>o.label), answer:q.answer, explanation:q.explanation, steps:q.steps,
      feedback:Object.fromEntries(q.options.map(o=>[o.id,o.feedback])),
      response_kind:q.grading_mode === 'self_check' ? 'written' : undefined,
      response_limit:q.kind === 'problem' ? 10000 : 2000,
      sources:q.sources.map(ref=>({source:data.sources.find(s=>s.id===ref.source_id)?.filename ?? ref.source_id,
        locator:ref.locator,path:''})), reviews:q.reviews,
    }));
    if(!previous){progress.update(snapshot);void progress.flush();}
    else if(saveStatus.value==='pending')void progress.flush();
  } catch (caught) {
    if (current !== generation) return;
    error.value = caught instanceof ApiError ? caught.status === 401 ? '登录已过期，请重新登录。'
      : caught.status === 403 ? '你暂时没有这门课程的练习权限。'
      : '本校独立题库暂时无法读取，请重试。旧题库仍保持隔离。'
      : caught instanceof Error ? caught.message : '本校独立题库暂时无法读取。';
  } finally { if (current === generation) loading.value = false; }
}
watch([() => props.accessToken, () => props.refreshKey, courseId, () => route.query.topic, () => route.query.mode],
  ()=>{void refresh();}, {immediate:true});
onBeforeUnmount(() => { generation++; });
function answerChanged(id:string,response:SchoolPracticeAnswer){
  if(!snapshot)return;
  snapshot={...snapshot,responses:{...snapshot.responses,[id]:response}};progress.update(snapshot);
}
async function changeGroup(nextMode=mode.value,nextChapter=chapter.value,newSeed=false){
  const current = generation;
  if(!await progress.flush() || current !== generation)return;
  mode.value=nextMode;chapter.value=nextChapter;
  if(newSeed)seed.value=Math.floor(Math.random()*2**32);
  await refresh(false);
}
function anotherSet(){void changeGroup(mode.value,chapter.value,true);}
function resetScope(){void changeGroup('foundation','all');}
</script>

<template>
  <p v-if="loading" class="learning-state" role="status">正在读取本校原题…</p>
  <section v-else-if="error" class="learning-page">
    <RouterLink :to="{path:'/learn/final',query:{courseId}}">← 期末复习</RouterLink>
    <div class="learning-state learning-state-error" role="alert"><p>{{ error }}</p><button type="button" @click="refresh()">重新读取</button><button v-if="catalog && !topicId" type="button" @click="resetScope">回到全部章节基础题</button></div>
  </section>
  <SchoolFinalPractice v-else-if="questions.length" :bank-questions="questions" :bank-title="title" :bank-return-path="topic?.path"
    :restore-responses="restoreResponses" persistent @answer-change="answerChanged">
    <template #filters>
      <section v-if="!topicId" class="learning-section bank-controls">
        <label>练习类型<select :value="mode" aria-label="选择练习类型" @change="changeGroup(($event.target as HTMLSelectElement).value as SchoolBankMode,'all')"><option value="foundation">基础选择 · {{ catalog?.counts.foundation }}题</option><option value="writing">简答、填空与判断 · {{ catalog?.counts.writing }}题</option><option value="problem">综合大题 · {{ catalog?.counts.problem }}题</option></select></label>
        <label>练习范围<select :value="chapter" aria-label="选择练习范围" @change="changeGroup(mode,($event.target as HTMLSelectElement).value)"><option value="all">全部章节{{ mode === 'foundation' ? ' · 八题短练' : '' }}</option><option v-for="c in catalog?.chapters" :key="c.chapter_order" :value="String(c.chapter_order)" :disabled="!c.counts[mode]">{{ c.chapter }} · {{ c.counts[mode] }}题</option></select></label>
        <button type="button" @click="anotherSet">重新选一组</button>
      </section>
      <SchoolFinalSaveStatus :status="saveStatus" :message="saveMessage" @retry="saveStatus==='conflict'?progress.saveCurrentVersion():progress.flush()" />
    </template>
  </SchoolFinalPractice>
</template>

<style scoped>
.bank-controls{display:flex;flex-wrap:wrap;align-items:end;gap:1rem}.bank-controls label{flex:1 1 230px;min-width:0;line-height:1.8}.bank-controls select{box-sizing:border-box;width:100%;margin-top:.5rem}.bank-controls button{flex:0 1 auto;min-width:160px;white-space:nowrap}@media(max-width:620px){.bank-controls button{width:100%}}
</style>
