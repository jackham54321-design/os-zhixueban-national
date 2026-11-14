<script setup lang="ts">
import { computed, ref } from "vue";
import { ApiError, loadAccountSession, loginAccount } from "../api";
import { authenticationErrorMessage } from "../authErrors";
import CourseCharacter from "./CourseCharacter.vue";

import type { LoginResult } from "../api";
import { usePageHelp } from "../pageHelp";
const loginHelp = "登录状态仅保存在当前标签页；刷新页面后仍可继续，关闭标签页或退出后清除。教师和管理权限由管理员开通。";
const sharedHelp = usePageHelp(computed(() => [{ title: "登录与账号", text: loginHelp }]));

const props = defineProps<{
  loading?: boolean;
  errorMessage?: string | null;
  notice?: string | null;
  recovery?: boolean;
}>();

const emit = defineEmits<{
  (event: "authenticated", token: string, result: LoginResult): void;
  (event: "open-register"): void;
  (event: "open-password-reset"): void;
}>();

const email = ref("");
const password = ref("");
const reviewAccessCode = ref("");
const submitting = ref(false);
const error = ref<string | null>(null);

function friendlyLoginError(raw: string | null | undefined): string | null {
  return raw ? authenticationErrorMessage(raw) : null;
}

const visibleError = computed(
  () => error.value ?? friendlyLoginError(props.errorMessage)
);

async function submit(): Promise<void> {
  if (submitting.value || props.loading) return;
  if (!email.value || !password.value) {
    error.value = "请输入邮箱和密码";
    return;
  }
  submitting.value = true;
  error.value = null;
  try {
    const result = await loginAccount({ email: email.value, password: password.value });
    emit("authenticated", result.access_token, result);
  } catch (caught) {
    error.value = authenticationErrorMessage(caught);
  } finally {
    submitting.value = false;
  }
}

async function submitReviewAccess(): Promise<void> {
  if (submitting.value || props.loading) return;
  const token = reviewAccessCode.value.trim();
  if (!token) {
    error.value = "请输入审核访问码";
    return;
  }
  submitting.value = true;
  error.value = null;
  try {
    const session = await loadAccountSession(token);
    emit("authenticated", token, {
      user_id: session.user_id,
      email: session.email ?? "",
      access_token: token,
      expires_at: "",
      roles: session.roles
    });
    reviewAccessCode.value = "";
  } catch (caught) {
    error.value =
      caught instanceof ApiError && caught.code === "invalid_access_token"
        ? "审核访问码无效或已过期，请向项目负责人领取新的门禁卡。"
        : "暂时无法验证审核访问码，请稍后再试。";
  } finally {
    submitting.value = false;
  }
}
</script>

