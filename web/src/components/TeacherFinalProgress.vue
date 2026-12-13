<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { useLayoutSample } from "../uiPreferences";
import { ApiError, loadTeacherFinalProgress, type TeacherFinalProgress } from "../api";

const props = defineProps<{ accessToken: string; courseId: string }>();
const emit = defineEmits<{ refreshed: [] }>();
const data = ref<TeacherFinalProgress | null>(null);
const loading = ref(false);
const error = ref("");
const offset = ref(0);
const cohorts = ref<string[]>([]);
const cohort = ref("");
const layoutSample = useLayoutSample();
const search = ref("");
const rows = computed(() => {
  const students = data.value?.students ?? [];
  if (!layoutSample) return students;
  const query = search.value.trim().toLowerCase();
  return students.filter(s => s.summary && [s.full_name || "名册待匹配", s.student_number || s.student_reference]
    .some(field => field.toLowerCase().includes(query)));
});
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

function topicNames(ids: string[]): string {
  return data.value?.topics.filter(topic => ids.includes(topic.id)).map(topic => topic.title).join("、") || "暂无";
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
      <label v-if="layoutSample && data.students.length" class="student-search">
        <span>查找学生</span><input v-model="search" type="search" :placeholder="data.visible_total > data.limit ? '在本页按姓名或学号查找' : '输入姓名或学号'" />
      </label>
      <p v-if="layoutSample && search.trim() && !rows.length" role="status">本页没有匹配的学生。</p>
      <div v-if="data.students.length" class="student-list">
        <div v-if="layoutSample && rows.length" class="student-summary student-fields" aria-hidden="true">
          <span>学生</span><span>初学 · 测验通过</span><span>期末 · 自标学完</span><span>曾填写练习</span>
        </div>
        <component :is="layoutSample ? 'details' : 'article'" v-for="student in rows" :key="layoutSample ? cohort + ':' + student.student_reference : student.student_reference" class="student-card">
          <template v-if="student.summary">
            <summary v-if="layoutSample" class="student-summary">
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
              <p>{{ topicNames(student.summary.completed_topic_ids) }}</p>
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
