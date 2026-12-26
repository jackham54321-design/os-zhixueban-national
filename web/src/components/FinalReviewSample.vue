<script setup lang="ts">
import FinalReviewProblem from "./FinalReviewProblem.vue";

defineProps<{ accessToken: string }>();
</script>

<template>
  <FinalReviewProblem :access-token="accessToken" fixed-slug="pipeline" />
</template>
