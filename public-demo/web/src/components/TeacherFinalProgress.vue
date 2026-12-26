<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { useFreshLayout } from "../uiPreferences";
import { studioEnabled, useMotionMode } from "../motionStudio";
import TopicLines from "./TopicLines.vue";
import { ApiError, loadTeacherFinalProgress, type TeacherFinalProgress } from "../api";

const props = defineProps<{ accessToken: string; courseId: string }>();
const emit = defineEmits<{ refreshed: [] }>();
const data = ref<TeacherFinalProgress | null>(null);
const loading = ref(false);
const error = ref("");
const offset = ref(0);
const cohorts = ref<string[]>([]);
const cohort = ref("");
const freshLayout = useFreshLayout();
const mode = useMotionMode();
const search = ref("");
const selectedTopic = ref("");
const showAllTopics = ref(false);
const matches = computed(() => {
  const students = data.value?.students ?? [];
  if (!freshLayout) return students;
  const query = search.value.trim().toLowerCase();
  return students.filter(s => s.summary && [s.full_name || "名册待匹配", s.student_number || s.student_reference]
    .some(field => field.toLowerCase().includes(query)));
});
// Only count the already-authorized page. Never infer a result for a missing summary.
const topicCounts = computed(() => {
  if (!studioEnabled || !freshLayout || !data.value?.topic_total) return [];
  const counts = new Map<string,number>();
  for (const {summary} of matches.value) {
    if (!summary?.has_topic_records) continue;
    for (const id of new Set(summary.completed_topic_ids)) counts.set(id,(counts.get(id) ?? 0)+1);
  }
  return data.value.topics.map(topic=>({...topic, count:counts.get(topic.id) ?? 0}));
});
const rows = computed(() => selectedTopic.value
  ? matches.value.filter(s => s.summary?.has_topic_records && s.summary.completed_topic_ids.includes(selectedTopic.value))
  : matches.value);
watch([data, search], () => { selectedTopic.value = ""; }, {flush:"sync"});
watch(data, () => { showAllTopics.value = false; });
function toggleTopics(){
  showAllTopics.value = !showAllTopics.value;
  if (!showAllTopics.value && !topicCounts.value.slice(0,8).some(t=>t.id===selectedTopic.value)) {
    selectedTopic.value="";
  }
}
let generation = 0;

async function load(): Promise<void> {
  const request = ++generation;
  loading.value = true;
  error.value = "";
  try {
    const result = await loadTeacherFinalProgress(props.accessToken, props.courseId, offset.value, cohort.value);
    if (request === generation) {
      data.value = result;
      cohorts.value = result.cohorts;
      cohort.value = result.cohort_code;
      emit("refreshed");
    }
  } catch (caught) {
    if (request === generation) {
      data.value = null;
      const code = caught instanceof ApiError ? caught.code : "";
      error.value = ({
        teacher_progress_cohort_scope_required: "当前账号没有这个班级的查看权限。",
      } as Record<string, string>)[code] || "暂时无法读取进度，请稍后重试。";
    }
  } finally {
    if (request === generation) loading.value = false;
  }
}

watch(() => [props.accessToken, props.courseId], () => {
  search.value = "";
  data.value = null;
  offset.value = 0;
  cohorts.value = [];
  cohort.value = "";
  generation++;
  if (props.accessToken && props.courseId) void load();
}, { immediate: true });

function changeCohort(event: Event): void {
  cohort.value = (event.target as HTMLSelectElement).value;
  data.value = null;
  page(0);
}

function page(next: number): void {
  search.value = "";
  offset.value = next;
  void load();
}

function topicNames(ids: string[]): string[] {
  const titles = data.value?.topics.filter(topic => ids.includes(topic.id)).map(topic => topic.title);
  return titles?.length ? titles : ["暂无"];
}
</script>

