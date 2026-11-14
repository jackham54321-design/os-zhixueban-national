<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from "vue";
import type { LoginResult } from "../api";
import LoginPage from "./LoginPage.vue";

const props = defineProps<{ busy: boolean; error: string | null }>();
const emit = defineEmits<{
  authenticated: [token: string, result: LoginResult];
  dismiss: [];
}>();
const dialog = ref<HTMLDialogElement | null>(null);
onMounted(() => {
  if (typeof dialog.value?.showModal === "function") dialog.value.showModal();
  else dialog.value?.setAttribute("open", "");
});
onBeforeUnmount(() => { if (typeof dialog.value?.close === "function") dialog.value.close(); });
function dismiss(): void { if (!props.busy) emit("dismiss"); }
</script>

<template>
  <dialog ref="dialog" class="session-recovery-dialog" aria-labelledby="session-recovery-title" data-session-recovery @cancel.prevent="dismiss">
    <h2 id="session-recovery-title">重新登录后继续</h2>
    <p>登录状态已失效。未提交内容仍保留，重新登录后可继续检查和作答。</p>
    <LoginPage :loading="busy" :error-message="error" recovery @authenticated="(token, result) => emit('authenticated', token, result)" />
    <button type="button" class="secondary-action" :disabled="busy" @click="dismiss">暂不登录，保留未提交内容</button>
  </dialog>
</template>
