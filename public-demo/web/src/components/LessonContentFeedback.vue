<script setup lang="ts">
import { ref, watch } from 'vue';
import { ApiError, loadMyContentFeedback, submitContentFeedback, type CheckpointContext, type ContentFeedback, type ContentFeedbackSubmission } from '../api';
const props = defineProps<{ accessToken: string; context: CheckpointContext; blocks: Array<{source_id:string; title:string | null; text?:string | null; block_type?: string}> }>();
const category = ref<ContentFeedbackSubmission['category']>('unclear');
const location = ref('');
const message = ref('');
const sending = ref(false);
const error = ref('');
const sent = ref(false);
const history = ref<ContentFeedback[]>([]);
const pending = ref<ContentFeedbackSubmission | null>(null);
let generation = 0;
function locationLabel(block: typeof props.blocks[number], index: number): string {
  return block.title || block.text?.slice(0, 28) || `第${index + 1}段${block.block_type === 'image' ? '图示' : '内容'}`;
}
watch(() => [JSON.stringify(props.context), props.accessToken], async () => {
  const current = ++generation;
  message.value = ''; location.value = ''; sent.value = false; error.value = ''; pending.value = null; history.value = [];
  try { const list = await loadMyContentFeedback(props.accessToken, props.context); if (!Array.isArray(list.items)) throw new Error('invalid feedback response'); if (current === generation) history.value = list.items; }
  catch { if (current === generation) error.value = '之前的反馈暂未读到，可稍后重试。'; }
}, { immediate: true });
async function submit(): Promise<void> {
  if (!message.value.trim() || sending.value) return;
  const current = generation;
  sending.value = true; error.value = '';
  pending.value ??= { ...props.context, client_event_id: `feedback:${crypto.randomUUID()}`, category: category.value, block_source_id: location.value || null, message: message.value.trim() };
  try {
    const result = await submitContentFeedback(props.accessToken, pending.value);
    if (current !== generation) return;
    history.value = [result, ...history.value.filter(item => item.id !== result.id)];
    sent.value = true; pending.value = null; message.value = '';
  } catch (caught) { if (current === generation) error.value = caught instanceof ApiError && caught.code === 'content_generation_changed' ? '课程已换版，请复制反馈文字后刷新，核对新版再提交。' : '反馈尚未确认收到。文字仍保留，点击提交可重试同一次请求。'; }
  finally { if (current === generation) sending.value = false; }
}
</script>
<template>
  <details class="learning-section lesson-content-feedback"><summary class="fold-summary">反馈内容问题 <small class="fold-count" v-if="history.length">{{ history.length }} 条</small></summary>
    <p>哪里讲不清、知识或答案有误，都可以指出。课程版本和知识点会随反馈一同记录。</p>
    <form @submit.prevent="submit"><fieldset :disabled="sending || Boolean(pending)"><legend>指出一个具体问题</legend>
      <label>问题类型<select v-model="category" aria-label="问题类型"><option value="unclear">讲解不清楚</option><option value="knowledge">知识或图示有误</option><option value="answer">答案或解析有误</option><option value="other">其他内容问题</option></select></label>
      <label>所在位置<select v-model="location" aria-label="所在位置"><option value="">本课整体</option><option v-for="(block, index) in blocks" :key="block.source_id" :value="block.source_id">{{ locationLabel(block, index) }}</option></select></label>
      <label>具体说明<textarea v-model="message" rows="3" maxlength="1200" /></label>
    </fieldset><button type="submit" :disabled="sending || !message.trim()">{{ sending ? '提交中…' : pending ? '重试这次反馈' : '提交反馈' }}</button><button v-if="pending && !sending" type="button" @click="pending = null">重新编辑</button></form>
    <p v-if="error" role="alert">{{ error }}</p><p v-if="sent" role="status">反馈已收到，可以继续学习。</p>
    <article v-for="item in history" :key="item.id"><small v-if="item.content_version_id !== context.content_version_id || item.course_path_binding_id !== context.course_path_binding_id">历史版本反馈，处理状态对应当时的内容。</small><p>{{ item.message }}</p><p>{{ item.status === 'pending' ? '待处理' : item.status === 'correction_planned' ? '已安排更正' : item.status === 'corrected' ? '教师说明已在新版本更正' : '已说明' }}</p><p v-if="item.resolution_note">{{ item.resolution_note }}</p></article>
  </details>
</template>
<style scoped>
label { display: grid; gap: .4rem; margin: 1rem 0; } fieldset { border: 0; padding: 0; min-width: 0; } textarea, select { box-sizing: border-box; width: 100%; max-width: 100%; font: inherit; color: var(--ink); background: var(--panel); padding: .65rem; border: 1px solid var(--line); } article { border-top: 1px solid var(--line); margin-top: 1rem; }
</style>
