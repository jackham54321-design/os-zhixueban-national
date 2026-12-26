<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { passwordValidationMessage } from "../passwordPolicy";
import { authenticationErrorMessage } from "../authErrors";
import {
  ApiError,
  apiValidationMessage,
  loadRegistrationPolicy,
  registerAccount,
  sendVerificationCode,
  type RegistrationPolicy,
  type RegisterResult
} from "../api";

const props = defineProps<{
  loading?: boolean;
}>();
const rosterEnabled = import.meta.env.VITE_TEACHER_FINAL_PROGRESS === "true";

const emit = defineEmits<{
  (event: "authenticated", token: string, result: RegisterResult): void;
  (event: "open-login"): void;
}>();

const codeSentFor = ref("");
const email = ref("");
const emailCode = ref("");
const password = ref("");
const passwordRepeat = ref("");
const courseCode = ref("OS-PILOT");
const rosterPolicy = ref<RegistrationPolicy | null>(null);
const rosterPolicyLoading = ref(rosterEnabled);
const rosterPolicyError = ref("");
const rosterAccepted = ref(false);
const studentNumber = ref("");
const fullName = ref("");
const sending = ref(false);
const registering = ref(false);
const sendMessage = ref<string | null>(null);
const error = ref<string | null>(null);

const passwordMismatch = computed(
  () => password.value !== passwordRepeat.value && passwordRepeat.value.length > 0
);
const noticeRows = computed(() => rosterPolicy.value?.required
  ? rosterPolicy.value.document.split(/\r?\n/).map(line => line.trim().replace(/^#{1,6}\s+/, ""))
    .filter(Boolean)
  : []);

onMounted(async () => {
  if (!rosterEnabled) return;
  try {
    rosterPolicy.value = await loadRegistrationPolicy();
  } catch {
    rosterPolicyError.value = "暂时无法读取注册说明，请稍后重试。";
  } finally {
    rosterPolicyLoading.value = false;
  }
});

function normalizedEmail(): string {
  // 剥离复制粘贴混入的空白与零宽字符(全角空格等), 与后端净化规则一致。
  return email.value
    .replace(/[\s\u00a0\u1680\u2000-\u200f\u2028-\u202f\u3000\ufeff]/g, "")
    .toLowerCase();
}

async function sendCode(): Promise<void> {
  if (!email.value) {
    error.value = "请先填写邮箱";
    return;
  }
  sending.value = true;
  error.value = null;
  sendMessage.value = null;
  try {
    await sendVerificationCode(normalizedEmail());
    sendMessage.value = "验证码已发送到邮箱，请查收（15 分钟内有效）。";
    codeSentFor.value = normalizedEmail();
  } catch (caught) {
    if (caught instanceof ApiError) {
      if (caught.code === "email_already_registered") {
        error.value = "该邮箱已注册，请直接登录";
      } else if (caught.status === 422) {
        error.value = "邮箱格式无效，请检查是否复制了多余字符";
      } else {
        error.value = authenticationErrorMessage(caught, "暂时无法发送验证码，请稍后重试。");
      }
    } else {
      error.value = authenticationErrorMessage(caught, "暂时无法发送验证码，请稍后重试。");
    }
  } finally {
    sending.value = false;
  }
}

async function register(): Promise<void> {
  if (rosterEnabled && (rosterPolicyLoading.value || !rosterPolicy.value)) {
    error.value = "请先读取注册说明。";
    return;
  }
  if (rosterPolicy.value?.required &&
      (!rosterAccepted.value || !fullName.value.trim() || !studentNumber.value.trim())) {
    error.value = "请确认说明并填写姓名、学号。";
    return;
  }
  if (!codeSentFor.value || codeSentFor.value !== normalizedEmail()) {
    error.value = "请先向当前邮箱发送验证码";
    return;
  }
  if (!emailCode.value) {
    error.value = "请填写邮箱验证码";
    return;
  }
  const passwordError = passwordValidationMessage(password.value);
  if (passwordError) {
    error.value = passwordError;
    return;
  }
  if (password.value !== passwordRepeat.value) {
    error.value = "两次输入的密码不一致";
    return;
  }
  registering.value = true;
  error.value = null;
  try {
    const result = await registerAccount({
      email: normalizedEmail(),
      email_code: emailCode.value,
      password: password.value,
      course_code: courseCode.value,
      ...(rosterPolicy.value?.required ? {
        full_name: fullName.value.trim(), student_number: studentNumber.value.trim(),
        consent_version: rosterPolicy.value.consent_version,
        policy_sha256: rosterPolicy.value.policy_sha256, accepted: rosterAccepted.value
      } : {})
    });
    if (result.access_token) {
      emit("authenticated", result.access_token, result);
    }
  } catch (caught) {
    if (caught instanceof ApiError) {
      const validationMessage = apiValidationMessage(caught, "password");
      error.value = validationMessage ??
        (caught.code === "invalid_or_expired_verification_code"
          ? "验证码不正确或已过期，请重新发送"
          : caught.code === "student_roster_not_matched"
            ? "填写的姓名、学号与当前课程名册暂未匹配，请核对信息。"
          : caught.code === "email_already_registered"
            ? "该邮箱已注册，请直接登录"
            : authenticationErrorMessage(caught, "暂时无法完成注册，请稍后重试。"));
    } else {
      error.value = authenticationErrorMessage(caught, "暂时无法完成注册，请稍后重试。");
    }
  } finally {
    registering.value = false;
  }
}
</script>

<template>
  <main class="access-page">
    <section class="access-shell" aria-labelledby="register-title">
      <div class="access-brand">
        <p class="product-name">操作系统课程智能体</p>
          <p class="product-summary">
          {{ rosterEnabled ? "阅读说明并匹配课程名册后，完成学生账号注册。" : "填写邮箱、验证码和密码即可注册。注册后默认是学习者；其他权限由管理员开通。" }}
        </p>
      </div>

      <div class="access-panel">
        <form class="access-form" @submit.prevent="register()">
          <div>
            <h1 id="register-title">注册账号</h1>
            <p class="access-help">填写邮箱并获取验证码，随后设置密码。</p>
          </div>
            <p v-if="rosterPolicyLoading" role="status">正在读取注册说明…</p>
            <p v-if="rosterPolicyError" class="inline-error" role="alert">{{ rosterPolicyError }}</p>
            <template v-if="rosterPolicy?.required">
              <details class="registration-notice" open>
                <summary>姓名、学号与课程学习记录使用说明</summary>
                <div class="registration-notice-body" role="document">
                  <p v-for="(line, index) in noticeRows" :key="index">{{ line }}</p>
                </div>
              </details>
              <label class="registration-consent">
                <input v-model="rosterAccepted" type="checkbox" />
                我已阅读并同意以上说明
              </label>
              <template v-if="rosterAccepted">
                <label for="register-name">姓名（用于课程名册匹配）</label>
                <input id="register-name" v-model="fullName" autocomplete="name" :disabled="registering" />
                <label for="register-student-number">学号（用于课程名册匹配）</label>
                <input id="register-student-number" v-model="studentNumber" autocomplete="off" :disabled="registering" />
              </template>
            </template>
            <label for="register-email">邮箱</label>
            <input
              id="register-email"
              v-model="email"
              type="email"
              autocomplete="email"
              spellcheck="false"
              placeholder="you@example.com"
              :aria-invalid="error ? 'true' : 'false'"
              :disabled="sending"
              @input="error = null; codeSentFor = ''; sendMessage = null; emailCode = ''"
            />
            <button type="button" class="secondary-action" :disabled="sending || registering || props.loading" @click="sendCode">
              {{ sending ? "正在发送…" : codeSentFor ? "重新发送验证码" : "发送验证码" }}
            </button>
            <p v-if="sendMessage" class="inline-success" role="status">{{ sendMessage }}</p>

            <label for="register-code">邮箱验证码</label>
            <input
              id="register-code"
              v-model="emailCode"
              type="text"
              inputmode="numeric"
              autocomplete="one-time-code"
              placeholder="6 位数字"
              :aria-invalid="error ? 'true' : 'false'"
              :disabled="registering"
              @input="error = null"
            />

            <label for="register-password">设置密码</label>
            <input
              id="register-password"
              v-model="password"
              type="password"
              autocomplete="new-password"
              placeholder="设置强密码"
              aria-describedby="register-password-help"
              :aria-invalid="passwordMismatch ? 'true' : 'false'"
              :disabled="registering"
              @input="error = null"
            />
            <p id="register-password-help" class="field-help">
              至少 8 位，并同时包含大写字母、小写字母、数字和特殊字符。
            </p>

            <label for="register-password-repeat">再次输入密码</label>
            <input
              id="register-password-repeat"
              v-model="passwordRepeat"
              type="password"
              autocomplete="new-password"
              placeholder="再次输入"
              :aria-invalid="passwordMismatch ? 'true' : 'false'"
              :disabled="registering"
              @input="error = null"
            />
            <p v-if="passwordMismatch" class="inline-error" role="alert">
              两次输入的密码不一致
            </p>
          <p v-if="error" class="inline-error" role="alert">{{ error }}</p>

          <button class="primary-action" type="submit" :disabled="sending || registering || props.loading || rosterPolicyLoading || !!rosterPolicyError">
            {{ registering ? "正在注册…" : "完成注册" }}
          </button>

          <p class="access-switch">
            已有账号？
            <button type="button" @click="emit('open-login')">去登录</button>
          </p>
        </form>
      </div>
    </section>
  </main>
</template>

<style scoped>
.registration-notice-body { overflow-wrap: anywhere; max-height: 16rem; overflow: auto; }
.registration-consent { display: flex; align-items: center; gap: .5rem; }
.registration-consent input { width: auto; }
.access-switch {
  margin-top: 1rem;
  color: var(--muted, #667085);
  font-size: 0.875rem;
}
.access-switch button {
  color: var(--accent, #2f6feb);
  background: none;
  border: none;
  padding: 0;
  cursor: pointer;
}
</style>
