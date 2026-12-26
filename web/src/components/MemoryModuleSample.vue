<script setup lang="ts">
import { computed, nextTick, watch } from "vue";
import { useRoute } from "vue-router";

import MemoryAddressLessonSample from "./MemoryAddressLessonSample.vue";
import MemoryUnitLessonSample from "./MemoryUnitLessonSample.vue";

const route = useRoute();
const unitNumber = computed(() => {
  const raw = route.query.unit;
  if (raw === undefined) return 1;
  const parsed = Number(raw);
  return typeof raw === "string" && Number.isInteger(parsed) && parsed >= 1 && parsed <= 8
    ? parsed
    : null;
});

watch(unitNumber, async (current, previous) => {
  if (current === previous) return;
  await nextTick();
  window.scrollTo({ left: 0, top: 0 });
});
</script>

<template>
  <MemoryAddressLessonSample v-if="unitNumber === 1" />
  <MemoryUnitLessonSample v-else-if="unitNumber" :unit-number="unitNumber" />
  <main v-else class="learning-page" role="alert">
    <h1>这个教学单元不存在</h1>
    <p>请从内存管理样板的第一单元重新进入。</p>
  </main>
</template>
