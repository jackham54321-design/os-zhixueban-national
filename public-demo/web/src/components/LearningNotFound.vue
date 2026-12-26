<script setup lang="ts">
defineOptions({ inheritAttrs: false });
</script>

<template>
  <section class="learning-page" aria-labelledby="missing-page-title">
    <header v-if="$route.name !== 'not-found'" class="learning-page-heading">
      <div>
        <h2 id="missing-page-title">公开版未开放考试题库</h2>
        <p>从初学路线进入分页、磁盘调度和处理机调度三节示例课，或请助教检查你的推演步骤。</p>
      </div>
    </header>
    <header v-else class="learning-page-heading"><div><p class="eyebrow">继续学习</p><h2 id="missing-page-title">这个页面没有找到</h2><p>地址可能不完整，或页面已经调整。可以从学习首页重新选择课程。</p></div></header>
    <RouterLink class="learning-link" to="/learn">返回学习首页 →</RouterLink>
  </section>
</template>
