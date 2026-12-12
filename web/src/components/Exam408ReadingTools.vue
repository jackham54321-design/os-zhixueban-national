<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { readUiPreference, revealUiTarget, useUiOwner, writeUiPreference } from "../uiPreferences";

const props = defineProps<{ hasQuestions: boolean; hasQa: boolean; hasWorked?: boolean; hasCheckpoints?: boolean; compact?: boolean; pilot?: boolean }>();
const emit = defineEmits<{ change: [size: number, focused: boolean] }>();
const focused = ref(false);
const size = ref(18);
const owner = useUiOwner();
const bar = ref<HTMLElement>();
const settings = ref(false);
const settingsTrigger = ref<HTMLButtonElement>();
const activeId = ref("fusion-mechanism-title");
const progress = ref(0);
const outline = computed(() => [
  { id:"fusion-mechanism-title", label:"课文" },
  ...(props.hasWorked ? [{ id:"fusion-worked-title", label:"推演" }] : []),
  ...(props.hasCheckpoints ? [{ id:"fusion-selfcheck-title", label:"自测" }] : []),
  ...(props.hasQuestions ? [{ id:"past-exam-section-title", label:"真题" }] : []),
  ...(props.hasQa ? [{ id:"exam408-qa-anchor", label:"答疑" }] : [])
]);

// Follow the sections that actually rendered. Progress is only a scroll position.
watch([() => props.pilot, outline], ([pilot], _, cleanup) => {
  settings.value = false;
  if (!pilot) return;
  let frame = 0;
  function measure() {
    frame = 0;
    const sections = outline.value.map(item => document.getElementById(item.id))
      .filter((el): el is HTMLElement => !!el && el.getClientRects().length > 0);
    if (!sections.length) return;
    const stop = (bar.value?.getBoundingClientRect().bottom ?? 110) + 42;
    let visible = sections[0]!;
    for (const section of sections) {
      if (section.getBoundingClientRect().top <= stop) visible = section;
    }
    const maxScroll = document.documentElement.scrollHeight - window.innerHeight;
    progress.value = maxScroll > 0 ? Math.min(1, Math.max(0, window.scrollY / maxScroll)) : 0;
    if (maxScroll > 0 && maxScroll - window.scrollY <= 2) visible = sections.at(-1)!;
    activeId.value = visible.id;
  }
  function queue() {
    if (!frame && window.requestAnimationFrame) frame = window.requestAnimationFrame(measure);
  }
  function outside(e: Event) {
    if (!bar.value?.contains(e.target as Node)) settings.value = false;
  }
  window.addEventListener("scroll", queue, { passive: true });
  window.addEventListener("resize", queue);
  document.addEventListener("pointerdown", outside);
  document.addEventListener("focusin", outside);
  queue();
  cleanup(() => {
    window.removeEventListener("scroll", queue);
    window.removeEventListener("resize", queue);
    document.removeEventListener("pointerdown", outside);
    document.removeEventListener("focusin", outside);
    if (frame) window.cancelAnimationFrame(frame);
  });
}, { immediate:true, flush:"post" });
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
  settings.value = false;
  const heading = document.getElementById(id);
  revealUiTarget(heading);
  heading?.scrollIntoView({ block: "start", behavior: "auto" });
  heading?.focus({ preventScroll: true });
  if (props.pilot && heading) activeId.value = id;
}
function closeSettings() {
  if (!settings.value) return;
  settings.value = false;
  settingsTrigger.value?.focus();
}
</script>

<template>
  <div ref="bar" class="exam408-reading-tools" :class="{ 'editorial-reading-tools': compact, 'cpu-tools':pilot, 'settings-open':settings }" aria-label="阅读工具" @keydown.esc="closeSettings">
    <template v-if="pilot">
      <progress class="cpu-progress" max="1" :value="progress" aria-hidden="true"></progress>
      <nav aria-label="本课快速导航">
        <button v-for="item in outline" :key="item.id" type="button" :aria-current="activeId===item.id ? 'location' : undefined" @click="jump(item.id)">{{ item.label }}</button>
      </nav>
      <button ref="settingsTrigger" class="cpu-settings-trigger" type="button" :aria-expanded="settings" aria-controls="cpu-settings"
        aria-label="字号与专注阅读" @click="settings=!settings">Aa</button>
    </template>
    <nav v-else-if="!compact" aria-label="本课快速导航">
      <button type="button" @click="jump('fusion-mechanism-title')">01 理解机制</button>
      <button v-if="props.hasWorked" type="button" @click="jump('fusion-worked-title')">02 动手推演</button>
      <button v-if="props.hasCheckpoints" type="button" @click="jump('fusion-selfcheck-title')">03 自测检验</button>
      <button v-if="props.hasQuestions" type="button" @click="jump('past-exam-section-title')">真题</button>
      <button v-if="props.hasQa" type="button" @click="jump('exam408-qa-anchor')">答疑</button>
    </nav>
    <div :id="pilot ? 'cpu-settings' : undefined" class="exam408-reading-settings">
      <label for="exam408-font-size">字号</label>
      <select id="exam408-font-size" v-model.number="size">
        <template v-if="compact"><option :value="18">标准</option><option :value="20">舒适</option><option :value="22">大字</option></template>
        <template v-else><option :value="16">标准</option><option :value="18">舒适</option><option :value="20">大字</option></template>
      </select>
      <button type="button" :aria-pressed="focused" @click="focused = !focused">{{ focused ? '退出专注' : '专注阅读' }}</button>
    </div>
  </div>
</template>

