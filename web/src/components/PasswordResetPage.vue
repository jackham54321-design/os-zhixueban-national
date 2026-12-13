<script setup lang="ts">
import { studioEnabled } from "../motionStudio";
import { computed, ref } from "vue";
import { passwordValidationMessage } from "../passwordPolicy";
import { authenticationErrorMessage } from "../authErrors";
import {
  ApiError,
  apiValidationMessage,
  confirmPasswordReset,
  sendPasswordResetCode
} from "../api";

const emit = defineEmits<{ (event: "open-login"): void }>();

const step = ref<"email" | "code">("email");
const email = ref("");
const emailCode = ref("");
const password = ref("");
const passwordRepeat = ref("");
const submitting = ref(false);
const error = ref<string | null>(null);
const notice = ref<string | null>(null);

const passwordError = computed(() => passwordValidationMessage(password.value));

function normalizedEmail(): string {
  return email.value
    .replace(/[\s\u00a0\u1680\u2000-\u200f\u2028-\u202f\u3000\ufeff]/g, "")
    .toLowerCase();
}

async function sendCode(): Promise<void> {
  if (!normalizedEmail()) {
    error.value = "请填写邮箱";
    return;
  }
  submitting.value = true;
  error.value = null;
  try {
    await sendPasswordResetCode(normalizedEmail());
    notice.value = "如该邮箱存在可重置的账号，验证码已发送（15分钟内有效）。";
    step.value = "code";
  } catch (caught) {
    error.value = authenticationErrorMessage(caught, "暂时无法发送验证码，请稍后重试。");
  } finally {
    submitting.value = false;
  }
}

async function reset(): Promise<void> {
  if (!emailCode.value) {
    error.value = "请填写邮箱验证码";
    return;
  }
  if (passwordError.value) {
    error.value = passwordError.value;
    return;
  }
  if (password.value !== passwordRepeat.value) {
    error.value = "两次输入的新密码不一致";
    return;
  }
  submitting.value = true;
  error.value = null;
  try {
    await confirmPasswordReset({
      email: normalizedEmail(), email_code: emailCode.value, new_password: password.value
    });
    notice.value = "密码已重置，原登录会话已失效。请用新密码登录。";
    window.setTimeout(() => emit("open-login"), 1200);
  } catch (caught) {
    error.value = caught instanceof ApiError && caught.status === 422
      ? apiValidationMessage(caught, "new_password") ?? "新密码不符合要求，请检查长度和字符组成。"
      : caught instanceof ApiError && caught.code === "invalid_or_expired_verification_code"
      ? "验证码不正确或已过期，请重新发送。"
      : authenticationErrorMessage(caught, "重置失败，请稍后重试。");
  } finally {
    submitting.value = false;
  }
}
</script>

<template>
  <main class="access-page reset-page">
    <section class="access-shell" aria-labelledby="password-reset-title">
      <div class="access-brand">
        <p class="product-name">重置密码</p>
        <p class="product-summary">验证码将发到你的注册邮箱。重置密码后，原登录会话会立即失效。</p>
      </div>
      <div class="access-panel">
        <form class="access-form" @submit.prevent="step === 'email' ? sendCode() : reset()">
          <h1 id="password-reset-title">{{ step === 'email' ? '忘记密码' : '设置新密码' }}</h1>
          <ol v-if="studioEnabled" class="reset-steps" aria-label="重置步骤">
            <li :aria-current="step==='email'?'step':undefined">1　确认邮箱</li>
            <li :aria-current="step==='code'?'step':undefined">2　验证并重置</li>
          </ol>
          <label for="password-reset-email">邮箱</label>
          <input id="password-reset-email" v-model="email" type="email" autocomplete="email"
            :disabled="submitting || step === 'code'" placeholder="you@example.com" />
          <template v-if="step === 'code'">
            <label for="password-reset-code">邮箱验证码</label>
            <input id="password-reset-code" v-model="emailCode" inputmode="numeric" autocomplete="one-time-code" />
            <label for="password-reset-password">新密码</label>
            <p id="password-reset-help" class="access-help">8 至 512 位，需包含大小写字母、数字与特殊字符。</p>
            <input id="password-reset-password" v-model="password" type="password" autocomplete="new-password"
              aria-describedby="password-reset-help" placeholder="输入新密码" />
            <label for="password-reset-repeat">确认新密码</label>
            <input id="password-reset-repeat" v-model="passwordRepeat" type="password" autocomplete="new-password" />
          </template>
          <p v-if="notice" class="inline-success" role="status">{{ notice }}</p>
          <p v-if="error" class="inline-error" role="alert">{{ error }}</p>
          <button class="primary-action" type="submit" :disabled="submitting">
            {{ submitting ? "正在处理…" : step === "email" ? "发送验证码" : "确认重置" }}
          </button>
          <button type="button" class="access-switch" :disabled="submitting" @click="emit('open-login')">
            返回登录
          </button>
        </form>
      </div>
    </section>
  </main>
</template>
