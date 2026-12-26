<script setup lang="ts">
withDefaults(defineProps<{ variant?: "cpu" | "memory" | "process"; mini?: boolean }>(), { variant: "cpu", mini: false });
</script>

<template>
  <span class="course-character" :class="[`character-${variant}`, { 'character-mini': mini }]" aria-hidden="true">
    <span class="character-spark">✳</span>
    <span class="character-orbit"></span>
    <span class="character-body">
      <span class="character-eyes"><i></i><i></i></span>
      <span v-if="variant === 'memory'" class="character-cells"><i v-for="cell in 6" :key="cell"></i></span>
      <strong v-else>{{ variant === 'cpu' ? 'CPU' : 'A' }}</strong>
      <span class="character-smile"></span>
    </span>
    <span class="character-chip"></span>
  </span>
</template>

<style scoped>
.course-character { --character-color: var(--lime); position: relative; display: block; flex: none; width: 156px; height: 148px; isolation: isolate; pointer-events: none; font-size: 32px; }
.character-body { position: absolute; inset: 14% 15% 10% 13%; display: flex; align-items: center; justify-content: center; flex-direction: column; gap: .22em; border: 2px solid var(--ink); border-radius: 23%; color: var(--ink); background: var(--character-color); box-shadow: 5px 6px 0 var(--ink); transform: rotate(-8deg); }
.character-body strong { font: 850 1em/1 var(--ui-font); letter-spacing: -.06em; white-space: nowrap; }
.character-eyes { display: flex; gap: .62em; }
.character-eyes i { width: .22em; height: .38em; border-radius: 50%; background: var(--ink); }
.character-smile { width: .53em; height: .25em; border: 2px solid var(--ink); border-top: 0; border-radius: 0 0 20px 20px; }
.character-orbit { position: absolute; inset: 34% -3% 16% -3%; z-index: -1; background: var(--lavender); border-radius: 50%; transform: rotate(-25deg); }
.character-spark { position: absolute; top: 0; right: 0; color: var(--accent); font-size: 34px; line-height: 1; }
.character-chip { position: absolute; width: 20%; height: 20%; right: 0; bottom: 0; border: 2px solid var(--ink); border-radius: 25%; background: var(--coral); box-shadow: 2px 3px 0 var(--ink); transform: rotate(12deg); }
.character-memory { --character-color: var(--lavender); }
.character-process { --character-color: var(--coral); }
.character-cells { display: grid; grid-template-columns: repeat(3, .4em); gap: .12em; }
.character-cells i { height: .4em; background: var(--lime); border: 1px solid var(--ink); border-radius: 3px; }
.character-mini { width: 42px; height: 42px; }
.character-mini .character-body { inset: 8% 10% 10% 8%; gap: 4px; border-width: 1px; box-shadow: 2px 2px 0 var(--ink); border-radius: 10px; }
.character-mini .character-eyes { gap: 7px; }
.character-mini .character-eyes i { width: 3px; height: 5px; }
.character-mini .character-smile { width: 9px; height: 5px; border-width: 1px; }
.character-mini :is(strong, .character-orbit, .character-spark, .character-chip) { display: none; }
</style>