<template>
  <main class="access-page login-page" :class="{ 'is-recovery': props.recovery }">
    <section class="access-shell" aria-labelledby="login-title">
      <div v-if="!props.recovery" class="access-brand login-brand">
        <p class="login-kicker">操作系统课程智能体</p>
        <h2 class="login-headline">把原理读懂，<br><em>把题目做对。</em></h2>
        <p class="login-lead">从一张图解开始，把操作系统学明白。</p>
        <div class="login-scene" aria-hidden="true">
          <CourseCharacter class="login-cpu" />
          <CourseCharacter class="login-memory" variant="memory" />
          <CourseCharacter class="login-process" variant="process" />
          <span class="login-sticker">原来如此！</span>
        </div>
        <ul class="login-paths" aria-label="课程学习路径"><li>初学入门</li><li>本校期末</li><li>408 考研</li></ul>
      </div>

      <div class="login-form-column">
       <div class="access-panel">
        <form class="access-form" @submit.prevent="submit">
          <div>
            <p v-if="!props.recovery" class="login-welcome">欢迎回来</p>
            <h1 id="login-title">使用邮箱登录</h1>
            <p class="login-role-hint">学生与老师均使用邮箱登录。</p>
          </div>

          <label for="login-email">邮箱</label>
          <input
            id="login-email"
            v-model="email"
            type="email"
            autocomplete="username"
            spellcheck="false"
            placeholder="you@example.com"
            :aria-invalid="visibleError ? 'true' : 'false'"
            :disabled="submitting || props.loading"
            @input="error = null"
          />

          <label for="login-password">密码</label>
          <input
            id="login-password"
            v-model="password"
            type="password"
            autocomplete="current-password"
            placeholder="登录密码"
            :aria-invalid="visibleError ? 'true' : 'false'"
            :disabled="submitting || props.loading"
            @input="error = null"
            @keydown.enter.prevent="submit"
          />

          <p v-if="props.notice" class="inline-success" role="status">{{ props.notice }}</p>
          <p v-if="visibleError" class="inline-error" role="alert">{{ visibleError }}</p>

          <button
            class="primary-action"
            type="submit"
            :disabled="submitting || props.loading"
          >
            {{ submitting ? "正在登录…" : "登录" }}
          </button>

          <button v-if="!props.recovery" type="button" class="pw-link" @click="emit('open-password-reset')">
            忘记密码？通过邮箱验证码重置
          </button>
        </form>
       </div>

        <details class="review-access-panel">
          <summary>使用专用审核访问码</summary>
          <p class="access-help">
            仅供已收到专用访问码的内容审核者使用。老师日常请使用上方邮箱登录，权限由管理员开通。
          </p>
          <label for="review-access-code">审核访问码</label>
          <input
            id="review-access-code"
            v-model="reviewAccessCode"
            data-review-access-code
            type="password"
            autocomplete="off"
            spellcheck="false"
            placeholder="osa_…"
            :disabled="submitting"
            @input="error = null"
            @keydown.enter.prevent="submitReviewAccess"
          />
          <button
            data-review-access-submit
            class="secondary-action"
            type="button"
            :disabled="submitting || props.loading"
            @click="submitReviewAccess"
          >
            {{ submitting ? "正在核验…" : "进入审核版" }}
          </button>
        </details>
      </div>
    </section>
    <details v-if="!sharedHelp" class="learning-context-details"><summary>登录说明</summary><p>{{ loginHelp }}</p></details>
  </main>
</template>

