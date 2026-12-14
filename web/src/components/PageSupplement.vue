<script setup lang="ts">
import { nextTick, ref, watch } from "vue";
import type { PageHelpEntry } from "../pageHelp";
const props = defineProps<{ entries: PageHelpEntry[]; page: string }>();
const panel = ref<HTMLDetailsElement | null>(null);
function open(): void {
  if (!panel.value) return;
  panel.value.open = true;
  void nextTick(() => {
    panel.value?.scrollIntoView({ block: "start", behavior: "auto" });
    panel.value?.querySelector<HTMLElement>("summary")?.focus({ preventScroll: true });
  });
}
function returnToContent(): void {
  const heading = document.querySelector<HTMLElement>('#system-content :is(h1, h2)');
  heading?.setAttribute("tabindex", "-1");
  heading?.focus();
  heading?.scrollIntoView({ block: "start", behavior: "auto" });
}
watch(() => props.page, () => { if (panel.value) panel.value.open = false; });
defineExpose({ open });
</script>

<template>
  <footer class="page-supplement">
    <details v-if="entries.length" id="page-supplement" ref="panel" data-fold-section="page-supplement" data-ui-key="page-supplement">
      <summary>使用说明与补充信息 <span aria-hidden="true">＋</span></summary>
      <div class="page-supplement-body">
        <dl><template v-for="entry in entries" :key="entry.title"><dt>{{ entry.title }}</dt><dd>{{ entry.text }}</dd></template></dl>
        <button type="button" class="text-action" @click="returnToContent">回到主要内容 ↑</button>
      </div>
    </details>
    <button v-else type="button" class="text-action" @click="returnToContent">回到主要内容 ↑</button>
  </footer>
</template>
