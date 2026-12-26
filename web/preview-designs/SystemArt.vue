<script setup lang="ts">
import {ref} from 'vue';
defineProps<{variant:string,compact?:boolean,chinese?:boolean}>();
const active=ref(0);const tasks=['浏览网页','听一首歌','打开游戏'];
</script>
<template>
 <div class="system-art" :class="['art-'+variant,{compact}]" role="group" aria-label="计算机内部的概念示意">
  <div class="art-grain"></div>
  <template v-if="variant==='a'">
   <div class="orbit orbit-one"></div><div class="orbit orbit-two"></div><div class="orbit orbit-three"></div>
   <svg class="art-wires" viewBox="0 0 600 500" aria-hidden="true"><path d="M80 130H200V250H400V390H535M80 390H200V250H400V130H535"/><path class="wire-flow" d="M80 130H200V250H400V390H535"/></svg>
   <div class="chip-stack"><div class="chip-back"></div><div class="chip-mid"></div><div class="chip-top"><span>OS / KERNEL</span><strong>CPU</strong><small>ONE CORE · MANY POSSIBILITIES</small><i></i></div></div>
   <div class="orbit-tag tag-one"><i></i>READY QUEUE <b>03</b></div><div class="orbit-tag tag-two"><span>01 10 01 00</span> MEMORY / 4 KiB</div><div class="orbit-tag tag-three"><i></i>I/O CHANNEL</div>
   <div class="art-coordinate">SYS.01 / 观察一次调度</div>
  </template>
  <template v-else-if="variant==='b'">
   <div class="paper-under"></div><div class="paper-sheet"><span class="paper-number">FIG. 03</span><span class="handwritten">每次只走一步。</span><svg viewBox="0 0 440 300" class="paper-diagram" aria-label="就绪队列进入CPU，等待I/O后返回就绪队列"><path d="M80 80H350V240H220V80M80 120H160M80 155H160"/><rect x="40" y="45" width="110" height="145" rx="3"/><rect x="200" y="45" width="160" height="110" rx="55"/><rect x="260" y="200" width="110" height="58" rx="3"/><text x="95" y="78">就绪队列</text><text x="95" y="119">A → B → C</text><text x="280" y="93" class="svg-big">CPU</text><text x="280" y="120">执行一段工作</text><text x="315" y="235">等待 I/O</text></svg><div class="paper-caption"><b>过程，比结论多一步。</b><span>把每一个“为什么”留在纸上。</span></div></div><span class="paper-seal">亲手<br/>验证</span>
  </template>
  <template v-else-if="variant==='c'">
   <span v-if="!chinese" class="play-sticker sticker-one">LET'S<br/>FIGURE IT OUT!</span><span class="play-star star-one">✳</span><span class="play-star star-two">✳</span>
   <div class="toy-lane lane-one"></div><div class="toy-lane lane-two"></div>
   <div class="toy toy-cpu"><span class="toy-eyes"><i></i><i></i></span><strong>CPU</strong><small>轮到谁啦？</small></div>
   <div class="toy toy-memory"><span>{{chinese?'内存':'MEMORY'}}</span><div class="toy-cells"><i v-for="n in 6" :key="n"></i></div></div>
   <div class="toy toy-task"><span>{{chinese?'进程':'PROCESS'}}</span><strong>A</strong><small v-if="!chinese">READY TO GO ↗</small></div><span class="play-sticker sticker-two">原来如此！</span>
  </template>
  <template v-else>
   <div class="signal-grid"></div><div class="signal-scan"></div><div class="signal-heading"><span>SYSTEM / LIVE DIAGRAM</span><strong>03<span> → </span>01</strong><p>多个任务。一个处理器。</p></div>
   <div class="signal-track" v-for="(task,i) in ['A','B','C']" :key="task" :style="{'--track':i}"><b>{{task}}</b><div><i></i></div><span>{{['07','04','01'][i]}} ms</span></div>
   <div class="signal-foot"><span>READ / RUN / UNDERSTAND</span><span>↗</span></div>
  </template>
  <div v-if="!compact" class="art-controls"><span>换个任务看看</span><button v-for="(task,i) in tasks" :key="task" :aria-pressed="active===i" @click="active=i" :class="{active:active===i}">{{task}}</button><p aria-live="polite">{{['浏览器的计算任务进入就绪队列。','播放器等待声音数据时，可以让出CPU。','游戏与其他任务轮流获得CPU时间。'][active]}}</p></div>
 </div>
</template>