<template>
  <section id="teacher-final-progress" class="final-progress" aria-labelledby="teacher-final-title">
    <div class="final-progress-heading">
      <div>
        <h3 id="teacher-final-title">学生学习进度</h3>
      </div>
      <button type="button" :disabled="loading" @click="load">刷新</button>
    </div>
    <label v-if="cohorts.length" class="cohort-picker">班级
      <select :value="cohort" @change="changeCohort">
        <option v-for="code in cohorts" :key="code" :value="code">{{ code }}</option>
      </select>
    </label>
    <p v-if="error" class="inline-error" role="alert">{{ error }}</p>
    <p v-else-if="loading && !data" role="status">正在读取…</p>
    <template v-if="data">
      <p class="counts">本班可查看进度 {{ data.visible_total }} 人</p>
      <p class="note">初学者统计当前版本的阅读位置和阶段测验。期末复习的“学完”由学生自行标记。</p>
      <label v-if="freshLayout && data.students.length" class="student-search">
        <span>查找学生</span><input v-model="search" type="search" :placeholder="data.visible_total > data.limit ? '在本页按姓名或学号查找' : '输入姓名或学号'" />
      </label>
      <section v-if="topicCounts.length && matches.length && !loading" class="topic-chart" :class="{ grow: mode==='immersive' }" aria-label="期末考点自标学完人数">
        <div class="chart-title">
          <strong>期末考点 · 自标学完人数</strong>
          <span aria-live="polite">{{ search.trim()?'本页匹配':'本页' }} {{ matches.length }} 人{{ selectedTopic ? ' · 已筛选 '+rows.length+' 人' : '' }}</span>
          <button v-if="selectedTopic" type="button" @click="selectedTopic=''">清除筛选</button>
          <span v-else>点选考点查看学生</span>
        </div>
        <div class="topic-series" :key="cohort + ':' + data.offset">
          <button v-for="(topic,i) in showAllTopics ? topicCounts : topicCounts.slice(0,8)" :key="topic.id" type="button"
            :aria-pressed="selectedTopic===topic.id" :disabled="!topic.count"
            @click="selectedTopic=selectedTopic===topic.id?'':topic.id">
            <span>{{ topic.title }}</span><strong>{{ topic.count }} 人</strong>
            <i aria-hidden="true"><b :style="{width: (100*topic.count/matches.length)+'%', animationDelay: Math.min(i,7)*38+'ms'}"></b></i>
          </button>
        </div>
        <button v-if="topicCounts.length>8" type="button" class="more-topics" :aria-expanded="showAllTopics" @click="toggleTopics">
          {{ showAllTopics ? '收起考点' : '查看全部 '+topicCounts.length+' 个考点' }}
        </button>
      </section>
      <p v-if="freshLayout && search.trim() && !rows.length" role="status">本页没有匹配的学生。</p>
      <div v-if="data.students.length" class="student-list">
        <div v-if="freshLayout && rows.length" class="student-summary student-fields" aria-hidden="true">
          <span>学生</span><span>初学 · 测验通过</span><span>期末 · 自标学完</span><span>曾填写练习</span>
        </div>
        <component :is="freshLayout ? 'details' : 'article'" v-for="student in rows" :key="freshLayout ? cohort + ':' + student.student_reference : student.student_reference" class="student-card">
          <template v-if="student.summary">
            <summary v-if="freshLayout" class="student-summary">
              <span class="student-name"><strong>{{ student.full_name || '名册待匹配' }}</strong><small>{{ student.student_number || student.student_reference }}</small></span>
              <span><small>初学 · 测验通过</small>
                <template v-if="student.beginner?.total_stages">
                  {{ student.beginner.passed_stages }} / {{ student.beginner.total_stages }}
                  <progress aria-label="初学测验通过阶段" :value="student.beginner.passed_stages" :max="student.beginner.total_stages" />
                </template><template v-else>暂无统计</template>
              </span>
              <span><small>期末 · 自标学完</small>
                <template v-if="student.summary.has_topic_records && data.topic_total">
                  {{ student.summary.completed_topic_ids.length }} / {{ data.topic_total }}
                  <progress aria-label="期末自标学完" :value="student.summary.completed_topic_ids.length" :max="data.topic_total" />
                </template><template v-else>暂无标记</template>
              </span>
              <span><small>曾填写练习</small>{{ student.summary.has_saved_practice ? student.summary.answered_questions + ' 题' : '暂无记录' }}</span>
            </summary>
            <h4 v-else>{{ student.full_name || '名册待匹配' }} <small>{{ student.student_number || student.student_reference }}</small></h4>
            <h5>初学者</h5>
            <div v-if="student.beginner" class="evidence">
              <span>阅读位置 <strong>{{ student.beginner.has_saved_reading_position ? "已保存" : "暂无记录" }}</strong></span>
              <span>已开始测验 <strong>{{ student.beginner.practice_started_stages }}/{{ student.beginner.total_stages }} 阶段</strong></span>
              <span>已测验 <strong>{{ student.beginner.assessed_stages }}/{{ student.beginner.total_stages }} 阶段</strong></span>
              <span>已通过 <strong>{{ student.beginner.passed_stages }}/{{ student.beginner.total_stages }} 阶段</strong></span>
            </div>
            <p v-else class="note">暂无可统计的初学阶段。</p>
            <h5>期末复习</h5>
            <div class="evidence">
              <span>学生自标记学完 <strong>{{ student.summary.has_topic_records ? `${student.summary.completed_topic_ids.length}/${data.topic_total}` : "暂无标记" }}</strong></span>
              <span>曾填写练习题数 <strong>{{ student.summary.has_saved_practice ? `${student.summary.answered_questions}/${data.question_total} 题` : "暂无记录" }}</strong></span>
              <span>曾对照参考答案题数 <strong>{{ student.summary.has_saved_practice ? `${student.summary.checked_questions}/${data.question_total} 题` : "暂无记录" }}</strong></span>
            </div>
            <details v-if="student.summary.has_topic_records">
              <summary>查看自标记的内容</summary>
              <TopicLines compact :items="topicNames(student.summary.completed_topic_ids)" />
            </details>
            <p v-if="student.summary.has_older_bank_records || student.summary.has_unreadable_records" class="note">
              有旧版本或无法读取的记录，未计入以上统计。
            </p>
          </template>
        </component>
      </div>
      <p v-else>当前没有可显示的学生记录。</p>
      <div class="pagination" v-if="data.visible_total > data.limit || data.offset > 0">
        <button type="button" :disabled="loading || data.offset === 0" @click="page(Math.max(0, data.offset - data.limit))">上一页</button>
        <span>{{ data.visible_total }} 人</span>
        <button type="button" :disabled="loading || data.offset + data.limit >= data.visible_total" @click="page(data.offset + data.limit)">下一页</button>
      </div>
    </template>
  </section>
