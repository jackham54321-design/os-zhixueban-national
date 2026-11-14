<script setup lang="ts">
import { RouterLink } from "vue-router";
withDefaults(defineProps<{ hasSession: boolean; motionEnabled?: boolean; workspaceLabel?: string }>(), { motionEnabled: true, workspaceLabel: "我的学习" });
defineEmits<{ toggleMotion: [] }>();
</script>

<template>
  <a class="fusion-skip-link" href="#system-content">跳到主要内容</a>
  <header class="fusion-masthead">
    <RouterLink class="fusion-brand" :to="hasSession ? '/learn' : '/'" aria-label="操作系统课程智能体首页">
      <span class="fusion-brand-mark">OS<span>·</span></span>
      <span class="fusion-brand-name">操作系统</span>
    </RouterLink>
    <nav class="masthead-nav" aria-label="主导航">
      <RouterLink to="/welcome">展示首页</RouterLink>
      <RouterLink to="/learn">{{ hasSession ? workspaceLabel : '进入课程' }}</RouterLink>
      <button type="button" class="motion-control" :aria-pressed="motionEnabled" @click="$emit('toggleMotion')">动效{{ motionEnabled ? '开' : '关' }}</button>
    </nav>
  </header>
</template>
