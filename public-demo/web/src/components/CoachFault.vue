<script setup lang="ts">
import {computed,defineAsyncComponent,ref,onErrorCaptured} from "vue";
import {pageFaultScene} from "../courseAssetBridge";
import {useMotionMode} from "../motionStudio";
const unavailable=ref(false),step=ref(0),mode=useMotionMode();
const model=defineAsyncComponent(()=>import("./CourseAsset3D.vue"));
onErrorCaptured(()=>{unavailable.value=true;return false});
const scene=computed(()=>pageFaultScene("single",step.value));
const text=["访问页面 A","发现 A 不在内存","等待磁盘读入 A","页已入内存，进程就绪","重新执行原指令","执行成功，移向下一条指令"];
</script>
<template>
  <section class="fault" aria-label="缺页中断实验">
    <strong>先看一次缺页会发生什么</strong>
    <p>用页面 A 演示缺页中断。这里关注的是页面是否驻留，不比较淘汰次序。</p>
    <component :is="model" v-if="!unavailable" :state="scene" :motion="mode==='immersive'" @unavailable="unavailable=true"/>
    <p v-if="unavailable" role="status">三维视图暂不可用，可继续逐步查看状态。</p>
    <p aria-live="polite"><b>{{step+1}} / 6　{{text[step]}}</b><br/>进程{{scene.processState}} · PC {{scene.pc}} · 缺页 {{scene.pageFaults}} 次</p>
    <div class="stepper"><button :disabled="step===0" @click="step--">上一步</button><button @click="step=step===5?0:step+1">{{step===5?'重新观察':'下一步'}}</button></div>
  </section>
</template>
<style scoped>
.fault{margin-block:12px;font-size:14px}.fault p{margin:8px 0}
.stepper{display:flex;gap:10px}.stepper button{min-height:44px;flex:1;border-radius:12px;background:#e6edff;color:#2b4192;border:0;font-weight:600}
.stepper button:disabled{opacity:.55}
</style>
