<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { schedulingCases } from "../learningDemos";
import CpuExperiment from "./cpu/CpuExperiment.vue";
defineProps<{ compact?: boolean; lesson?: boolean }>();
defineEmits<{ inspect: [question:string] }>();
const mode = ref<"SJF" | "SRTF">("SRTF");
const position = ref(0);
const schedules = {
  SJF: [
    { task: "A", start: 0, end: 7, reason: "0 时仅 A 已到达。非抢占 SJF 不会在 B、C 到达时撤下 A。" },
    { task: "C", start: 7, end: 8, reason: "7 时从已就绪的 B（4）与 C（1）中选择 C。" },
    { task: "B", start: 8, end: 12, reason: "C 完成后，B 执行剩余的全部 4 个时间单位。" }
  ],
  SRTF: [
    { task: "A", start: 0, end: 2, reason: "0 时只有 A 就绪；它先执行 2 个时间单位，尚余 5。" },
    { task: "B", start: 2, end: 4, reason: "2 时 B 到达，需求 4 小于 A 剩余 5，抢占 A。" },
    { task: "C", start: 4, end: 5, reason: "4 时 C 到达，需求 1 小于 B 剩余 2，抢占 B。" },
    { task: "B", start: 5, end: 7, reason: "C 完成，B 剩余 2 比 A 剩余 5 更短，B 继续。" },
    { task: "A", start: 7, end: 12, reason: "B 完成，A 执行最后 5 个时间单位。" }
  ]
};
const trace = computed(() => schedules[mode.value]);
const step = computed(() => trace.value[position.value]!);
watch(mode, () => { position.value = 0; });
</script>

<template>
  <CpuExperiment v-if="lesson" :jobs="schedulingCases[0]!.jobs" :probe="0" initial-mode="SRTF" lesson @inspect="$emit('inspect',$event)">
    <template #step="{mode: algorithm, index}">第 {{ index+1 }} 段　{{ schedules[algorithm][index]?.reason }}</template>
  </CpuExperiment>
  <section v-else class="scheduling-trace" :class="{ 'trace-compact': compact }" aria-label="CPU 调度时间线实验">
    <header><span class="eyebrow">可交互推演 / 固定负载</span><strong>A (0,7) · B (2,4) · C (4,1)</strong></header>
    <p class="trace-definition">括号依次为到达时刻、CPU 需求；忽略切换开销。</p>
    <div class="trace-modes" aria-label="选择调度算法">
      <button v-for="algorithm in (['SJF', 'SRTF'] as const)" :key="algorithm" type="button" :aria-pressed="mode === algorithm" @click="mode = algorithm">{{ algorithm === 'SJF' ? 'SJF · 不抢占' : 'SRTF · 可抢占' }}</button>
    </div>
    <div class="trace-lane" :aria-label="`${mode}完整执行顺序`">
      <div v-for="(segment, index) in trace" :key="`${mode}-${index}`" :style="{ flex: `${segment.end - segment.start} 1 0%` }" class="trace-segment" :class="[`task-${segment.task}`, { active: position === index }]" :aria-label="`${segment.task}，${segment.start}至${segment.end}`"><strong>{{ segment.task }}</strong><small>{{ segment.start }}–{{ segment.end }}</small></div>
    </div>
    <div class="trace-step-picker" aria-label="选择推演步骤"><button v-for="(segment, index) in trace" :key="`${mode}-step-${index}`" type="button" :aria-pressed="position === index" :aria-label="`步骤${index + 1}：${segment.task}，${segment.start}至${segment.end}`" @click="position = index">{{ index + 1 }}</button></div>
    <p class="trace-reason" aria-live="polite"><b>{{ String(position + 1).padStart(2, '0') }} / {{ trace.length }}</b>{{ step.reason }}</p>
    <div class="trace-controls"><button type="button" :disabled="position === 0" @click="position--">← 上一步</button><button type="button" :disabled="position === trace.length - 1" @click="position++">下一步 →</button><span>点击步骤，查看每次选择的依据</span></div>
  </section>
</template>
