<script setup lang="ts">
import { computed, inject, ref, watch } from "vue";
import type { UnitVisualSpec } from "../a2/a2Schema";
import { motionEnabledKey } from "../uiPreferences";

const props = defineProps<{ visual: UnitVisualSpec }>();
const motion = inject(motionEnabledKey, ref(true));
const index = ref(0);
const frames = computed(() => props.visual.kind === "stepper" ? props.visual.steps : props.visual.actions);
const current = computed(() => frames.value[index.value]);
const boxes = computed(() => "boxes" in current.value ? current.value.boxes : current.value.items);
watch(() => props.visual, () => { index.value = 0; });
</script>

<template>
  <figure class="concept" :class="{ motion }" :data-concept="visual.kind">
    <figcaption>{{ visual.caption }}</figcaption>
    <div class="pair selectors" role="group" :aria-label="visual.kind === 'stepper' ? '选择步骤' : '选择对比操作'">
      <button v-for="(frame, i) in frames" :key="i" type="button"
        :aria-current="visual.kind === 'stepper' && index === i ? 'step' : undefined"
        :aria-pressed="visual.kind === 'compare' ? index === i : undefined"
        @click="index = i">{{ frame.label }}</button>
    </div>
    <div class="pair">
      <div v-for="(box, i) in boxes" :key="i" class="panel" :class="{ highlight: box.active }">
        <strong>{{ box.title }}</strong>
        <span>{{ box.value }}</span>
      </div>
    </div>
    <div v-if="visual.kind === 'stepper'" class="controls">
      <button type="button" class="primary" :disabled="index === frames.length - 1" @click="index++">下一步</button>
      <button type="button" @click="index = 0">重置</button>
    </div>
    <div class="reading" role="status" aria-live="polite" aria-atomic="true">{{ current.status }}</div>
  </figure>
</template>

<style scoped>
.concept {
  box-sizing:border-box; min-width:0; max-width:100%; margin:20px 0; padding:clamp(14px,3vw,26px); border:1px solid #dfe3f0; border-radius:18px;
  background:#fff; color:#1e233b; font-size:clamp(15px,2vw,17px); line-height:1.55;
  text-align:center; overflow-wrap:anywhere;
}
figcaption { font-size:1.12em; font-weight:700; margin-bottom:16px; text-wrap:balance }
.pair,.controls { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:8px }
.selectors { margin-bottom:14px }
.panel {
  min-width:0; padding:12px 8px; border:1px solid #bdc6eb; border-radius:12px;
  align-content:center; font-variant-numeric:tabular-nums;
}
.panel:only-child,.selectors button:only-child { grid-column:1/-1 }
.panel strong { display:block; color:#2845ce; margin-bottom:4px }
.highlight { background:#e6ebfe; border-color:#2845ce; box-shadow:inset 0 0 0 1px #2845ce }
.controls,.reading { margin-top:14px }
.concept button {
  min-width:0; min-height:44px; padding:8px 12px; font:inherit; font-weight:600;
  color:#1e233b; background:white; border:1px solid #b2bfe9; border-radius:10px;
  cursor:pointer; white-space:normal; overflow-wrap:anywhere;
}
.concept button:hover:enabled { border-color:#2845ce; box-shadow:0 2px 0 #b2bfe9 }
.concept button:is(.primary,[aria-current],[aria-pressed=true]) { background:#2845ce; color:white; border-color:#2845ce }
.concept button:disabled { opacity:1; cursor:default; color:#555d75; background:#f1f2f8; border-color:#d5d8eb }
@media (prefers-reduced-motion:no-preference) {
  .motion .panel { transition:background-color .2s, border-color .2s, box-shadow .2s }
}
@media (max-width:540px) { .pair { grid-template-columns:minmax(0,1fr) } }
</style>
