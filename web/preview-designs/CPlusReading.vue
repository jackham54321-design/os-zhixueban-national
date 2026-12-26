<script setup lang="ts">
import {ref} from 'vue';
const props=defineProps<{motion:boolean;focused:boolean}>();
const emit=defineEmits<{focus:[];complete:[]}>();
const size=ref(18),preemptive=ref(false);
function section(id:string){document.getElementById(id)?.scrollIntoView({behavior:props.motion?'smooth':'instant'})}
</script>
<template>
 <header class="cp-page-heading cp-lesson-heading"><a href="#/cplus/desk" class="cp-breadcrumb">学习路线 / CPU调度</a><span class="cp-lesson-number">03<span>机制笔记</span></span><h1 id="cp-title" tabindex="-1">短任务来了，<br/>要不要换人？</h1><div class="cp-reading-meta"><span>约8分钟</span><span>看懂后，能判断何时抢占</span></div></header>
 <div class="cp-reading-tools"><nav aria-label="课内导航"><button @click="section('cp-mechanism')">理解机制</button><button @click="section('cp-example')">看个例题</button><a href="#/cplus/quiz">独立作答 ↗</a></nav><div><button @click="emit('focus')" :aria-pressed="focused">{{focused?'退出专注':'专注阅读'}}</button><button aria-label="缩小正文字号" :disabled="size<=16" @click="size--">A−</button><button aria-label="放大正文字号" :disabled="size>=23" @click="size++">A＋</button></div></div>
 <div class="cp-reading-grid"><article class="cp-prose" :style="{'--read-size':size+'px'}"><section id="cp-mechanism"><span class="cp-section-index">01 / 理解机制</span><h2>先问“能不能换”，<br/>再问“换成谁”。</h2><p>长任务已经开始，短任务刚刚到达。短任务能否立刻得到CPU，取决于调度规则是否允许<strong>抢占</strong>。</p><p><strong>SJF（短作业优先）</strong>采用非抢占方式。选中任务后，先执行完这段CPU工作；CPU空闲时，才从已经到达的候选中选择需求最短的任务。</p><p><strong>SRTF（最短剩余时间优先）</strong>允许抢占。新任务到达等调度时机，比较的是<strong>剩余需求</strong>，而不是最初的总需求。</p><blockquote>谁能参与、比较什么、何时比较。<br/>三个问题一起想，算法就不会串台。</blockquote>
  <figure class="cp-reading-figure"><figcaption><span>2时刻：A剩余5，B需要4</span></figcaption><div class="segmented"><button :aria-pressed="!preemptive" @click="preemptive=false">SJF</button><button :aria-pressed="preemptive" @click="preemptive=true">SRTF</button></div><div class="cp-decision"><div :class="{chosen:!preemptive}"><span>当前任务</span><b>A</b><small>还剩5</small></div><strong aria-hidden="true">{{preemptive?'→':'←'}}</strong><div :class="{chosen:preemptive}"><span>新到达</span><b>B</b><small>需要4</small></div></div><p aria-live="polite">{{preemptive?'4小于5，SRTF切换到B。':'A已经开始，SJF让它先完成。'}}</p></figure>
  <details class="cp-prerequisite"><summary>前置补充：什么是“抢占”？ <b>＋</b></summary><p>暂时让正在运行的任务让出CPU，把它放回就绪队列，再让另一个任务运行。原任务不会被删除，已完成的工作也不会消失。</p></details>
 </section><section id="cp-example"><span class="cp-section-index">02 / 看个例题</span><h2>在2时刻，重新看一眼。</h2><p>A在0时刻到达，需要7个时间单位；B在2时刻到达，需要4个时间单位。忽略切换开销，A在0–2已经执行2，还剩<strong>7−2=5</strong>。</p><div class="cp-equation"><span>A的剩余需求<b>5</b></span><i>＞</i><span>B的需求<b>4</b></span></div><p>采用SRTF时，B可以抢占；采用SJF时，A先完成。<strong>同一组任务，只改变规则，时间线就会不同。</strong></p></section><section class="cp-reading-next"><button class="primary" @click="emit('complete')">读完了，进入推演 ↗</button></section></article>
</div>
</template>
