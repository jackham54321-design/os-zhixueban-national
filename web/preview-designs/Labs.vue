<script setup lang="ts">
import {computed,ref,watch,onUnmounted} from 'vue';
import {schedule,schedulingCases,processCases,processTransition,stateLabels,translateAddress} from '../src/learningDemos';
const props=defineProps<{motion:boolean;initialTab?:string;chinese?:boolean;concise?:boolean}>();const emit=defineEmits<{practice:[]}>();
const tab=ref(['cpu','process','memory'].includes(props.initialTab??'')?props.initialTab!:'cpu'),scenario=ref(0),preemptive=ref(true),step=ref(0),playing=ref(false),prediction=ref(''),revealed=ref(false);
const trace=computed(()=>schedule(schedulingCases[scenario.value].jobs,preemptive.value));
const total=computed(()=>trace.value.at(-1)?.end??1);
const current=computed(()=>trace.value[step.value]);
const correct=computed(()=>trace.value.find(x=>x.start<=schedulingCases[scenario.value].probe&&x.end>schedulingCases[scenario.value].probe)?.id);
let timer:ReturnType<typeof setInterval>|undefined;
function stop(){if(timer)clearInterval(timer);timer=undefined;playing.value=false;}
function play(){if(playing.value){stop();return}if(step.value>=trace.value.length-1)step.value=0;playing.value=true;timer=setInterval(()=>{if(step.value<trace.value.length-1)step.value++;else stop()},1400)}
function reset(){stop();step.value=0;prediction.value='';revealed.value=false;}
watch([scenario,preemptive],reset);watch(tab,stop);watch(()=>props.motion,stop);onUnmounted(stop);
const processCase=ref(0),free=ref(false);
const transition=computed(()=>processTransition(processCases[processCase.value].initial,processCases[processCase.value].event,free.value));
const address=ref<number|string>(2500),pageSize=ref(1024),frame=ref<number|string>(5),present=ref(true);
const converted=computed(()=>{try{if(address.value===''||frame.value==='')return null;return translateAddress(Number(address.value),pageSize.value,Number(frame.value),present.value)}catch{return null}});
</script>
<template>
 <div class="lab-container">
  <div class="segmented lab-tabs" aria-label="选择实验"><button v-for="item in [['cpu','CPU调度'],['process','进程状态'],['memory','地址转换']]" :key="item[0]" :aria-pressed="tab===item[0]" @click="tab=item[0]">{{item[1]}}</button></div>
  <section v-if="tab==='cpu'" class="experiment-panel">
   <div class="experiment-toolbar"><div><span v-if="!chinese" class="eyebrow">EXPERIMENT 01</span><h2>谁获得下一段CPU时间？</h2></div><span class="model-label">{{chinese?'单CPU · 无输入输出 · 切换开销为0':'单CPU · 无I/O · 切换开销为0'}}</span></div>
   <div class="experiment-columns"><div class="experiment-settings">
    <label>选择情境<select v-model="scenario"><option v-for="(s,i) in schedulingCases" :key="i" :value="i">{{s.title}}</option></select></label>
    <fieldset><legend>调度算法</legend><label class="radio-line"><input type="radio" v-model="preemptive" :value="false"/> SJF · 非抢占</label><label class="radio-line"><input type="radio" v-model="preemptive" :value="true"/> SRTF · 可抢占</label></fieldset>
    <table class="job-table"><caption>本次任务</caption><thead><tr><th>任务</th><th>到达</th><th>需求</th></tr></thead><tbody><tr v-for="job in schedulingCases[scenario].jobs" :key="job.id"><th><span :class="'job-dot job-'+job.id">{{job.id}}</span></th><td>{{job.arrival}}</td><td>{{job.duration}}</td></tr></tbody></table>
    <p class="fine">只比较已经到达的任务。同长按到达顺序；同长新任务不触发抢占。</p>
   </div><div class="experiment-stage">
    <div class="cpu-meter"><span>当前观察区间</span><strong :key="step">{{current.start}}<small> → </small>{{current.end}}</strong><span>正在运行 <b :class="'job-'+current.id">{{current.id}}</b></span></div>
    <div class="gantt" role="img" :aria-label="trace.map(s=>`${s.id}从${s.start}到${s.end}`).join('；')"><div v-for="(s,i) in trace" :key="i" :class="['gantt-cell','job-'+s.id,{selected:i===step}]" :style="{flex:s.end-s.start}"><b>{{s.id}}</b><span>{{s.start}}–{{s.end}}</span></div></div><div class="gantt-axis"><span>0</span><span>时间单位 → {{total}}</span></div>
    <div class="playback"><button class="primary" @click="play" :disabled="!motion">{{playing?'暂停推演':'播放推演'}} <span aria-hidden="true">{{playing?'Ⅱ':'▷'}}</span></button><button class="secondary" @click="stop();step=(step+1)%trace.length">下一步 →</button><button class="text-button" @click="reset">重置</button></div>
    <p class="fine" v-if="!motion">动态效果已关闭，仍可用“下一步”观察每段过程。</p>
    <div class="insight"><span>观察要点</span><p>{{preemptive?'每次有新任务到达，比较剩余需求。短任务可以抢占当前任务；长度相等时继续当前任务。':'当前任务开始后，先完成这段CPU工作。任务完成时，再在已到达的任务中选择最短者。'}}</p></div>
   </div></div>
   <form class="prediction-panel" @submit.prevent="revealed=true"><div><span class="eyebrow">先预测，再验证</span><h3>{{schedulingCases[scenario].probe}} 时刻，谁在运行？</h3></div><fieldset :disabled="revealed"><legend class="sr-only">选择运行任务</legend><label v-for="job in schedulingCases[scenario].jobs" :key="job.id"><input type="radio" v-model="prediction" :value="job.id" name="prediction"/>{{job.id}}</label></fieldset><button class="primary" :disabled="!prediction||revealed">验证预测 ↗</button><p v-if="revealed" class="feedback" aria-live="polite">{{prediction===correct?'预测正确。':'再看一下这次比较。'}} 此时运行的是 {{correct}}。{{preemptive?'比较的是剩余工作，而非最初的总长度。':'非抢占算法会先执行完当前任务。'}}</p></form>
  </section>
  <section v-else-if="tab==='process'" class="experiment-panel"><div class="experiment-toolbar"><div><span v-if="!chinese" class="eyebrow">EXPERIMENT 02</span><h2>两种等待，两个状态。</h2></div><span class="model-label">单CPU · 三状态模型</span></div><div class="experiment-columns"><div class="experiment-settings"><label>发生了什么？<select v-model="processCase"><option v-for="(c,i) in processCases" :key="i" :value="i">{{c.title}}</option></select></label><label class="radio-line"><input type="checkbox" v-model="free"/> CPU空闲，可后续调度</label><p class="fine">先观察事件直接引起的状态变化，再考虑后续调度。</p></div><div class="experiment-stage"><div class="state-flow"><div :class="{highlight:transition==='ready'}"><span v-if="!chinese">READY</span><strong>就绪</strong><small>只等CPU</small></div><i>⇄</i><div :class="{highlight:transition==='running'}"><span v-if="!chinese">RUNNING</span><strong>运行</strong><small>正在执行</small></div><i>→</i><div :class="{highlight:transition==='blocked'}"><span v-if="!chinese">BLOCKED</span><strong>阻塞</strong><small>等待事件</small></div></div><div class="insight" aria-live="polite"><span>{{stateLabels[processCases[processCase].initial]}} → {{stateLabels[transition]}}</span><p>{{processCases[processCase].explanation}}</p><p v-if="transition==='ready'">{{free?'CPU空闲，随后获得调度才可进入运行。':'CPU忙碌，继续在就绪队列等待。'}}</p></div></div></div></section>
  <section v-else class="experiment-panel"><div class="experiment-toolbar"><div><span v-if="!chinese" class="eyebrow">EXPERIMENT 03</span><h2>地址改变了，偏移没有。</h2></div><span class="model-label">单级页表 · 单位：字节</span></div><div class="experiment-columns"><div class="experiment-settings"><label>逻辑地址<input type="number" min="0" step="1" v-model="address"/></label><label>页大小<select v-model="pageSize"><option :value="512">512 B</option><option :value="1024">1 KiB / 1024 B</option><option :value="4096">4 KiB / 4096 B</option></select></label><label>页框号<input type="number" min="0" step="1" v-model="frame"/></label><label class="radio-line"><input type="checkbox" v-model="present"/> 对应页已在内存</label></div><div class="experiment-stage"><template v-if="converted"><div class="address-flow"><div><span>拆地址</span><strong>{{converted.page}}</strong><small>页号</small></div><b>＋</b><div><span>保留偏移</span><strong>{{converted.offset}}</strong><small>字节</small></div><b>→</b><div class="address-result"><span>{{present?'物理地址':'存在位为0'}}</span><strong>{{present?converted.physical:'缺页'}}</strong><small>{{present?'字节':'先调入对应页'}}</small></div></div><div class="memory-blocks" aria-hidden="true"><i v-for="n in 24" :key="n" :class="{lit:present&&n%8===Number(frame)%8}"></i></div><p class="feedback" aria-live="polite">{{present?`${address} = ${converted.page} × ${pageSize} + ${converted.offset}；物理地址 = ${frame} × ${pageSize} + ${converted.offset} = ${converted.physical}`:'对应页不在内存，当前不能使用页框号合成物理地址。'}}</p></template><p v-else class="form-error" role="alert">请输入有效的非负整数地址和页框号，数值不能超过安全计算范围。</p></div></div></section>
  <div class="section-end"><p v-if="!concise">看懂过程之后，换一道题试试。</p><button class="primary" @click="emit('practice')">进入独立练习 ↗</button></div>
 </div>
</template>
