<script setup lang="ts">
import { useMotionMode } from "../motionStudio";
defineProps<{ working:boolean; small?:boolean }>();
const mode=useMotionMode();
</script>

<template>
  <svg class="assistant-chip" :class="{ small, working, animated:mode==='immersive' }"
    aria-hidden="true" viewBox="0 0 48 48" fill="none" stroke="#29273c" stroke-width="2.1" stroke-linecap="round">
    <g class="shell">
      <path d="M14 7V3m10 4V3m10 4V3M14 41v4m10-4v4m10-4v4M7 14H3m4 10H3m4 10H3m38-20h4m-4 10h4m-4 10h4"/>
      <rect x="8" y="9" width="34" height="34" rx="10" fill="#393753"/>
      <rect x="6" y="6" width="34" height="34" rx="10" :fill="working?'#c4baff':'#d9f45c'"/>
      <path d="M11 16q0-6 6-6h11" stroke="#fff" opacity=".66"/>
      <g v-if="!working">
        <g class="eyes" stroke-width="4"><path d="M17 19v3m12-3v3"/></g>
        <path d="M18 28q5 5 10 0"/>
      </g>
      <g v-else fill="#282639" stroke="none">
        <circle v-for="i in 3" :key="i" :cx="7+8*i" cy="23" r="2.5" :style="{animationDelay:i*.12+'s'}"/>
      </g>
    </g>
  </svg>
</template>

<style scoped>
.assistant-chip { display:block; flex:none; width:38px; height:38px; }
.assistant-chip.small { width:20px; height:20px; stroke-width:2.7; }
.shell { transform-origin:center; transform:rotate(-6deg); }
.eyes { transform-origin:23px 20px; }
@media (prefers-reduced-motion:no-preference) {
  .animated:not(.small) .eyes { animation:blink 5.2s linear infinite; }
  .animated.working .shell { animation:listen 1.45s ease-in-out infinite alternate; }
  .animated.working circle { animation:reason .92s ease-in-out infinite; }
  button:hover .animated.small:not(.working) .shell { animation:hello .46s ease-out; }
  @keyframes blink { 0%,91%,96%,100%{transform:scaleY(1)}94%{transform:scaleY(.14)} }
  @keyframes reason { 0%,65%,100%{transform:none}32%{transform:translateY(-5px)} }
  @keyframes listen { to{transform:rotate(6deg)} }
  @keyframes hello { 50%{transform:rotate(9deg) translateY(-2px)} }
}
</style>
