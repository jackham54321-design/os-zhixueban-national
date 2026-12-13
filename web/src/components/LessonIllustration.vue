<script setup lang="ts">
import { useId } from "vue";
defineProps<{ slug: string }>();
const arrowId = useId() + "-lab-arrow-";
</script>

<template>
  <svg viewBox="0 0 108 85" fill="none" aria-hidden="true" color="#485279">
    <defs>
      <marker :id="arrowId + slug" markerUnits="userSpaceOnUse" markerWidth="13" markerHeight="14"
        refX="11" refY="7" orient="auto">
        <path d="M1 1 11 7 1 13Z" fill="currentColor" stroke="currentColor" stroke-linejoin="round"/>
      </marker>
    </defs>
    <g v-if="slug === 'process-states'" stroke="currentColor" stroke-width="2.6">
      <!-- Each tip stops 19 units from its target centre, clear of the 14-unit radius. -->
      <g :marker-end="'url(#' + arrowId + slug + ')'">
        <path d="M18 65 42.6 32.2"/>
        <path d="M54 17 78.6 49.8"/>
        <path d="M90 65H37"/>
      </g>
      <circle cx="54" cy="17" r="14" fill="var(--cpu-b)"/>
      <circle cx="18" cy="65" r="14" fill="var(--cpu-a)"/>
      <circle cx="90" cy="65" r="14" fill="var(--cpu-c)"/>
    </g>
    <g v-else stroke="currentColor" stroke-width="2.4" stroke-linejoin="round">
      <path d="M35 43.5H52L68 26.5" :marker-end="'url(#' + arrowId + slug + ')'"/>
      <path d="M9 10h26v64H9zM73 3h26v78H73z" fill="#fff"/>
      <path d="M9 33h26v21H9z" fill="var(--cpu-a)"/><path d="M73 18h26v17H73z" fill="var(--cpu-b)"/>
      <path d="M73 50h26m-26 15h26" />
    </g>
  </svg>
</template>
