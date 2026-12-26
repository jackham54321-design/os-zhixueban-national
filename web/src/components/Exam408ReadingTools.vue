<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { readUiPreference, revealUiTarget, useUiOwner, writeUiPreference } from "../uiPreferences";
import { studioEnabled, useMotionMode } from "../motionStudio";
const mode = useMotionMode();
const markers: Record<string,string> = {
  "fusion-mechanism-title":"M3 5q5-2 9 1 4-3 9-1v14q-5-2-9 1-4-3-9-1ZM12 6v14",
  "fusion-worked-title":"M4 6h12l-3-3m3 3-3 3M20 18H8l3-3m-3 3 3 3M4 10v8m16-4V6",
  "fusion-selfcheck-title":"M18 5h2v16H4V5h2M8 3h8v4H8zM8 13l3 3 5-5",
  "past-exam-section-title":"M5 3h10l4 4v14H5zM14 3v5h5M9 12h6m-6 4h4",
  "exam408-qa-anchor":"M3 5h18v13h-9l-6 4v-4H3ZM8 10h8m-8 4h5"
};

const props = defineProps<{ hasQuestions: boolean; hasQa: boolean; hasWorked?: boolean; hasCheckpoints?: boolean; compact?: boolean; pilot?: boolean; a2Lesson?: boolean }>();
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

function targetFor(id: string) {
  if (props.a2Lesson && id === "fusion-mechanism-title") return "a2-lesson";
  if (props.a2Lesson && id === "fusion-worked-title") return "a2-lab";
  return id;
}

// Follow the sections that actually rendered. Progress is only a scroll position.
watch([() => props.pilot, outline, () => props.a2Lesson], ([pilot], _, cleanup) => {
  settings.value = false;
  if (!pilot) return;
  let frame = 0;
  function measure() {
    frame = 0;
    const sections = outline.value.map(item => document.getElementById(targetFor(item.id)))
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
    activeId.value = outline.value.find(item => targetFor(item.id) === visible.id)?.id ?? visible.id;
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
  const heading = document.getElementById(targetFor(id));
  revealUiTarget(heading);
  heading?.scrollIntoView({ block: "start", behavior: studioEnabled && mode.value==="immersive" ? "smooth" : "auto" });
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
      <div v-if="studioEnabled" class="reading-track" :class="{ luminous:mode==='immersive' }" aria-hidden="true">
        <i :class="{ started:progress>0 }" :style="{width: progress*100+'%'}"></i>
      </div>
      <progress v-else class="cpu-progress" max="1" :value="progress" aria-hidden="true"></progress>
      <nav aria-label="本课快速导航" :class="{ 'reading-rail':studioEnabled, 'rail-motion':studioEnabled && mode==='immersive' }">
        <button v-for="item in outline" :key="item.id" type="button" :aria-current="activeId===item.id ? 'location' : undefined" @click="jump(item.id)">
          <svg v-if="studioEnabled" aria-hidden="true" width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linejoin="round" stroke-linecap="round"><path :d="markers[item.id]"/></svg>
          {{ item.label }}
        </button>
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

<style scoped>
.reading-track{position:absolute;height:3px;left:0;right:0;bottom:-2px;pointer-events:none}
.reading-track i{display:block;height:100%;position:relative;border-radius:3px;background:#5367ba}
.reading-track.luminous i{background:linear-gradient(90deg,#3451dd,#7861ed 76%,#008969)}
.luminous i.started::after{content:"";position:absolute;right:0;top:50%;width:7px;height:7px;transform:translateY(-50%);border-radius:50%;background:#d9f45c;box-shadow:0 0 0 1px #36513f,0 0 0 4px #c5ec803f}
.system-fusion .cpu-reader .cpu-tools nav.reading-rail button{display:inline-flex;align-items:center;justify-content:center;gap:6px;border-radius:11px;}
.system-fusion .cpu-reader .cpu-tools nav.rail-motion button[aria-current]{color:#1f2938;background:#def683}
.system-fusion .cpu-reader .cpu-tools nav.rail-motion button:nth-child(2)[aria-current]{background:#e3dcff}
.system-fusion .cpu-reader .cpu-tools nav.rail-motion button:nth-child(3)[aria-current]{background:#ffd9c4}
.system-fusion .cpu-reader .cpu-tools nav.rail-motion button:last-child[aria-current]{background:#c4f4e5}
@media(prefers-reduced-motion:no-preference){
  .rail-motion button{transition:color .18s,background-color .18s}
  .rail-motion button[aria-current] svg path{stroke-dasharray:110;animation:redraw .5s ease-out}
  @keyframes redraw{from{stroke-dashoffset:110}}
}
@media(max-width:1050px){.reading-rail svg{display:none}}
</style>

