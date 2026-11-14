<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { learningDemos, schedule } from "../learningDemos";
import SystemIllustration from "./SystemIllustration.vue";
const preemptive = ref(false);
const trace = computed(() => schedule([{ id: "A", arrival: 0, duration: 7 }, { id: "B", arrival: 2, duration: 4 }, { id: "C", arrival: 4, duration: 1 }], preemptive.value));
onMounted(() => { document.title = "操作系统，可以亲手学懂。 · 操作系统课程智能体"; });
</script>

<template>
  <main class="cplus-home" aria-labelledby="public-title">
    <section class="cplus-hero">
      <div class="cplus-hero-copy"><h1 id="public-title">别只背概念。<br><em>把系统玩明白！</em></h1><p>让进程排个队，给内存搬个家。</p><div class="cplus-hero-actions"><RouterLink to="/try/cpu-scheduling" class="learning-link learning-link-primary">亲手试一次CPU调度 ↗</RouterLink><RouterLink to="/learn" class="text-action">进入学习台 →</RouterLink></div></div>
      <SystemIllustration />
    </section>
    <nav class="cplus-experience-links" aria-label="免登录体验">
      <RouterLink v-for="demo in learningDemos" :key="demo.slug" :to="`/try/${demo.slug}`">{{ demo.topic }} <span aria-hidden="true">↗</span></RouterLink>
    </nav>
    <section class="cplus-home-experiment" aria-labelledby="home-experiment-title">
      <h2 id="home-experiment-title">短任务来了。<br><em>现在，要换人吗？</em></h2>
      <div class="cplus-live-demo"><div class="cplus-demo-settings"><span>选择调度规则</span><div class="cplus-segmented"><button type="button" :aria-pressed="!preemptive" @click="preemptive = false">SJF · 不抢占</button><button type="button" :aria-pressed="preemptive" @click="preemptive = true">SRTF · 可抢占</button></div><p>A(0,7) · B(2,4) · C(4,1)</p><p>到达时间、CPU需求；单CPU，无I/O，忽略切换开销。</p></div>
        <div class="cplus-demo-result" tabindex="0" role="region" aria-label="调度时间线，窄屏可横向滚动"><span class="table-scroll-hint">时间线可左右滚动 ↔</span><div class="cplus-gantt" role="img" :aria-label="trace.map(segment => `${segment.id}从${segment.start}到${segment.end}`).join('；')"><div v-for="(segment, index) in trace" :key="index" :class="`job-${segment.id}`" :style="{ flex: segment.end - segment.start }"><strong>{{ segment.id }}</strong><span>{{ segment.start }}–{{ segment.end }}</span></div></div><p aria-live="polite"><strong>2时刻：</strong>{{ preemptive ? 'A还剩5，B只需4，CPU切换到B。' : 'A已经开始，先完成；B在就绪队列等待。' }}</p><RouterLink to="/try/cpu-scheduling">打开完整实验，自己预测一次 →</RouterLink></div>
      </div>
    </section>
    <section class="cplus-demo-directory" aria-labelledby="public-demos-title"><h2 id="public-demos-title">挑一个难点，直接试试。</h2><div class="route-list public-demos">
      <RouterLink v-for="(demo, index) in learningDemos" :key="demo.slug" :to="`/try/${demo.slug}`" class="route-card route-card-link">
        <span class="route-index">{{ String(index + 1).padStart(2, '0') }}</span>
        <div><p class="route-kicker">{{ demo.topic }} · 约 {{ demo.minutes }} 分钟</p><h2>{{ demo.title }}</h2><p>{{ demo.takeaway }}</p></div>
        <span class="route-card-arrow" aria-hidden="true">动手试试 →</span>
      </RouterLink>
    </div></section>
    <section class="cplus-method"><div><h2>读懂，<br><em>再自己做对。</em></h2><RouterLink to="/learn" class="learning-link learning-link-primary">开始完整学习 ↗</RouterLink></div><ol><li><span>01</span><h3>读懂判断依据</h3></li><li><span>02</span><h3>改变条件，看见过程</h3></li><li><span>03</span><h3>留一道新题给自己</h3></li></ol></section>
  </main>
</template>
