<script setup lang="ts">
import { computed, ref } from "vue";
import { changePassword, ApiError, apiValidationMessage } from "../api";
import { passwordValidationMessage } from "../passwordPolicy";
import { authenticationErrorMessage } from "../authErrors";

const props = defineProps<{ accessToken: string; loading?: boolean }>();
const emit = defineEmits<{
  (e: "done"): void;
  (e: "cancel"): void;
}>();

const currentPassword = ref("");
const newPassword = ref("");
const confirmPassword = ref("");
const submitting = ref(false);
const errorMessage = ref<string | null>(null);
const successMessage = ref<string | null>(null);
const passwordError = computed(() => passwordValidationMessage(newPassword.value));

const canSubmit = computed(
  () =>
    currentPassword.value.length > 0 &&
    passwordError.value === null &&
    newPassword.value === confirmPassword.value &&
    !submitting.value
);

async function submit(): Promise<void> {
  if (!canSubmit.value) return;
  if (newPassword.value !== confirmPassword.value) {
    errorMessage.value = "两次输入的新密码不一致。";
    return;
  }
  submitting.value = true;
  errorMessage.value = null;
  try {
    await changePassword(
      props.accessToken,
      currentPassword.value,
      newPassword.value
    );
    successMessage.value = "密码已修改。所有会话已失效，请用新密码重新登录。";
    window.setTimeout(() => emit("done"), 1200);
  } catch (caught) {
    if (caught instanceof ApiError) {
      if (caught.code === "current_password_mismatch") {
        errorMessage.value = "当前密码不正确。";
      } else if (caught.status === 422) {
        errorMessage.value = apiValidationMessage(caught, "new_password") ?? "新密码不符合要求，请检查长度和字符组成。";
      } else {
        errorMessage.value = authenticationErrorMessage(caught, "暂时无法修改密码，请稍后重试。");
      }
    } else {
      errorMessage.value = "网络错误，请稍后再试。";
    }
  } finally {
    submitting.value = false;
  }
}
</script>

<template>
  <main class="access-page">
    <section class="access-shell" aria-labelledby="cp-title">
      <section class="access-brand" aria-labelledby="cp-title">
        <h1 id="cp-title" class="product-name">修改密码</h1>
        <p class="product-summary">
          修改后，所有登录会话立即失效，需用新密码重新登录。
        </p>
      </section>
      <div class="access-panel">
        <form class="access-form" @submit.prevent="submit">
        <label for="cp-current">当前密码</label>
        <input
          id="cp-current"
          v-model="currentPassword"
          type="password"
          autocomplete="current-password"
          required
        />
        <label for="cp-new">新密码</label>
        <p id="cp-password-help" class="access-help">8 至 512 位，需包含大小写字母、数字与特殊字符。</p>
        <input
          id="cp-new"
          v-model="newPassword"
          type="password"
          autocomplete="new-password"
          aria-describedby="cp-password-help cp-password-error"
          :aria-invalid="newPassword && passwordError ? 'true' : 'false'"
          placeholder="至少 8 位，含大小写字母、数字与特殊字符"
          required
        />
        <p id="cp-password-error" class="inline-error" role="alert">{{ newPassword ? passwordError : '' }}</p>
        <label for="cp-confirm">确认新密码</label>
        <input
          id="cp-confirm"
          v-model="confirmPassword"
          type="password"
          autocomplete="new-password"
          required
        />
        <p v-if="errorMessage" class="inline-error" role="alert">{{ errorMessage }}</p>
        <p v-if="successMessage" class="inline-success" role="status">{{ successMessage }}</p>
        <button
          type="submit"
          class="primary-action"
          :disabled="!canSubmit || props.loading"
        >
          {{ submitting ? "提交中..." : "确认修改" }}
        </button>
        <button
          type="button"
          class="access-switch"
          :disabled="submitting"
          @click="emit('cancel')"
        >
          取消并返回
        </button>
        </form>
      </div>
    </section>
  </main>
</template>

<style scoped>
.inline-success {
  color: var(--color-success, #2f855a);
  font-size: 13px;
  margin: 4px 0 0;
}
</style>
