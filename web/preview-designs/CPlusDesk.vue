<script setup lang="ts">
import {computed,ref} from 'vue';
import type {Attempt} from './Practice.vue';
import {chapters} from './content';
const props=defineProps<{read:boolean;attempts:Record<string,Attempt>}>();
const search=ref(''),route=ref('初学路线');
const checked=computed(()=>Object.values(props.attempts).filter(a=>a.checked).length);
const assisted=computed(()=>Object.values(props.attempts).filter(a=>a.checked&&(a.hints||a.reviewed)).length);
const filtered=computed(()=>chapters.filter(c=>c.join('').includes(search.value.trim())));
const nextAction=computed(()=>Object.values(props.attempts).some(a=>a.answer!==null&&!a.checked)?{href:'quiz',label:'继续未提交的作答',note:'你上次的选择已保留。'}:!props.read?{href:'read',label:'读懂这个机制',note:'先读一段，再亲手改变调度规则。'}:checked.value<3?{href:'quiz',label:'用新题检验理解',note:'阅读已完成，试着独立解释一次。'}:{href:'lab',label:'换个情境再推演',note:'这组作答已核验，换个条件继续探索。'});
const url=(p:string)=>'#/cplus/'+p;
</script>
<template>
 <header class="cp-page-heading"><h1 id="cp-title" tabindex="-1">今天想弄懂什么？</h1></header>
 <section class="cp-next-task"><div><span class="cp-task-label">现在先做这一件</span><h2>短任务来了，<br/>要不要换人？</h2><div class="cp-task-meta"><span>CPU调度</span><span>约8分钟</span></div><a class="primary" :href="url(nextAction.href)">{{nextAction.label}} ↗</a></div><div class="cp-task-toy" aria-hidden="true"><b>A<span>→</span>B</b><small>还剩5 &nbsp; 只需4</small></div></section>
 <div class="cp-facts"><span><b>{{read?'已读完':'未读完'}}</b> 这节机制说明</span><span><b>{{checked}} / 3</b> 题已核验</span><span><b>{{assisted}}</b> 题用过提示或解析</span><a :href="url('quiz')">查看作答 →</a></div>
 <section class="cp-directory"><header><div><h2>学习路线</h2></div><label><span class="sr-only">搜索章节</span><input v-model="search" placeholder="查找章节或关键词"/></label></header><div class="segmented"><button v-for="p in ['初学路线','期末复习','408考研']" :key="p" :aria-pressed="route===p" @click="route=p">{{p}}</button></div>
  <div class="cp-chapters"><details v-for="c in filtered" :key="c[0]" :class="{current:c[0]==='03'}"><summary><span>{{c[0]}}</span><h3>{{c[1]}}</h3><small v-if="c[0]==='03'">本次探索</small><b>＋</b></summary><div><p>{{c[2]}}</p><a v-if="['02','03','05'].includes(c[0])" :href="url(c[0]==='02'?'lab/process':c[0]==='03'?'read':'lab/memory')">进入机制体验 →</a></div></details><p v-if="!filtered.length" role="status" class="empty-message">没有匹配的章节，换个关键词试试。</p></div>
 </section>
 <details class="cp-review"><summary><span>↺</span><h2>该复习的知识点</h2><small>2个示例</small><b>＋</b></summary><div><a :href="url('lab/process')"><strong>就绪与阻塞</strong><span>分清等待CPU与等待I/O</span><b>进入 →</b></a><a :href="url('read')"><strong>可抢占与非抢占</strong><span>先判断何时重新选择任务</span><b>进入 →</b></a></div></details>
</template>
