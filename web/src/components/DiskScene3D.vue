<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, shallowRef, watch } from "vue";
import copy from "../data/disk3dCopy.json";
import type { createDiskRenderer, DiskRecordMarker, DiskSceneState, DiskShot } from "../visuals/diskScene3d";

const props = withDefaults(defineProps<{ state: DiskSceneState; active?: boolean; motion?: boolean; shot?: DiskShot }>(), {
  active: true, motion: true, shot: "wide",
});
const emit = defineEmits<{ unavailable: [] }>();
const viewport = ref<HTMLElement | null>(null);
const canvas = ref<HTMLCanvasElement | null>(null);
const ready = ref(false), topView = ref(false), magnification = ref(1), dragging = ref(false);
const recordMarkers = shallowRef<DiskRecordMarker[]>([]);
let viewer: ReturnType<typeof createDiskRenderer> | undefined;
let sizeObserver: ResizeObserver | undefined, intersection: IntersectionObserver | undefined;
let mounted = false, inView = false, loading = false, failed = false;
let frame: number | undefined;
let loadTimeout: number | undefined;
let reducedMotion: MediaQueryList | undefined;
let resumeCamera = true;
let displayedTrack: number | undefined;
let seek: { from: number; to: number; start: number } | undefined;
let pointer: { id: number; x: number; y: number; touch: boolean; horizontal: boolean } | undefined;

function visible() {
  return mounted && !failed && props.active && inView && !document.hidden
    && !!viewport.value?.clientWidth && !!viewport.value?.clientHeight;
}

function cancelFrame() {
  if (frame !== undefined) cancelAnimationFrame(frame);
  frame = undefined;
  seek = undefined;
  displayedTrack = undefined;
  resumeCamera = true;
}

function clearLoadTimeout() {
  window.clearTimeout(loadTimeout);
  loadTimeout = undefined;
}

function unavailable() {
  if (!mounted || failed) return;
  failed = true;
  clearLoadTimeout();
  cancelFrame();
  viewer?.dispose();
  viewer = undefined;
  emit("unavailable");
}

async function loadViewer() {
  if (loading) return;
  loading = true;
  loadTimeout = window.setTimeout(unavailable, 15_000);
  try {
    const { createDiskRenderer } = await import("../visuals/diskScene3d");
    if (!visible() || !canvas.value) return;
    viewer = createDiskRenderer(canvas.value);
    invalidate();
  } catch {
    if (mounted) unavailable();
  } finally {
    clearLoadTimeout();
    loading = false;
  }
}

// This finite presentation tween moves only the actuator. The algorithm's
// destination, distance, step and rotation remain owned by the course.
function seekPosition(now: number) {
  const target = props.state.selectedTrack;
  if (!props.motion || reducedMotion?.matches || displayedTrack === undefined) {
    seek = undefined;
    displayedTrack = target;
    return target;
  }
  if (seek?.to !== target && displayedTrack !== target) seek = { from: displayedTrack, to: target, start: now };
  if (seek?.to !== target) seek = undefined;
  if (!seek) return target;
  const t = Math.min(1, Math.max(0, (now - seek.start) / 600));
  const eased = t * t * (3 - 2 * t);
  displayedTrack = seek.from + (target - seek.from) * eased;
  if (t === 1) { displayedTrack = target; seek = undefined; }
  return displayedTrack;
}

function invalidate() {
  if (!visible()) { cancelFrame(); return; }
  if (!viewer) { void loadViewer(); return; }
  if (frame !== undefined) return;
  frame = requestAnimationFrame(now => {
    frame = undefined;
    if (!visible() || !viewer || !viewport.value) return;
    try {
      // Course angles are explicit samples, including in reduced-motion mode.
      // Never extrapolate them or start a scene clock of our own.
      if (props.state.mode === "seek") viewer.update(props.state, seekPosition(now));
      else {
        seek = undefined;
        displayedTrack = undefined;
        viewer.update(props.state);
      }
      const moving = viewer.advanceShot(props.shot, now, props.motion && !reducedMotion?.matches && !resumeCamera);
      resumeCamera = false;
      recordMarkers.value = viewer.draw(viewport.value.clientWidth, viewport.value.clientHeight);
      ready.value = true;
      if (seek || moving) invalidate();
    } catch { unavailable(); }
  });
}

function orbit(dx: number, dy: number) {
  if (!viewer) return;
  viewer.orbit(dx, dy);
  topView.value = false;
  invalidate();
}

