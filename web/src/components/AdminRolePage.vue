<script setup lang="ts">
import { ref, watch } from "vue";
import { ApiError, grantRole, type GrantRoleResult } from "../api";

const props = defineProps<{
  accessToken: string;
}>();

const email = ref("");
const role = ref<"teacher" | "admin">("teacher");
const scopeType = ref<"system" | "course">("course");
const scopeId = ref("");
const submitting = ref(false);
const error = ref<string | null>(null);
const success = ref<GrantRoleResult | null>(null);
const history = ref<GrantRoleResult[]>([]);

watch(role, (current) => {
  if (current === "admin") {
    scopeType.value = "system";
    scopeId.value = "";
  }
});

async function submit(): Promise<void> {
  if (!email.value) {
    error.value = "请填写目标账号邮箱";
    return;
  }
  if (scopeType.value === "course" && !scopeId.value.trim()) {
    error.value = "课程作用域必须填写课程范围 ID";
    return;
  }
  submitting.value = true;
  error.value = null;
  success.value = null;
  try {
    const result = await grantRole(
      {
        email: email.value,
        role: role.value,
        scope_type: scopeType.value,
        scope_id: scopeType.value === "course" ? scopeId.value.trim() : null
      },
      props.accessToken
    );
    success.value = result;
    history.value.unshift(result);
  } catch (caught) {
    if (caught instanceof ApiError) {
      error.value =
        caught.code === "user_not_found"
          ? "没有找到该邮箱的用户（未注册或已禁用）"
          : caught.code === "cannot_self_promote"
            ? "不能给自己提权"
            : caught.code === "system_admin_required"
              ? "需要系统管理员权限"
              : caught.code === "course_scope_not_found"
                ? "课程范围不存在或已停用"
                : caught.code === "admin_role_requires_system_scope"
                  ? "管理员角色只能授予系统作用域"
                  : `提权失败：${caught.code}`;
    } else {
      error.value = caught instanceof Error ? caught.message : "提权失败";
    }
  } finally {
    submitting.value = false;
  }
}
</script>

<template>
  <section class="admin-roles" aria-labelledby="admin-roles-title">
    <div class="admin-roles-head">
      <p class="step-label">系统管理</p>
      <h2 id="admin-roles-title">角色授权</h2>
      <p class="access-help">
        为已注册账号授予教师或系统管理权限。操作会写入审计记录。
      </p>
    </div>

    <form class="admin-roles-form" @submit.prevent="submit">
      <label for="admin-email">目标账号邮箱</label>
      <input
        id="admin-email"
        v-model="email"
        type="email"
        autocomplete="email"
        spellcheck="false"
        placeholder="student@example.com"
        :disabled="submitting"
        @input="error = null"
      />

      <div class="admin-roles-row">
        <div>
          <label for="admin-role">授予角色</label>
          <select id="admin-role" v-model="role" :disabled="submitting">
            <option value="teacher">教师</option>
            <option value="admin">系统管理者</option>
          </select>
        </div>
        <div v-if="scopeType === 'course'">
          <label for="admin-scope">课程范围 ID</label>
          <input
            id="admin-scope"
            v-model="scopeId"
            type="text"
            placeholder="必填：准确课程 ID"
            :disabled="submitting"
          />
        </div>
        <div>
          <label for="admin-scope-type">作用域</label>
          <select id="admin-scope-type" v-model="scopeType" :disabled="submitting">
            <option value="course" :disabled="role === 'admin'">指定课程</option>
            <option value="system">整个系统</option>
          </select>
        </div>
      </div>

      <p v-if="error" class="inline-error" role="alert">{{ error }}</p>
      <p v-if="success" class="inline-success" role="status">
        已授予 {{ success.role }}（{{ success.scope_type }}）给 {{ success.email }}
      </p>

      <button class="primary-action" type="submit" :disabled="submitting">
        {{ submitting ? "正在提权…" : "授予角色" }}
      </button>
    </form>

    <details v-if="history.length" class="admin-roles-history" data-test="grant-history" data-fold-section="role-grant-history">
      <summary class="fold-summary"><h3>本次会话提权记录 <small class="fold-count">{{ history.length }} 次</small></h3></summary>
      <table>
        <thead>
          <tr><th>邮箱</th><th>角色</th><th>作用域</th></tr>
        </thead>
        <tbody>
          <tr v-for="(item, index) in history" :key="index">
            <td>{{ item.email }}</td>
            <td>{{ item.role }}</td>
            <td>{{ item.scope_type }}{{ item.scope_id ? ` / ${item.scope_id}` : "" }}</td>
          </tr>
        </tbody>
      </table>
    </details>
  </section>
</template>

<style scoped>
.admin-roles {
  max-width: 720px;
  margin: 0 auto;
  padding: 2rem 0;
}
.admin-roles-head h2 {
  margin: 0.5rem 0 0.25rem;
}
.admin-roles-form {
  display: flex;
  flex-direction: column;
  gap: 0.75rem;
  padding: 1.25rem;
  border: 1px solid var(--border, #e4e7ec);
  border-radius: 10px;
  background: var(--surface, #ffffff);
}
.admin-roles-row {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
  gap: 0.75rem;
}
.admin-roles-row label,
.admin-roles-form label {
  font-size: 0.875rem;
  font-weight: 600;
}
.admin-roles-form input,
.admin-roles-form select {
  width: 100%;
  padding: 0.5rem 0.625rem;
  border: 1px solid var(--border, #e4e7ec);
  border-radius: 6px;
}
.admin-roles-history {
  margin-top: 1.5rem;
}
.admin-roles-history table {
  width: 100%;
  border-collapse: collapse;
}
.admin-roles-history th,
.admin-roles-history td {
  padding: 0.5rem;
  border-bottom: 1px solid var(--border, #e4e7ec);
  text-align: left;
  font-size: 0.875rem;
}
</style>
