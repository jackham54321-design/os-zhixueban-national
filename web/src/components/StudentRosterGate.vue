<script setup lang="ts">
import { ref } from "vue";
import { ApiError, bindStudentRoster } from "../api";

const props = defineProps<{ accessToken: string; required: boolean; bound: boolean }>();
const emit = defineEmits<{ bound: [] }>();
const name = ref("");
const number = ref("");
const busy = ref(false);
const error = ref("");

async function submit(): Promise<void> {
  if (!name.value.trim() || !number.value.trim()) {
    error.value = "请填写姓名和学号。";
    return;
  }
  busy.value = true;
  error.value = "";
  try {
    await bindStudentRoster(props.accessToken, number.value.trim(), name.value.trim());
    name.value = "";
    number.value = "";
    emit("bound");
  } catch (caught) {
    error.value = caught instanceof ApiError && caught.code === "student_roster_not_matched"
      ? "填写的姓名、学号与当前课程名册暂未匹配，请核对信息。"
      : "暂时无法完成匹配，请稍后重试。";
  } finally {
    busy.value = false;
  }
}
</script>

<template>
  <section v-if="required && !bound" class="access-page" aria-labelledby="roster-title">
    <form class="access-form roster-form" @submit.prevent="submit">
      <h2 id="roster-title">匹配课程名册</h2>
      <p>请填写老师登记的姓名和学号。已有账号的学习记录会保留。</p>
      <label for="roster-name">姓名</label>
      <input id="roster-name" v-model="name" autocomplete="name" :disabled="busy" />
      <label for="roster-number">学号</label>
      <input id="roster-number" v-model="number" autocomplete="off" :disabled="busy" />
      <p v-if="error" class="inline-error" role="alert">{{ error }}</p>
      <button class="primary-action" type="submit" :disabled="busy">
        {{ busy ? "正在匹配…" : "确认并进入" }}
      </button>
    </form>
  </section>
  <slot v-else />
</template>

<style scoped>
.roster-form { width: min(100%, 32rem); padding: 1.5rem; }
</style>
