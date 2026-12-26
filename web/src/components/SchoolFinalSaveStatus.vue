<script setup lang="ts">
defineProps<{status:string;message:string}>();
defineEmits<{retry:[]}>();
</script>
<template>
  <div class="school-save-state" aria-live="polite">
    <span v-if="message">{{ message }}</span>
    <span v-else>{{ status==='loading'?'正在恢复作答…':status==='saved'?'已保存，可稍后继续':status==='saving'?'保存中…':'有作答尚未同步' }}</span>
    <button v-if="['pending','error','conflict'].includes(status)" type="button" @click="$emit('retry')">{{ status==='conflict'?'保存此页版本':status==='error'?'重试保存':'立即保存' }}</button>
  </div>
</template>
<style scoped>
.school-save-state{display:flex;align-items:center;flex-wrap:wrap;gap:.7rem;margin:1rem 0;color:var(--muted);font-size:14px;line-height:1.7}.school-save-state button{flex:0 0 auto;white-space:nowrap}
</style>
