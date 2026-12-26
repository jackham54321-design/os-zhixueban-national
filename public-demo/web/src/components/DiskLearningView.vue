<script setup lang="ts">
import { computed, inject, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, watch, type Component } from "vue";
import { motionEnabledKey } from "../uiPreferences";
import copy from "../data/disk3dCopy.json";
import { diskSceneControl, ownDiskFrame, parseDiskSceneState,
  type DiskLessonSnapshot, type DiskLessonTopic, type DiskSceneAction } from "../diskSceneBridge";
import type { DiskSceneState } from "../visuals/diskScene3d";

const props = defineProps<{ topic: DiskLessonTopic; sourceRoot: HTMLElement | null }>();
const open = ref(false), failed = ref(false), exploded = ref(false);
const snapshot = shallowRef<DiskLessonSnapshot | null>(null);
const scene = shallowRef<Component | null>(null);
const motion = inject(motionEnabledKey, ref(true));
const selectedSurface = ref(0), selectedTrack = ref(30), selectedSector = ref(2);
const seekAlgorithms = [
  { action: "fcfs", code: "FCFS", label: "FCFS" },
  { action: "sstf", code: "SSTF", label: "SSTF" },
  { action: "scan", code: "SCAN", label: "本校 SCAN" },
  { action: "cscan", code: "CSCAN", label: "本校 C-SCAN" },
] as const;
let frame: Window | null = null, generation = 0;
let timeout: ReturnType<typeof setTimeout> | undefined;

function requestState(): void {
  for (const candidate of props.sourceRoot?.querySelectorAll<HTMLIFrameElement>("iframe.supplemental-html-demo") ?? []) {
    candidate.contentWindow?.postMessage({ ...diskSceneControl(props.topic, "request"), explore: open.value }, "*");
  }
}
function receive(event: MessageEvent): void {
  const owner = ownDiskFrame(props.sourceRoot, event.source);
  if (!owner) return;
  const received = parseDiskSceneState(event.data, props.topic);
  if (!received) return;
  frame = owner; snapshot.value = received;
  if (received.topic === "file-bitmap") selectedSurface.value = Math.min(selectedSurface.value, received.surfaces - 1);
}
function iframeLoaded(event: Event): void {
  if (event.target instanceof HTMLIFrameElement) requestState();
}
function control(action: DiskSceneAction): void {
  if (!snapshot.value?.visible || !frame || ownDiskFrame(props.sourceRoot, frame) !== frame) return;
  frame.postMessage(diskSceneControl(props.topic, action), "*");
}
const state = computed<DiskSceneState | null>(() => {
  const value = snapshot.value;
  if (!value) return null;
  if (value.topic === "file-bitmap") return {
    mode: "structure", surfaces: value.surfaces, tracksPerSurface: 100, sectorsPerTrack: 16,
    selectedSurface: selectedSurface.value, selectedTrack: selectedTrack.value,
    selectedSector: selectedSector.value, rotationRadians: 0, phase: "idle", exploded: exploded.value,
  };
  if (value.topic === "disk-seek") return {
    mode: "seek", surfaces: 1, tracksPerSurface: 221, sectorsPerTrack: 1,
    selectedSurface: 0, selectedTrack: value.path[value.position]!, selectedSector: 0,
    rotationRadians: 0, phase: "idle", exploded: false,
    seekFromTrack: value.path[Math.max(0, value.position - 1)]!,
  };
  return {
    mode: "rotation", surfaces: 1, tracksPerSurface: 1, sectorsPerTrack: 8,
    selectedSurface: 0, selectedTrack: 0, selectedSector: value.sectorUnder - 1,
    rotationRadians: value.cursor * Math.PI / 4, phase: value.phase, exploded: false,
    recordLabels: (value.layout === "original" ? "ABCDEFGH" : "ADGBEHCF").split(""),
  };
});
const rotation = computed(() => snapshot.value?.topic === "disk-rotation" ? snapshot.value : null);
const seek = computed(() => snapshot.value?.topic === "disk-seek" ? snapshot.value : null);
const phaseLabel = computed(() => rotation.value ? ({ read: "读取", wait: "等待", process: "CPU处理", idle: "全部完成" }[rotation.value.phase]) : "");

