<script setup lang="ts">
import {computed,nextTick,onMounted,onUnmounted,ref} from 'vue';
import SystemArt from './SystemArt.vue';
import Labs from './Labs.vue';
import Practice,{type Attempt} from './Practice.vue';
import CPlusReading from './CPlusReading.vue';
import CPlusDesk from './CPlusDesk.vue';
import {pages} from './content';
import {schedule,schedulingCases} from '../src/learningDemos';
const key='os-design-cplus-20261014-v1';
const state=ref<{motion:boolean;read:boolean;attempts:Record<string,Attempt>}>({motion:true,read:false,attempts:{}});
try{const x=JSON.parse(localStorage.getItem(key)||'null');if(x&&typeof x==='object'){state.value.motion=x.motion!==false;state.value.read=x.read===true;for(const [id,a] of Object.entries(x.attempts??{})){const v=a as Attempt;if(v&&[null,0,1,2].includes(v.answer)&&Number.isInteger(v.hints)&&v.hints>=0&&v.hints<=2&&typeof v.checked==='boolean')state.value.attempts[id]={answer:v.answer,hints:v.hints,checked:v.checked,reviewed:v.reviewed===true}}}}catch{}
const notes=ref<HTMLDetailsElement|null>(null);
const failedSave=ref(false),hash=ref(location.hash),menu=ref(false),focus=ref(false),preemptive=ref(true);
const reduced=ref(matchMedia('(prefers-reduced-motion: reduce)').matches);
const parts=computed(()=>hash.value.replace(/^#\/?/,'').split('/'));
const page=computed(()=>pages.some(p=>p.id===parts.value[1])?parts.value[1]:'home');
const motion=computed(()=>state.value.motion&&!reduced.value);
const trace=computed(()=>schedule(schedulingCases[0].jobs,preemptive.value));
const pendingId=computed(()=>Object.entries(state.value.attempts).find(([,a])=>a.answer!==null&&!a.checked)?.[0]);
function url(p:string){return '#/cplus/'+p}
function save(){try{localStorage.setItem(key,JSON.stringify(state.value));failedSave.value=false}catch{failedSave.value=true}}
function reset(){state.value.read=false;state.value.attempts={};save();go('desk')}
function attempt(id:string,value:Attempt){state.value.attempts[id]=value;save()}
function finishRead(){state.value.read=true;save();go('lab')}
function go(p:string){location.hash=url(p)}
function openNotes(){if(notes.value){notes.value.open=true;nextTick(()=>{notes.value?.scrollIntoView({behavior:motion.value?'smooth':'instant',block:'start'});notes.value?.querySelector('summary')?.focus({preventScroll:true})})}}
function skip(){const title=document.getElementById('cp-title');title?.focus();title?.scrollIntoView({behavior:'instant'})}
function changed(){if(notes.value)notes.value.open=false;hash.value=location.hash;menu.value=false;focus.value=false;window.scrollTo({top:0,behavior:'instant'});nextTick(()=>document.getElementById('cp-title')?.focus({preventScroll:true}));document.title='C+ 跃迁 · '+(pages.find(p=>p.id===page.value)?.label??'展示首页')}
const media=matchMedia('(prefers-reduced-motion: reduce)');function mediaChanged(e:MediaQueryListEvent){reduced.value=e.matches}
onMounted(()=>{window.addEventListener('hashchange',changed);media.addEventListener('change',mediaChanged);document.title='C+ 跃迁 · '+(pages.find(p=>p.id===page.value)?.label??'展示首页')});
onUnmounted(()=>{window.removeEventListener('hashchange',changed);media.removeEventListener('change',mediaChanged)});
</script>
<template>
 <div class="design-root theme-c cplus" :class="{'motion-off':!motion,'cp-focused':focus}">
  <a href="#cp-title" class="skip-link" @click.prevent="skip">跳到主要内容</a>
  <header class="cp-header">
   <a :href="url('home')" class="brand"><span class="brand-symbol">OS</span><span>操作系统</span></a>
   <nav class="cp-nav" aria-label="主导航"><a v-for="p in pages" :key="p.id" :href="url(p.id)" :aria-current="page===p.id?'page':undefined">{{p.label}}</a></nav>
   <button class="cp-menu" @click="menu=!menu" :aria-expanded="menu">{{menu?'关闭导航 ×':'导航 ☰'}}</button>
   <button class="cp-motion" @click="state.motion=!state.motion;save()" :aria-pressed="motion">动效{{motion?'开':'关'}}</button>
  </header>
  <nav v-if="menu" class="cp-mobile-nav" aria-label="移动导航"><a v-for="p in pages" :key="p.id" :href="url(p.id)" :aria-current="page===p.id?'page':undefined">{{p.label}} ↗</a></nav>
  <p v-if="failedSave" role="alert" class="save-warning">浏览器未能保存本地示例进度；当前仍可继续，刷新可能丢失。</p>
  <div class="cp-notes-entry"><button type="button" aria-controls="cp-notes" @click="openNotes">补充说明见页末 ↓</button></div>
  <main v-if="page==='home'" class="cp-home">
   <section class="cp-hero"><div class="cp-hero-copy"><h1 id="cp-title" tabindex="-1">别只背概念。<br/><em>把系统玩明白！</em></h1><p>让进程排个队，给内存搬个家。</p><div class="cp-actions"><a class="primary" :href="url('lab')">亲手试一次CPU调度 <span>↗</span></a><a class="text-button" :href="url('desk')">进入学习台 →</a></div></div><SystemArt variant="c" chinese/></section>
   <div class="cp-entry-line"><a :href="url('lab/process')">进程为什么要等待？ <b>↗</b></a><a :href="url('lab')">CPU下一刻给谁？ <b>↗</b></a><a :href="url('lab/memory')">地址怎样找到内存？ <b>↗</b></a></div>
   <section class="cp-spotlight"><div class="cp-spotlight-heading"><h2>短任务来了。<br/><em>现在，要换人吗？</em></h2></div>
    <div class="cp-live-demo"><div class="cp-demo-rule"><span>选择调度规则</span><div class="segmented"><button :aria-pressed="!preemptive" @click="preemptive=false">SJF · 不抢占</button><button :aria-pressed="preemptive" @click="preemptive=true">SRTF · 可抢占</button></div><p>A(0,7) · B(2,4) · C(4,1)<small>到达时间，CPU需求；忽略切换开销</small></p></div><div class="cp-demo-trace"><div class="gantt" role="img" :aria-label="trace.map(s=>`${s.id}从${s.start}到${s.end}`).join('；')"><div v-for="(s,i) in trace" :key="i" :class="['gantt-cell','job-'+s.id]" :style="{flex:s.end-s.start}"><b>{{s.id}}</b><span>{{s.start}}–{{s.end}}</span></div></div><p aria-live="polite"><b>2时刻</b> {{preemptive?'A还剩5，B只需4。CPU切换到B。':'A已经开始，先完成；B在就绪队列等待。'}}</p><a :href="url('lab')" class="text-button">打开完整实验，自己预测一次 →</a></div></div>
   </section>
   <section class="cp-method"><div><h2>读懂，<br/><em>再自己做对。</em></h2><a class="primary" :href="url('read')">从这节课开始 ↗</a></div><ol><li><span>01</span><div><h3>读懂判断依据</h3></div></li><li><span>02</span><div><h3>改变条件，看见过程</h3></div></li><li><span>03</span><div><h3>留一道新题给自己</h3></div></li></ol></section>
  </main>
  <div v-else class="cp-workspace" :class="{'cp-reading':page==='read'}">
   <aside class="cp-rail"><span>我的学习空间</span><nav aria-label="学习空间"><a v-for="p in pages.slice(1)" :key="p.id" :href="url(p.id)" :aria-current="page===p.id?'page':undefined">{{p.label}}<span>↗</span></a></nav></aside>
   <main class="cp-main">
    <CPlusDesk v-if="page==='desk'" :read="state.read" :attempts="state.attempts"/>
    <CPlusReading v-else-if="page==='read'" :motion="motion" :focused="focus" @focus="focus=!focus" @complete="finishRead"/>
    <template v-else-if="page==='lab'"><header class="cp-page-heading"><h1 id="cp-title" tabindex="-1">让机制，运行起来。</h1></header><Labs :key="parts[2]??'cpu'" :initial-tab="parts[2]" :motion="motion" chinese concise @practice="go('quiz')"/></template>
    <template v-else><header class="cp-page-heading"><h1 id="cp-title" tabindex="-1">这一次，自己来。</h1></header><Practice :attempts="state.attempts" :initial-id="pendingId" concise @update="attempt" @read="go($event)"/></template>
   </main>
  </div>
  <section class="cp-supplement" aria-label="页末补充说明">
   <details id="cp-notes" ref="notes"><summary>使用说明与补充信息 <span aria-hidden="true">＋</span></summary>
    <div class="cp-notes-body">
     <dl>
      <dt>体验范围</dt><dd>这是本地设计候选，无需登录。可完整体验CPU调度、进程状态、地址转换与三道练习；其他章节及三条学习路线展示目录结构。</dd>
      <dt>保存与重开</dt><dd>阅读与作答仅保存在当前浏览器，刷新后可继续。原C与C+的记录互相独立；“重开本地示例”会重置C+的示例记录。</dd>
      <dt>结果含义</dt><dd>示例记录不计入正式课程。提示后答对、看过解析后答对与未用提示答对分别标记，都只代表本次作答。</dd>
      <template v-if="page==='read'"><dt>本课模型范围</dt><dd>单CPU、CPU需求已知、无输入输出、忽略切换开销。只比较已到达的任务；相同剩余长度不触发无意义切换。</dd></template>
      <dt>动态效果</dt><dd>可在页首关闭动效；关闭后仍能逐步推演。系统设置为“减少动态效果”时，会自动采用静态展示。</dd>
     </dl>
     <button class="text-button" @click="skip">回到主要内容 ↑</button>
    </div>
   </details>
  </section>
  <footer class="cp-footer"><a :href="url('home')" class="brand-symbol">OS</a><button class="cp-reset" @click="reset">重开本地示例</button><a :href="`#/c/${page}`">对照原C ↗</a></footer>
 </div>
</template>
