<script setup lang="ts">
import { computed, ref } from "vue";

import type { PilotPolicy, PilotStatus } from "../api";

interface RuntimeCheck {
  label: string;
  detail: string;
  ok: boolean;
  expectedPending?: boolean;
}

const props = defineProps<{
  policy: PilotPolicy | null;
  status: PilotStatus | null;
  loading: boolean;
  errorMessage: string | null;
  successMessage: string | null;
  runtimeChecks: RuntimeCheck[];
  systemLoading: boolean;
  systemError: string | null;
}>();

const emit = defineEmits<{
  consent: [];
  withdraw: [];
  refresh: [];
}>();

const localError = ref<string | null>(null);
const accepted = ref(false);
const policyRows = computed(() => {
  const rows: Array<{ kind: "heading" | "paragraph" | "list"; text: string }> = [];
  for (const raw of (props.policy?.learning_notice ?? props.policy?.document ?? "").split(/\r?\n/)) {
    const line = raw.trim().replace(/`/g, "");
    if (!line) continue;
    if (/^#{1,6}\s/.test(line)) {
      rows.push({ kind: "heading", text: line.replace(/^#{1,6}\s+/, "") });
    } else if (/^\d+\.\s/.test(line)) {
      rows.push({ kind: "list", text: line });
    } else if (/^\s{2,}/.test(raw) && rows.length) {
      rows[rows.length - 1].text += ` ${line}`;
    } else {
      rows.push({ kind: "paragraph", text: line.replace(/^>\s?/, "") });
    }
  }
  return rows;
});

const isStudent = computed(() => props.status?.roles.includes("student") ?? false);
const isTeacher = computed(() => props.status?.roles.includes("teacher") ?? false);
const learningAccess = computed(() => props.status?.learning_access_allowed ??
  props.status?.current_consent_granted ?? false);
const noticeOnly = computed(() => typeof props.status?.learning_access_allowed === "boolean");
const isAuthorized = computed(
  () => isTeacher.value || (isStudent.value && learningAccess.value)
);
const visibleRoles = computed(() => {
  const labels: Record<string, string> = {
    admin: "系统管理员",
    content_previewer: "内容预览员",
    student: "学习者",
    teacher: "教师"
  };
  return (props.status?.roles ?? []).map((role) => labels[role] ?? role).join("、");
});
const showConsent = computed(
  () => Boolean(!noticeOnly.value && props.policy && props.status &&
    isStudent.value && !props.status.current_consent_granted)
);
const visibleError = computed(() =>
  friendlyAccessError(localError.value ?? props.errorMessage)
);

function friendlyAccessError(raw: string | null): string | null {
  if (!raw) return null;
  const knownMessages: Record<string, string> = {
    invalid_access_token: "登录状态无效或已失效",
    authentication_not_configured: "登录服务尚未配置完成",
    pilot_consent_not_configured: "隐私说明尚未配置完成"
  };
  if (knownMessages[raw]) return knownMessages[raw];
  if (raw.includes("Failed to fetch") || raw.includes("NetworkError")) {
    return "暂时无法连接服务";
  }
  return raw;
}

function submitConsent(): void {
  if (!accepted.value || props.loading) return;
  emit("consent");
}

function clearLocalError(): void {
  localError.value = null;
}
</script>

<template>
  <main class="access-page">
    <template v-if="!isAuthorized || showConsent">
      <p v-if="!showConsent && loading" class="access-help">正在验证身份…</p>
      <template v-else-if="noticeOnly && isStudent && !learningAccess">
        <p class="access-help">当前账号的学习服务已停止。</p>
        <slot name="account-controls" />
        <button v-if="!status?.deletion_request_status" type="button" :disabled="loading"
          @click="emit('withdraw')">重新提交删除请求</button>
      </template>
      <section v-if="showConsent" class="access-shell" aria-labelledby="access-title">
        <div class="access-brand">
          <p class="product-name">操作系统课程智能体</p>
          <p class="product-summary">
            阅读、练习与复盘。
          </p>
        </div>

        <div class="access-panel">
          <form class="access-form consent-form" @submit.prevent="submitConsent">
            <div>
              <p class="step-label">进入前确认</p>
              <h1 id="access-title">确认隐私说明</h1>
              <p class="access-help">
                请先了解系统会记录什么，再决定是否进入。
              </p>
            </div>

            <div class="consent-document" data-test="consent-document" role="document">
              <template v-for="(row, index) in policyRows" :key="index">
                <h2 v-if="row.kind === 'heading'">{{ row.text }}</h2>
                <p v-else :class="{ 'consent-list-item': row.kind === 'list' }">{{ row.text }}</p>
              </template>
            </div>

            <div class="consent-checks">
              <label>
                <input v-model="accepted" type="checkbox" />
                <span>我已完整阅读并同意以上内容</span>
              </label>
            </div>
            <p v-if="visibleError" class="inline-error" role="alert">
              {{ visibleError }}。可以保持本页并重新提交。
            </p>
            <button
              class="primary-action"
              type="submit"
              :disabled="loading || !accepted"
            >
              {{ loading ? "正在记录…" : "同意并进入学习" }}
            </button>
          </form>
        </div>
      </section>

      <details v-if="showConsent" class="system-details">
        <summary>查看系统状态</summary>
        <div class="system-detail-body">
          <div class="system-detail-heading">
            <p>这部分用于排查服务问题。</p>
            <button type="button" :disabled="systemLoading" @click="emit('refresh')">
              {{ systemLoading ? "检查中…" : "重新检查" }}
            </button>
          </div>
          <p v-if="systemError" class="inline-error" role="alert">
            暂时无法读取系统状态：{{ systemError }}
          </p>
          <div v-else class="compact-checks" aria-live="polite">
            <article v-for="check in runtimeChecks" :key="check.label">
              <span :class="{ ok: check.ok }" aria-hidden="true"></span>
              <div>
                <strong>{{ check.label }}</strong>
                <small>{{ check.detail }}</small>
              </div>
              <b>{{ check.ok ? "已就绪" : check.expectedPending ? "人工条件" : "待就绪" }}</b>
            </article>
          </div>
        </div>
      </details>
    </template>

    <template v-if="isAuthorized">
      <header class="session-bar">
        <div v-if="isTeacher || status?.roles.some(role => role !== 'student')">
          <strong>{{ isTeacher && !isStudent ? '教师工作区' : '学习与探索' }}</strong>
          <span>当前身份：{{ visibleRoles }}</span>
        </div>
        <details class="fusion-account-menu">
          <summary>账号与隐私</summary>
          <div class="fusion-account-menu-body">
          <slot name="account-controls" />
          <details v-if="noticeOnly && policy" class="consent-document">
            <summary>学习服务与隐私说明</summary>
            <template v-for="(row, index) in policyRows" :key="index">
              <h2 v-if="row.kind === 'heading'">{{ row.text }}</h2>
              <p v-else>{{ row.text }}</p>
            </template>
          </details>
        <button
          v-if="isStudent && learningAccess"
          type="button"
          class="danger secondary-action session-danger-action"
          data-action="withdraw-and-delete"
          :disabled="loading"
          @click="emit('withdraw')"
        >
          {{ noticeOnly ? '停止使用并请求删除数据' : '撤回同意并请求删除数据' }}
        </button>
          </div>
        </details>
      </header>
      <p v-if="successMessage && successMessage !== '登录成功。'" class="inline-success" role="status">
        {{ successMessage }}
      </p>
      <p v-if="errorMessage" class="inline-error" role="alert">
        {{ errorMessage }}
      </p>
      <slot />
    </template>
  </main>
</template>