function setZoom(value: number) {
  magnification.value = Math.max(0.8, Math.min(1.6, Math.round(value * 10) / 10));
  viewer?.setZoom(magnification.value);
  invalidate();
}

function resetView() {
  topView.value = false;
  viewer?.setTop(false);
  setZoom(1);
}

function toggleTop() {
  topView.value = !topView.value;
  viewer?.setTop(topView.value);
  invalidate();
}

function releasePointer() {
  const current = pointer;
  pointer = undefined;
  dragging.value = false;
  if (current && canvas.value?.hasPointerCapture?.(current.id)) canvas.value.releasePointerCapture(current.id);
}

function startDrag(event: PointerEvent) {
  if (!ready.value || !event.isPrimary || event.button !== 0 || pointer) return;
  pointer = { id: event.pointerId, x: event.clientX, y: event.clientY, touch: event.pointerType === "touch", horizontal: false };
  if (!pointer.touch) {
    canvas.value?.setPointerCapture(event.pointerId);
    dragging.value = true;
  }
}

function moveDrag(event: PointerEvent) {
  if (!pointer || event.pointerId !== pointer.id) return;
  const dx = event.clientX - pointer.x, dy = event.clientY - pointer.y;
  if (pointer.touch && !pointer.horizontal) {
    if (Math.max(Math.abs(dx), Math.abs(dy)) < 6) return;
    if (Math.abs(dy) > Math.abs(dx)) { releasePointer(); return; }
    pointer.horizontal = true;
    canvas.value?.setPointerCapture(event.pointerId);
    dragging.value = true;
  }
  pointer.x = event.clientX;
  pointer.y = event.clientY;
  orbit(dx, pointer.touch ? 0 : dy);
}

function endDrag(event: PointerEvent) {
  if (pointer?.id === event.pointerId) releasePointer();
}

function keyControl(event: KeyboardEvent) {
  if (!ready.value) return;
  switch (event.key) {
    case "ArrowLeft": orbit(-20, 0); break;
    case "ArrowRight": orbit(20, 0); break;
    case "ArrowUp": orbit(0, 15); break;
    case "ArrowDown": orbit(0, -15); break;
    case "+": case "=": setZoom(magnification.value + 0.2); break;
    case "-": setZoom(magnification.value - 0.2); break;
    case "Home": resetView(); break;
    default: return;
  }
  event.preventDefault();
}

function visibilityChanged() {
  if (!visible()) releasePointer();
  invalidate();
}

function measureVisibility() {
  const box = viewport.value?.getBoundingClientRect();
  inView = !!box && box.right > 0 && box.bottom > 0 && box.left < window.innerWidth && box.top < window.innerHeight;
  visibilityChanged();
}

watch(() => props.state, invalidate, { deep: true });
watch(() => props.active, visibilityChanged);
watch(() => props.motion, invalidate);
watch(() => props.shot, () => {
  magnification.value = 1;
  topView.value = false;
  invalidate();
});
onMounted(() => {
  mounted = true;
  if (!viewport.value) return;
  reducedMotion = window.matchMedia?.("(prefers-reduced-motion: reduce)");
  reducedMotion?.addEventListener?.("change", invalidate);
  document.addEventListener("visibilitychange", visibilityChanged);
  if (typeof ResizeObserver === "function") {
    sizeObserver = new ResizeObserver(invalidate);
    sizeObserver.observe(viewport.value);
  } else window.addEventListener("resize", invalidate);
  if (typeof IntersectionObserver === "function") {
    intersection = new IntersectionObserver(entries => {
      inView = entries[entries.length - 1]?.isIntersecting ?? false;
      visibilityChanged();
    });
    intersection.observe(viewport.value);
  } else {
    window.addEventListener("scroll", measureVisibility, { capture: true, passive: true });
    window.addEventListener("resize", measureVisibility);
    measureVisibility();
  }
});
onBeforeUnmount(() => {
  mounted = false;
  clearLoadTimeout();
  cancelFrame();
  releasePointer();
  sizeObserver?.disconnect();
  intersection?.disconnect();
  reducedMotion?.removeEventListener?.("change", invalidate);
  document.removeEventListener("visibilitychange", visibilityChanged);
  window.removeEventListener("resize", invalidate);
  window.removeEventListener("scroll", measureVisibility, true);
  window.removeEventListener("resize", measureVisibility);
  viewer?.dispose();
  viewer = undefined;
});
</script>

