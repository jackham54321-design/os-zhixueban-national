<script setup lang="ts">
import { ref, watch } from "vue";
import { readUiPreference, revealUiTarget, useUiOwner, writeUiPreference } from "../uiPreferences";

const props = defineProps<{ hasQuestions: boolean; hasQa: boolean; hasWorked?: boolean; hasCheckpoints?: boolean; compact?: boolean }>();
const emit = defineEmits<{ change: [size: number, focused: boolean] }>();
const focused = ref(false);
const size = ref(18);
const owner = useUiOwner();
watch(owner, value => {
  const saved = Number(readUiPreference(value, "reading-font"));
  size.value = 18;
  if ((props.compact ? [18, 20, 22] : [16, 18, 20]).includes(saved)) size.value = saved;
}, { immediate: true });

watch([size, focused], () => {
  emit("change", size.value, focused.value);
  writeUiPreference(owner.value, "reading-font", size.value);
}, { immediate: true });

function jump(id: string): void {
  const heading = document.getElementById(id);
  revealUiTarget(heading);
  heading?.scrollIntoView({ block: "start", behavior: "auto" });
  heading?.focus({ preventScroll: true });
}
</script>

<template>
  <div class="exam408-reading-tools" :class="{ 'editorial-reading-tools': compact }" aria-label="阅读工具">
    <nav v-if="!compact" aria-label="本课快速导航">
      <button type="button" @click="jump('fusion-mechanism-title')">01 理解机制</button>
      <button v-if="props.hasWorked" type="button" @click="jump('fusion-worked-title')">02 动手推演</button>
      <button v-if="props.hasCheckpoints" type="button" @click="jump('fusion-selfcheck-title')">03 自测检验</button>
      <button v-if="props.hasQuestions" type="button" @click="jump('past-exam-section-title')">真题</button>
      <button v-if="props.hasQa" type="button" @click="jump('exam408-qa-anchor')">答疑</button>
    </nav>
    <div class="exam408-reading-settings">
      <label for="exam408-font-size">字号</label>
      <select id="exam408-font-size" v-model.number="size">
        <template v-if="compact"><option :value="18">标准</option><option :value="20">舒适</option><option :value="22">大字</option></template>
        <template v-else><option :value="16">标准</option><option :value="18">舒适</option><option :value="20">大字</option></template>
      </select>
      <button type="button" :aria-pressed="focused" @click="focused = !focused">{{ focused ? '退出专注' : '专注阅读' }}</button>
    </div>
  </div>
</template>

