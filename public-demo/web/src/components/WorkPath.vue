<script setup lang="ts">
defineProps<{stage:0|1|2|3}>();
const labels=["核题","找原因","自己算","再验证"];
</script>
<template>
  <ol aria-label="本次练习" class="work-path">
    <li v-for="(label,i) in labels" :key="label" :aria-current="stage===i?'step':undefined">{{label}}</li>
  </ol>
</template>
<style scoped>
.work-path{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));margin:0 0 12px;padding:0;list-style:none;gap:4px}
.work-path li{padding:5px 0;font:500 12px/1.5 var(--ui-font);color:#545775;text-align:center;border-radius:8px;background:#fff}
.work-path [aria-current]{font-weight:700;color:#1b2252;background:#ddf57b;box-shadow:inset 0 -2px #8eab2d}
</style>
