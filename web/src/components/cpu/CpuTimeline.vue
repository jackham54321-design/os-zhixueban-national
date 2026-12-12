<script setup lang="ts">
import { computed, ref, watch } from "vue";
import type { Segment } from "../../learningDemos";
import type { CpuMode } from "../../scheduleLens";

const props = defineProps<{
  tracks: { mode: string; trace: Segment[] }[];
  mode?: CpuMode;
  focusJob?: string;
  end: number;
  time?: number;
  sweepMs?: number;
  markers?: number[];
  compare?: boolean;
}>();
const emit = defineEmits<{ seek: [number] }>();
const needle = ref<SVGSVGElement>();
// Only the needle interpolates. The CPU switches on an integer clock tick.
watch(() => [props.time, props.sweepMs, props.end], (_, __, onCleanup) => {
  if (!props.sweepMs || props.time === undefined || props.time >= props.end || !needle.value?.animate) return;
  const animation = needle.value.animate([
    { transform: "translateX(0)" }, { transform: "translateX(" + (100 / props.end) + "%)" }
  ], { duration: props.sweepMs, fill: "forwards" });
  onCleanup(() => animation.cancel());
}, { flush: "post" });
const tickLabels = computed(() => [...new Set([0, props.end, ...(props.markers ?? []),
  ...props.tracks.flatMap(row => row.trace.flatMap(s => [s.start, s.end]))])].sort((a, b) => a - b));
function pct(n: number) { return 100 * n / props.end + "%"; }
function describe(row: { mode: string; trace: Segment[] }) {
  return row.mode + "，" + row.trace.map(s => s.id + " 从 " + s.start + " 到 " + s.end).join("，");
}
</script>

<template>
  <div class="cpu-gantt" :class="{ paired: compare, readonly: time === undefined }">
    <div v-for="row in tracks" :key="row.mode" class="cpu-gantt-row"
      :class="{ selected: mode === row.mode }">
      <span>{{ row.mode }}</span>
      <svg width="100%" height="37" role="img" :aria-label="describe(row)" class="cpu-track">
        <rect x="0" y="1" width="100%" height="35" rx="6" class="base" />
        <g v-for="seg in row.trace" :key="seg.start" :data-job="seg.id"
          :class="{ current: time !== undefined && seg.start <= time && time < seg.end,
            tracked: focusJob === seg.id, muted: focusJob && focusJob !== seg.id }">
          <rect :x="pct(seg.start)" y="1" :width="pct(seg.end-seg.start)" height="35" rx="6" />
          <text :x="pct((seg.start+seg.end)/2)" y="24">{{ seg.id }}</text>
        </g>
      </svg>
    </div>
    <div class="cpu-axis">
      <svg width="100%" height="25" aria-hidden="true">
        <g v-for="n in tickLabels" :key="n" :class="{ now:n===time }">
          <line :x1="pct(n)" y1="0" :x2="pct(n)" y2="4" />
          <text :x="pct(n)" y="20">{{ n }}</text>
        </g>
      </svg>
    </div>
    <div v-if="time !== undefined" class="cpu-head">
      <svg ref="needle" width="100%" height="100%" aria-hidden="true">
        <line :x1="pct(time)" y1="0" :x2="pct(time)" y2="100%" class="keyline" />
        <circle :cx="pct(time)" cy="0" r="4.5" />
      </svg>
      <input type="range" aria-label="拖动查看调度时刻" min="0" :max="end" step="1" :value="time"
        :aria-valuetext="'时刻 ' + time + '，共 ' + end + ' 个时间单位'"
        @input="emit('seek', Number(($event.target as HTMLInputElement).value))" />
    </div>
  </div>
</template>

<style scoped>
.cpu-gantt {
  --label-width: 57px;
  position: relative;
  padding-right: 9px;
  margin-top: 19px;
  display: grid;
  grid-template-columns: var(--label-width) minmax(0,1fr);
  grid-auto-rows: auto;
  font-family: var(--ui-font);
  font-variant-numeric: tabular-nums;
}
.cpu-gantt-row { grid-column: 1/-1; display: grid; grid-template-columns: var(--label-width) minmax(0,1fr); align-items: center; }
.cpu-gantt-row + .cpu-gantt-row { margin-top: 6px; }
.cpu-gantt-row > span { font-size: 14px; font-weight: 600; color: var(--muted); }
.cpu-gantt-row.selected > span { color: var(--accent); font-weight: 800; }
.cpu-gantt svg { overflow: visible; display: block; }
.cpu-track .base { fill: #f1f2f5; }
.cpu-track g rect { fill: var(--task); stroke: white; stroke-width: 2; }
.cpu-track g text { fill: var(--ink); font-size: 15px; font-weight: 730; text-anchor: middle; }
.selected .cpu-track .current rect, .cpu-track g.tracked rect { stroke: #273660; stroke-width: 1.8; }
.cpu-track g rect { transition: fill-opacity .25s, stroke .25s; }
.cpu-track g.muted rect { fill-opacity: .42; }
.cpu-track g.tracked text { font-weight: 830; }
.cpu-axis { grid-column: 2; margin-top: 4px; }
.cpu-axis line { stroke: #a2aabb; }
.cpu-axis text { fill: var(--muted); font-size: 12px; font-weight: 520; text-anchor: middle; }
.cpu-axis .now text { fill: var(--accent); font-weight: 790; }
.cpu-head { position: absolute; inset: -7px 9px 28px var(--label-width); min-height: 45px; }
.cpu-head svg { position: absolute; inset: 0; pointer-events: none; }
.cpu-head line { stroke: var(--accent); stroke-width: 2; }
.cpu-head svg { mask-image: repeating-linear-gradient(to bottom, black -8px 16px, transparent 17px 33px, black 34px 35px); }
.cpu-head circle { fill: var(--accent); stroke: white; stroke-width: 1; }
.cpu-gantt .cpu-head input[type=range] {
  appearance: none;
  cursor: ew-resize;
  position: absolute;
  inset: -5px auto 0 -10px;
  margin: 0;
  width: calc(100% + 20px);
  height: calc(100% + 9px);
  max-width: none;
  border: 0;
  padding: 0;
  background: transparent;
  box-shadow: none;
  touch-action: pan-y;
}
.cpu-head input::-webkit-slider-thumb { appearance: none; width: 20px; height: 30px; background: transparent; border: none; }
.cpu-head input::-moz-range-thumb { width: 20px; background: transparent; border: none; }
.cpu-head input::-moz-range-track { background: transparent; }
.cpu-head:focus-within .keyline { stroke-width: 3; }
.cpu-gantt .cpu-head input:focus-visible { outline: none; }
.cpu-gantt:focus-within { outline: 2px solid var(--accent); outline-offset: 5px; border-radius: 4px; }
.cpu-gantt.readonly { margin: 12px 0 8px; }
@container (max-width: 450px) {
  .cpu-gantt { --label-width: 44px; }
  .cpu-gantt.paired.readonly { --label-width: 50px; }
  .cpu-gantt-row > span, .cpu-track g text { font-size: 13px; }
  .cpu-gantt:not(.paired) .cpu-gantt-row:not(.selected) { display: none; }
}
</style>
