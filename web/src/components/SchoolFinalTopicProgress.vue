<script setup lang="ts">
import { ref, watch } from 'vue';
import { ApiError, loadSchoolTopicProgress, saveSchoolTopicProgress, type SchoolTopicProgress } from '../api';

const props = defineProps<{ accessToken: string; courseId: string; topicId: string }>();
const enabled = import.meta.env.VITE_SCHOOL_FINAL_TOPIC_PROGRESS === 'true';
const state = ref<SchoolTopicProgress | null>(null);
const status = ref<'loading' | 'ready' | 'saving' | 'unavailable' | 'error'>('loading');
const message = ref('');
let generation = 0;

function valid(value: SchoolTopicProgress, course: string, topic: string): boolean {
  return value.course_id === course && value.topic_id === topic && Boolean(value.user_id) &&
    /^[0-9a-f]{64}$/.test(value.bank_sha256) && Number.isInteger(value.revision) && value.revision >= 0 &&
    typeof value.completed === 'boolean' && (value.saved_at === null || typeof value.saved_at === 'string');
}

async function load(): Promise<void> {
  const current = ++generation;
  state.value = null; message.value = ''; status.value = 'loading';
  if (!enabled || !props.courseId || !props.topicId || !props.accessToken) {
    status.value = 'unavailable'; return;
  }
  try {
    const result = await loadSchoolTopicProgress(props.courseId, props.topicId, props.accessToken);
    if (current !== generation) return;
    if (!valid(result, props.courseId, props.topicId)) throw new Error('invalid response');
    state.value = result; status.value = 'ready';
  } catch (error) {
    if (current !== generation) return;
    status.value = error instanceof ApiError && error.status === 404 ? 'unavailable' : 'error';
    message.value = '暂时无法读取本节标记，请稍后重试。';
  }
}

async function toggle(): Promise<void> {
  const previous = state.value;
  if (!previous || status.value !== 'ready') return;
  const current = generation, desired = !previous.completed;
  status.value = 'saving'; message.value = '';
  try {
    const result = await saveSchoolTopicProgress({ course_id: previous.course_id, topic_id: previous.topic_id,
      bank_sha256: previous.bank_sha256, expected_revision: previous.revision, completed: desired }, props.accessToken);
    if (current !== generation) return;
    if (!valid(result, previous.course_id, previous.topic_id) || result.user_id !== previous.user_id ||
      result.bank_sha256 !== previous.bank_sha256 || result.revision !== previous.revision + 1 ||
      result.completed !== desired) throw new Error('invalid save response');
    state.value = result; status.value = 'ready';
    message.value = desired ? '已保存本节标记。' : '已撤销本节标记。';
  } catch (error) {
    if (current !== generation) return;
    if (error instanceof ApiError && error.status === 409) {
      await load();
      if (current + 1 === generation && status.value === 'ready') message.value = '另一页面更新了标记，请确认后再操作。';
    } else {
      status.value = 'ready'; message.value = '本次修改未保存，请重试。';
    }
  }
}

watch(() => [props.accessToken, props.courseId, props.topicId], () => { void load(); }, { immediate: true });
</script>

<template>
  <section v-if="status !== 'unavailable'" class="learning-section topic-completion" data-topic-completion>
    <div><strong>本节学习标记</strong><p>由你标记是否学完，教师可查看；标记不代表已经掌握。</p></div>
    <button v-if="state" type="button" :disabled="status !== 'ready'" @click="toggle">
      {{ status === 'saving' ? '正在保存…' : state.completed ? '撤销已学完' : '标记已学完' }}
    </button>
    <button v-else-if="status === 'error'" type="button" @click="load">重试</button>
    <p v-if="message" role="status">{{ message }}</p>
  </section>
</template>

<style scoped>
.topic-completion p{margin:.4rem 0 0;color:var(--muted,#667085);line-height:1.6}
.topic-completion button{margin-top:.8rem;min-height:44px}
</style>