<style scoped>
.system-fusion .login-page .access-shell { grid-template-columns: minmax(0, 1fr) minmax(0, 510px); align-items: start; gap: 7%; padding: 44px 3% 24px; overflow: visible; min-height: 0; }
.system-fusion .login-page .login-brand { position: relative; min-width: 0; gap: 0; padding: 12px 0 0; }
.login-kicker { margin: 0 0 22px; color: var(--accent); font-size: 14px; font-weight: 750; letter-spacing: .04em; }
.system-fusion .login-page .login-headline { margin: 0; font-size: clamp(36px, 3.7vw, 54px); font-weight: 800; line-height: 1.3; letter-spacing: -.045em; }
.login-headline em { color: var(--accent); font-style: normal; }
.login-lead { margin: 20px 0 0; color: var(--muted); font-size: 17px; line-height: 1.8; }
.login-scene { position: relative; isolation: isolate; width: 100%; max-width: 440px; height: 290px; margin-top: 12px; }
.login-scene .course-character { position: absolute; }
.login-scene .login-cpu { z-index: 2; left: 25%; top: 10px; width: 230px; height: 224px; font-size: 46px; }
.login-scene .login-memory { z-index: 3; right: 0; top: 136px; width: 138px; height: 138px; font-size: 30px; transform: rotate(12deg); }
.login-scene .login-process { z-index: 3; left: 0; top: 144px; width: 110px; height: 118px; font-size: 32px; transform: rotate(-8deg); }
.login-sticker { position: absolute; left: 0; top: 34px; padding: 9px 13px; border: 1px solid var(--ink); border-radius: 9px; color: var(--ink); background: var(--panel); font-size: 14px; transform: rotate(-7deg); box-shadow: 2px 2px 0 var(--ink); }
.login-paths { display: flex; flex-wrap: wrap; gap: 10px; padding: 0; margin: 12px 0 0; list-style: none; }
.login-paths li { padding: 7px 13px; border: 1px solid var(--ink); border-radius: 8px; background: var(--lime); color: var(--ink); font-size: 12px; font-weight: 650; }
.login-paths li:nth-child(2) { background: var(--coral); }
.login-paths li:nth-child(3) { background: var(--lavender); }
.login-form-column { min-width: 0; }
.system-fusion .login-page .access-panel { padding: 32px 34px; border-radius: 23px; }
.login-welcome { display: inline-block; margin: 0 0 16px; padding: 5px 10px; border: 1px solid var(--ink); border-radius: 6px; background: var(--lime); color: var(--ink); font-size: 12px; font-weight: 750; }
.system-fusion .login-page .access-form h1 { margin: 0; font-size: clamp(29px, 2.7vw, 38px); line-height: 1.4; letter-spacing: -.025em; }
.login-role-hint { margin: 10px 0 12px; color: var(--muted); font-size: 14px; line-height: 1.7; }
.system-fusion .login-page .access-form > .primary-action { min-height: 52px; border: 1px solid var(--ink); border-radius: 11px; box-shadow: 2px 3px 0 var(--ink); font-weight: 750; margin-top: 6px; }
.system-fusion .login-page .access-form > .primary-action:disabled { box-shadow: none; border-color: var(--line); }
.system-fusion .login-page .access-switch { display: flex; align-items: center; flex-wrap: wrap; gap: 4px; margin: 4px 0 0; color: var(--muted); font-size: 14px; }
.system-fusion .login-page .access-switch button, .system-fusion .login-page .pw-link { min-height: 44px; border: 0; background: transparent; color: var(--accent); padding: 8px 0; text-align: left; font-size: 14px; box-shadow: none; }
.system-fusion .login-page .access-switch button { padding-inline: 5px; font-weight: 700; }
.system-fusion .login-page .pw-link { justify-self: start; }
.system-fusion .login-page :is(.pw-link, .access-switch button):hover { text-decoration: underline; text-underline-offset: 4px; }
.system-fusion .login-page .review-access-panel { width: 100%; margin: 16px 0 0; padding: 0 6px; border: 0; background: transparent; font-size: 13px; }
.system-fusion .login-page .review-access-panel > summary { min-height: 44px; padding: 12px 0; color: var(--muted); font-size: 13px; font-weight: 400; cursor: pointer; }
.system-fusion .login-page .review-access-panel[open] { padding: 0 16px 16px; border: 1px solid var(--line); border-radius: 13px; background: var(--lavender-soft); }
.system-fusion .login-page .review-access-panel .access-help { font-size: 13px; color: var(--muted); }
.system-fusion .login-page .review-access-panel input { min-width: 0; box-sizing: border-box; color: var(--ink); border-color: var(--control-line); }
.system-fusion .login-page .review-access-panel :is(input, summary):focus-visible { outline: 2px solid var(--accent); outline-offset: 3px; }
.system-fusion .login-page.is-recovery .access-shell { display: block; width: 100%; padding: 0; margin: 0; }
.system-fusion .login-page.is-recovery .access-panel { padding: 0; border: 0; box-shadow: none; background: transparent; }
@media (max-width: 1000px) and (min-width: 761px) {
  .system-fusion .login-page .access-shell { grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 5%; padding-inline: 0; }
  .login-scene { height: 260px; }
  .login-scene .login-cpu { left: 18%; width: 190px; height: 190px; font-size: 38px; }
  .login-scene .login-memory { width: 112px; height: 116px; font-size: 25px; }
  .login-scene .login-process { width: 92px; height: 102px; font-size: 26px; }
  .system-fusion .login-page .access-panel { padding: 28px 24px; }
}
@media (max-width: 760px) {
  .system-fusion .login-page .access-shell { grid-template-columns: minmax(0, 1fr); padding: 10px 0 20px; gap: 24px; }
  .system-fusion .login-page .login-brand { padding: 0 112px 0 0; min-height: 112px; }
  .login-kicker { margin-bottom: 10px; font-size: 12px; }
  .system-fusion .login-page .login-headline { font-size: 29px; line-height: 1.3; }
  .login-lead, .login-paths { display: none; }
  .login-scene { position: absolute; right: 0; top: 0; width: 108px; height: 112px; margin: 0; }
  .login-scene .login-cpu { left: 0; top: 0; width: 108px; height: 110px; font-size: 25px; }
  .login-scene .login-memory, .login-scene .login-process, .login-sticker { display: none; }
  .system-fusion .login-page .access-panel { padding: 25px 22px; border-radius: 20px; }
  .login-welcome { margin-bottom: 12px; }
  .system-fusion .login-page .review-access-panel { margin-top: 14px; }
}
</style>