</template>

<style scoped>
.topic-chart { --bar:#4361dd; border-radius:15px; padding:15px; background:#f7f8fc; }
.chart-title { display:flex; flex-wrap:wrap; align-items:center; min-height:32px; gap:6px 14px; margin-bottom:9px; }
.chart-title strong { font-size:15px; color:#24243b; }
.chart-title span { font-size:13px; color:#5b5d71; }
.chart-title :last-child { margin-left:auto; }
.final-progress .chart-title button { background:none; border:0; padding:0 4px; color:#324dc0; min-height:32px; font-size:14px; box-shadow:none; }
.topic-series { display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); gap:8px; }
.final-progress .more-topics { display:block; margin:6px auto 0; color:#304cc9; font-size:14px; min-height:40px; background:none; border:none; box-shadow:none; }
.final-progress .topic-series button {
  display:grid; grid-template-columns:1fr auto; gap:8px; align-items:center; text-align:left;
  background:white; color:#25263e; padding:12px; min-height:58px; font-size:14px; line-height:1.45;
  border:1px solid #e1e3ee; border-radius:11px; box-shadow:none; cursor:pointer; min-width:0;
}
.topic-series button span { overflow-wrap:anywhere; white-space:normal; font-weight:500; }
.topic-series button strong { white-space:nowrap; font-variant-numeric:tabular-nums; }
.topic-series button i { grid-column:1/-1; height:7px; background:#ebeef6; border-radius:8px; overflow:hidden; }
.topic-series button b { display:block; height:100%; border-radius:inherit; background:var(--bar); transform-origin:left; }
.final-progress .topic-series button[aria-pressed=true] { --bar:#3354d7; background:#eaf0ff; border-color:#3354d7; }
.topic-series button:focus-visible { outline:3px solid #4865ea; outline-offset:1px; }
.final-progress .topic-series button:disabled { cursor:default; color:#666a7e; opacity:1; }
.final-progress .topic-series button:enabled:hover { border-color:#6177d8; }
@media(prefers-reduced-motion:no-preference) {
  .grow .topic-series b { animation:fill-track .48s cubic-bezier(.2,.85,.35,1) backwards; transition:width .28s; }
  .grow .topic-series button { transition:box-shadow .17s,transform .17s; }
  .grow .topic-series button:enabled:hover { transform:translateY(-2px); box-shadow:0 4px 0 #d9f479; }
  @keyframes fill-track { from {transform:scaleX(0)} }
}
@media(max-width:960px){.topic-series{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media(max-width:620px){
  .final-progress .topic-chart{margin-block:14px;padding:10px}
  .chart-title strong{width:100%}.chart-title{gap:4px;min-height:60px}
  .final-progress .topic-series button{padding:9px;gap:6px;font-size:13px}
  .topic-series{max-height:270px;overflow-y:auto;gap:6px;padding:3px}
}
@media(max-width:375px){
  .final-progress .topic-series button { grid-template-columns:1fr; align-content:center; padding:8px 10px; gap:3px; }
  .topic-series button strong { color:#405074; font-size:12px; }
  .topic-series button i { height:5px; }
}
.final-progress { margin: 1.25rem 0; padding: 1.25rem; border: 1px solid #dbe4ef; border-radius: 1rem; background: #fff; }
.final-progress-heading, .pagination { display: flex; align-items: center; justify-content: space-between; gap: 1rem; }
.final-progress-heading h3, .student-card h4 { margin: 0 0 .35rem; }
.final-progress-heading p, .note { color: #53677f; font-size: .9rem; }
.counts { font-weight: 650; }
.cohort-picker { display: flex; gap: .6rem; align-items: center; margin-top: .8rem; }
.cohort-picker select { max-width: min(100%, 22rem); }
.student-card h5 { margin: .8rem 0 .3rem; font-size: .95rem; }
.student-list { display: grid; gap: .75rem; }
.student-card { border: 1px solid #e3eaf3; border-radius: .7rem; padding: .9rem; }
.student-card h4 small { font-weight: 400; color: #53677f; }
.evidence { display: flex; flex-wrap: wrap; gap: .7rem 1.5rem; }
.evidence span { display: flex; flex-direction: column; gap: .2rem; color: #53677f; font-size: .9rem; }
.evidence strong { color: #1b3655; }
.student-card details { margin-top: .75rem; }
.pagination { margin-top: 1rem; justify-content: flex-end; }
@media (max-width: 520px) { .final-progress-heading { align-items: flex-start; } .evidence { gap: .7rem; } }
</style>