async function setOpen(show: boolean): Promise<void> {
  open.value = show; const current = ++generation;
  clearTimeout(timeout);
  if (!open.value) { scene.value = null; requestState(); return; }
  failed.value = false; requestState();
  timeout = setTimeout(() => { if (current === generation && (!scene.value || !snapshot.value)) failed.value = true; }, 15000);
  try {
    // Keep the WebGL bundle out of courses without a disk lesson.
    const component = (await import("./DiskScene3D.vue")).default;
    if (current === generation && open.value && !failed.value) scene.value = component;
  } catch { if (current === generation) failed.value = true; }
}
// Start on the lesson page only. A late import must not reopen a closed view.
onMounted(() => { void setOpen(true); });
watch(() => props.sourceRoot, (root, previous) => {
  previous?.removeEventListener("load", iframeLoaded, true);
  root?.addEventListener("load", iframeLoaded, true);
  void nextTick(requestState);
}, { immediate: true });
watch(() => props.topic, () => {
  generation++; clearTimeout(timeout); open.value = false; failed.value = false;
  scene.value = null; snapshot.value = null; frame = null;
  selectedSurface.value = 0; selectedTrack.value = 30; selectedSector.value = 2;
  void setOpen(true);
});
window.addEventListener("message", receive);
onBeforeUnmount(() => {
  generation++; clearTimeout(timeout);
  window.removeEventListener("message", receive);
  props.sourceRoot?.removeEventListener("load", iframeLoaded, true);
});
</script>

<template>
  <section class="disk-learning-view" aria-label="磁盘三维观察" data-disk-3d>
    <button class="disk-entry" type="button" :aria-expanded="open" @click="setOpen(!open)">
      <span>{{ open ? copy.return_2d : copy.entry }}</span><span aria-hidden="true">{{ open ? '−' : '＋' }}</span>
    </button>
    <div v-if="open" class="disk-view-content">
      <p class="disk-intro">{{ topic === 'file-bitmap' ? copy.intro_structure : topic === 'disk-seek' ? copy.seek_intro : copy.intro_rotation }}</p>
      <p v-if="failed" class="disk-fallback" role="status">{{ copy.unavailable }}</p>
      <p v-else-if="!scene || !state" role="status">{{ copy.loading }}</p>
      <template v-else>
        <component :is="scene" :state="state" :active="open && !failed" :motion="motion" @unavailable="failed = true; scene = null" />
        <div v-if="topic === 'file-bitmap' && snapshot?.topic === 'file-bitmap'" class="disk-structure-controls">
          <div class="disk-givens">{{ snapshot.surfaces }}个盘面 × 每面100磁道 × 每道16扇区；每扇区512 B</div>
          <label>盘面<select v-model.number="selectedSurface"><option v-for="face in snapshot.surfaces" :key="face" :value="face - 1">{{ face }} / {{ snapshot.surfaces }} · 第{{ Math.ceil(face / 2) }}片{{ face % 2 ? '上面' : '下面' }}</option></select></label>
          <label>磁道<input v-model.number="selectedTrack" type="range" min="0" max="99" step="1"><output>{{ selectedTrack }}</output></label>
          <label>扇区<select v-model.number="selectedSector"><option v-for="sector in 16" :key="sector" :value="sector - 1">{{ sector }}</option></select></label>
          <label class="disk-explode"><input v-model="exploded" type="checkbox">拉开盘面</label>
          <p>{{ copy.selection_help }}</p>
          <p>{{ copy.surface_help }}</p>
        </div>
        <div v-else-if="seek" class="disk-seek-controls">
          <p class="disk-clock" aria-live="polite"><strong>磁道 {{ seek.path[seek.position] }}</strong><span>已服务 {{ seek.position }} / 8</span><span>累计 {{ seek.distance }} 个磁道</span></p>
          <p v-if="!seek.visible" class="disk-locked">{{ copy.seek_step }}</p>
          <div class="disk-actions disk-seek-algorithms"><button v-for="algorithm in seekAlgorithms" :key="algorithm.code" type="button" :disabled="!seek.visible" :aria-pressed="seek.algorithm === algorithm.code" @click="control(algorithm.action)">{{ algorithm.label }}</button></div>
          <p class="disk-leg" v-if="seek.position">{{ seek.path[seek.position - 1] }} → {{ seek.path[seek.position] }}：移动 {{ Math.abs(seek.path[seek.position]! - seek.path[seek.position - 1]!) }} 个磁道</p>
          <p class="disk-leg" v-else>从磁道 72 出发</p>
          <div class="disk-actions"><button type="button" :disabled="!seek.visible || seek.position === 0" @click="control('previous')">← 上一步</button><button type="button" :disabled="!seek.visible || seek.position === 8" @click="control('next')">服务下一请求 →</button><button type="button" :disabled="!seek.visible" @click="control('reset')">重来</button></div>
          <p class="disk-note">{{ copy.seek_scale }}</p>
        </div>
        <div v-else-if="rotation" class="disk-rotation-controls">
          <p class="disk-clock" aria-live="polite"><strong>{{ rotation.cursor }} ms</strong><span>{{ phaseLabel }}{{ rotation.record ?? '' }}</span><span>磁头下：扇区{{ rotation.sectorUnder }}</span></p>
          <p v-if="!rotation.visible" class="disk-locked">{{ copy.locked_help }}</p>
          <div class="disk-actions"><button type="button" :disabled="!rotation.visible || rotation.cursor === 0" @click="control('previous')">← 上1ms</button><button type="button" :disabled="!rotation.visible || rotation.cursor === rotation.end" @click="control('next')">下一毫秒 →</button><button type="button" :disabled="!rotation.visible" @click="control('reset')">重来</button></div>
          <div class="disk-actions"><button type="button" :disabled="!rotation.visible" :aria-pressed="rotation.layout === 'original'" @click="control('original')">原顺序 A—H</button><button type="button" :disabled="!rotation.visible" :aria-pressed="rotation.layout === 'optimized'" @click="control('optimized')">交错布局示例</button></div>
        </div>
        <p class="disk-note">{{ topic === 'disk-seek' ? copy.camera_help_seek : copy.camera_help }}</p>
      </template>
    </div>
  </section>