<template>
  <div class="disk-instrument">
    <div ref="viewport" class="disk-viewport" :class="{ 'is-dragging': dragging }">
      <canvas ref="canvas" tabindex="0" role="img" aria-label="三维磁盘。可用方向键转动视角，Home 键复位。"
        @pointerdown="startDrag" @pointermove="moveDrag" @pointerup="endDrag" @pointercancel="endDrag"
        @lostpointercapture="endDrag" @keydown="keyControl" @webglcontextlost.prevent="unavailable" />
      <div v-if="recordMarkers.length" class="disk-records" role="list" aria-label="扇区中的记录">
        <span v-for="marker in recordMarkers" :key="marker.record" role="listitem"
          :class="{ 'at-head': marker.selected }" :style="{ left: marker.x + 'px', top: marker.y + 'px' }"
          :aria-label="'扇区' + (marker.sector + 1) + '，记录' + marker.record + (marker.selected ? '，当前在磁头下' : '')"
        >{{ marker.record }}</span>
      </div>
      <span v-if="!ready" class="disk-opening" role="status">{{ copy.loading }}</span>
    </div>
    <div class="disk-camera" role="group" aria-label="观察视角">
      <button type="button" :disabled="!ready" :aria-pressed="topView" @click="toggleTop">{{ copy.top_view }}</button>
      <button type="button" :disabled="!ready" @click="resetView">{{ copy.reset_view }}</button>
      <div class="disk-zoom">
        <button type="button" aria-label="缩小视图" title="缩小视图" :disabled="!ready || magnification <= 0.8"
          @click="setZoom(magnification - 0.2)">−</button>
        <button type="button" aria-label="放大视图" title="放大视图" :disabled="!ready || magnification >= 1.6"
          @click="setZoom(magnification + 0.2)">＋</button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.disk-instrument {
  overflow: hidden;
  border: 1px solid #b6bdd0;
  border-radius: 16px;
  background: #faf9f5;
}
.disk-viewport {
  position: relative;
  height: clamp(270px, 35vw, 390px);
  overflow: hidden;
  background-color: #f8f8f5;
  background-image: radial-gradient(circle, #727fa525 0.85px, transparent 1px),
    radial-gradient(ellipse at 52% 43%, #fffefa 12%, #f3f4f8 91%);
  background-size: 21px 21px, 100% 100%;
  isolation: isolate;
}
.disk-viewport canvas {
  position: absolute;
  inset: 0;
  display: block;
  width: 100%;
  height: 100%;
  touch-action: pan-y pinch-zoom;
  cursor: grab;
}
.disk-viewport.is-dragging canvas { cursor: grabbing; }
.disk-viewport canvas:focus-visible { outline: 3px solid #5551a9; outline-offset: -4px; }
.disk-records { position: absolute; inset: 0; pointer-events: none; }
.disk-records span {
  position: absolute;
  display: grid;
  place-items: center;
  width: 24px;
  height: 24px;
  transform: translate(-50%, -50%);
  border: 1px solid #687599;
  border-radius: 50%;
  background: #f6f7ffed;
  color: #2c3659;
  font: 700 15px/1 var(--ui-font, sans-serif);
}
.disk-records .at-head { border-color: #424969; background: #ddf86b; color: #293554; }
.disk-opening {
  position: absolute;
  inset: 0;
  display: grid;
  place-content: center;
  pointer-events: none;
  color: #47516b;
  font-size: 14px;
}
.disk-camera {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 4px 8px;
  border-top: 1px solid #cbd0df;
  background: #f7f7f9;
}
.disk-camera button {
  display: inline-grid;
  place-content: center;
  min-width: 44px;
  min-height: 44px;
  padding: 3px 10px;
  border: 1px solid transparent;
  border-radius: 8px;
  background: transparent;
  color: #384564;
  font: 600 13px/1.3 var(--ui-font, sans-serif);
  cursor: pointer;
}
.disk-camera button:enabled:hover, .disk-camera button[aria-pressed=true] {
  border-color: #d2cfdf; background: #eae8f7; color: #37316d;
}
.disk-camera button:focus-visible { outline: 2px solid #5551a9; outline-offset: -2px; }
.disk-camera button:disabled { opacity: .45; cursor: default; }
.disk-zoom { display: flex; margin-inline-start: auto; }
.disk-zoom button { font-size: 19px; font-weight: 500; }
@media (max-width: 480px) {
  .disk-viewport { height: clamp(230px, 72vw, 305px); }
  .disk-records span { width: 21px; height: 21px; font-size: 13px; }
  .disk-camera { padding: 2px 4px; gap: 0; }
}
</style>
