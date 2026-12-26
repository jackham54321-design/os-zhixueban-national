<script setup lang="ts">
import { ref, watch } from 'vue';
import { ApiError, loadTeacherContentFeedback, resolveContentFeedback, type ContentFeedback, type ContentFeedbackDecision, type ContentFeedbackList } from '../api';
const props = defineProps<{ accessToken: string; courseId: string }>();
const items = ref<ContentFeedback[]>([]);
const cursor = ref<string | null>(null);
const publishedVersions = ref<ContentFeedbackList['correction_versions']>([]);
const loading = ref(false);
const error = ref('');
const actions = ref<Record<string, ContentFeedbackDecision['action']>>({});
const notes = ref<Record<string,string>>({});
const versions = ref<Record<string,string>>({});
const pending = ref<Record<string,ContentFeedbackDecision>>({});
let generation = 0;
function clearFeedback() {
  items.value = []; cursor.value = null; publishedVersions.value = [];
  pending.value = {}; notes.value = {}; actions.value = {}; versions.value = {};
}
function reportFailure(caught: unknown, fallback: string) {
  if (caught instanceof ApiError && [401,403].includes(caught.status)) {
    clearFeedback();
    error.value = '当前无法查看本课程的反馈，请刷新教师工作台。';
  } else error.value = fallback;
}
async function load(more = false): Promise<void> {
  const current = generation;
  loading.value = true; error.value = '';
  try {
    const list = await loadTeacherContentFeedback(props.accessToken, props.courseId, more ? cursor.value : null);
    if (current !== generation) return;
    items.value = more ? [...items.value, ...list.items.filter(item => !items.value.some(old => old.id === item.id))] : list.items;
    cursor.value = list.next_cursor;
    publishedVersions.value = list.correction_versions;
  } catch (caught) { if (current === generation) reportFailure(caught,'内容反馈暂未读到，点击刷新可重试。'); }
  finally { if (current === generation) loading.value = false; }
}
watch(() => [props.courseId, props.accessToken], () => {
  generation++; clearFeedback();
  if (props.courseId) void load();
}, { immediate: true });
async function resolve(item: ContentFeedback): Promise<void> {
  if (!notes.value[item.id]?.trim() || loading.value) return;
  const current = generation;
  pending.value[item.id] ??= { client_event_id: `feedback-resolve:${crypto.randomUUID()}`, action: actions.value[item.id] ?? 'clarified', note: notes.value[item.id]!.trim(), corrected_content_version_id: actions.value[item.id] === 'corrected' ? versions.value[item.id] || null : null };
  loading.value = true; error.value = '';
  try {
    const result = await resolveContentFeedback(props.accessToken, props.courseId, item.id, pending.value[item.id]!);
    if (current !== generation) return;
    items.value = items.value.map(old => old.id === result.id ? result : old); delete pending.value[item.id];
  } catch (caught) { if (current === generation) reportFailure(caught,'处理尚未确认保存。标记已更正需要本课程实际发布的新版本；可核对后重试。'); }
  finally { if (current === generation) loading.value = false; }
}
</script>
<template>
  <details class="learning-section" data-ui-key="teacher-content-feedback" :data-course-id="courseId" :open="items.some(item => item.status === 'pending')">
    <summary class="fold-summary">学生内容反馈 <small v-if="error" class="fold-count">请查看提示</small><small v-else-if="!loading" class="fold-count">{{ items.filter(item => item.status === 'pending').length }} 待处理</small></summary>
    <button type="button" :disabled="loading" @click="load()">刷新反馈</button><p v-if="error" role="alert">{{ error }}</p>
    <p v-if="!loading && !error && !items.length">当前没有内容反馈。</p>
    <article v-for="item in items" :key="item.id" class="feedback-item">
      <p>{{ item.knowledge_point_source_id }} · {{ item.block_source_id || '整课' }}</p>
      <details><summary>查看原反馈的内容版本</summary><p>{{ item.content_version_id }}</p></details>
      <p>{{ item.message }}</p><p v-if="item.resolution_note">处理说明：{{ item.resolution_note }}</p>
      <form @submit.prevent="resolve(item)"><fieldset :disabled="loading || Boolean(pending[item.id])"><legend>处理内容问题</legend>
        <label>处理方式<select v-model="actions[item.id]" aria-label="处理方式"><option value="clarified">说明，无需更正</option><option value="correction_planned">安排更正</option><option value="corrected">已在新版本更正</option></select></label>
        <label v-if="actions[item.id] === 'corrected'">选择已发布的更正版本<select v-model="versions[item.id]" aria-label="选择已发布的更正版本"><option value="">请选择新发布版本</option><option v-for="version in publishedVersions.filter(version => version.id !== item.content_version_id && (version.path_type === 'exam_408') === (item.path_type === 'exam_408'))" :key="version.id" :value="version.id">{{ version.label }}</option></select></label>
        <label>说明<textarea v-model="notes[item.id]" rows="2" maxlength="1200" /></label>
      </fieldset><button type="submit" :disabled="loading || !notes[item.id]?.trim()">{{ pending[item.id] ? '重试保存' : '保存处理结果' }}</button><button v-if="pending[item.id] && !loading" type="button" @click="delete pending[item.id]">重新编辑</button></form>
    </article>
    <button v-if="cursor" type="button" :disabled="loading" @click="load(true)">查看更多反馈</button>
  </details>
</template>
<style scoped>
.feedback-item { border-top: 1px solid var(--line); padding-block: 1rem; } fieldset { border: 0; min-width: 0; padding: 0; } label { display: grid; gap: .4rem; margin-block: .8rem; } select, input, textarea { width: 100%; max-width: 100%; box-sizing: border-box; font: inherit; padding: .6rem; color: var(--ink); background: var(--panel); border: 1px solid var(--line); }
</style>