</template>

<style scoped>
.disk-learning-view{margin:0 0 18px;color:var(--ink,#243047);min-width:0}.disk-entry{display:flex;align-items:center;justify-content:space-between;gap:20px;width:100%;min-height:48px;padding:10px 16px;border:1px solid var(--control-line,#9297a4);border-radius:12px;background:var(--lavender-soft,#f3efff);font:600 15px/1.5 var(--ui-font, sans-serif);color:inherit;cursor:pointer}.disk-entry:hover{background:var(--lime-soft,#f3f9d0)}.disk-view-content{padding:16px 0 0;min-width:0}.disk-intro{font-size:15px;line-height:1.8;margin:0 0 14px;max-width:70ch}.disk-note{font-size:12px;color:var(--muted,#5b6474);line-height:1.6;margin:12px 0 0}.disk-fallback,.disk-locked{padding:12px;border-radius:10px;background:var(--lime-soft,#f3f9d0);font-size:14px;line-height:1.7}.disk-structure-controls{display:flex;gap:12px 20px;align-items:center;flex-wrap:wrap;padding:16px 0}.disk-givens,.disk-explode,.disk-structure-controls p{flex-basis:100%;font-size:14px;line-height:1.7;margin:0}.disk-structure-controls label{display:flex;align-items:center;gap:9px;min-height:44px;font-size:14px}.disk-structure-controls select{padding:6px;min-height:44px;font:inherit}.disk-structure-controls input[type=range]{max-width:140px;min-height:44px;accent-color:var(--accent,#354fda)}.disk-structure-controls input[type=checkbox]{accent-color:var(--accent,#354fda)}.disk-structure-controls output{font-variant-numeric:tabular-nums}.disk-clock{display:flex;align-items:baseline;flex-wrap:wrap;gap:8px 24px;font-size:14px}.disk-clock strong{font-size:24px;font-variant-numeric:tabular-nums}.disk-actions{display:flex;flex-wrap:wrap;gap:8px;margin-top:10px}.disk-actions button{min-height:44px;border:1px solid var(--control-line,#9297a4);border-radius:9px;padding:8px 12px;background:var(--panel,#fff);color:inherit;font:600 14px/1.5 var(--ui-font,sans-serif);cursor:pointer}.disk-actions button[aria-pressed=true]{background:var(--lime-soft,#f3f9d0)}.disk-actions button:disabled{opacity:.5;cursor:default}.disk-learning-view button:focus-visible,.disk-learning-view input:focus-visible,.disk-learning-view select:focus-visible{outline:3px solid var(--accent,#354fda);outline-offset:3px}
.disk-seek-algorithms{display:grid;grid-template-columns:repeat(4,minmax(0,1fr))}.disk-leg{font-size:14px;line-height:1.7}
@media(max-width:480px){.disk-structure-controls{gap:8px 12px}.disk-structure-controls p{font-size:13px}.disk-actions button{flex:1}.disk-clock{gap:8px 14px}.disk-intro{font-size:14px}.disk-seek-algorithms{grid-template-columns:repeat(2,minmax(0,1fr))}}
</style>
