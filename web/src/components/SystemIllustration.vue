<script setup lang="ts">
import { ref } from "vue";
const active = ref(0);
const tasks = ["浏览网页", "听一首歌", "打开游戏"];
const explanations = ["浏览器的计算任务进入就绪队列。", "播放器等待声音数据时，可以让出CPU。", "游戏与其他任务轮流获得CPU时间。"];
</script>

<template>
  <div class="system-illustration" role="group" aria-label="计算机内部的概念示意">
    <span class="illustration-star star-one" aria-hidden="true">✳</span><span class="illustration-star star-two" aria-hidden="true">✳</span>
    <div class="toy-lane lane-one" aria-hidden="true"></div><div class="toy-lane lane-two" aria-hidden="true"></div>
    <div class="system-toy toy-cpu"><span class="toy-eyes" aria-hidden="true"><i></i><i></i></span><strong>CPU</strong><span>轮到谁啦？</span></div>
    <div class="system-toy toy-memory"><span>内存</span><div class="toy-cells" aria-hidden="true"><i v-for="n in 6" :key="n"></i></div></div>
    <div class="system-toy toy-task"><span>进程</span><strong>A</strong></div>
    <span class="illustration-sticker">原来如此！</span>
    <div class="illustration-controls">
      <div><button v-for="(task, index) in tasks" :key="task" type="button" :aria-pressed="active === index" @click="active = index">{{ task }}</button></div>
      <p aria-live="polite">{{ explanations[active] }}</p>
    </div>
  </div>
</template>

<style scoped>
.system-illustration { min-width: 0; width: 100%; max-width: 580px; height: 490px; position: relative; margin-inline: auto; isolation: isolate; }
.system-toy { position: absolute; border: 2px solid #222333; border-radius: 24px; box-shadow: 7px 8px 0 #222333; display: flex; flex-direction: column; align-items: center; justify-content: center; color: #222333; }
.toy-cpu { background: #d6f260; width: 210px; height: 225px; left: 27%; top: 17%; transform: rotate(-7deg); animation: toy-float 6s ease-in-out infinite; }
.toy-cpu strong { font-size: 56px; line-height: 1.3; letter-spacing: -.06em; }.toy-cpu > span:last-child { font-size: 16px; margin-top: 8px; }
.toy-eyes { display: flex; gap: 28px; margin-bottom: 17px; }.toy-eyes i { width: 13px; height: 23px; border-radius: 50%; background: #222333; }
.toy-memory { background: #2f4ed1; color: #fff; width: 155px; height: 153px; right: 0; top: 35%; transform: rotate(10deg); }.toy-memory > span { font-size: 18px; }
.toy-cells { display: grid; grid-template-columns: repeat(3, 23px); gap: 7px; margin-top: 15px; }.toy-cells i { height: 23px; background: #d6f260; border: 1px solid #222333; border-radius: 4px; }
.toy-task { background: #ffb49f; width: 105px; height: 126px; left: 1%; top: 43%; transform: rotate(-12deg); }.toy-task span { font-size: 16px; }.toy-task strong { font-size: 49px; line-height: 1.3; }
.toy-lane { position: absolute; background: #e2ddfa; border-radius: 100px; z-index: -1; }.lane-one { width: 87%; height: 32%; top: 26%; left: 5%; transform: rotate(-22deg); }.lane-two { width: 50%; height: 24%; top: 48%; left: 25%; transform: rotate(25deg); background: #eef1fe; }
.illustration-star { position: absolute; color: #2f4ed1; font-size: 65px; line-height: 1; }.star-one { top: 4%; right: 17%; animation: toy-turn 32s linear infinite; }.star-two { top: 62%; right: 20%; font-size: 40px; }
.illustration-sticker { position: absolute; top: 12%; left: 0; font-size: 17px; border: 1px solid #222333; padding: 11px 14px; border-radius: 10px; transform: rotate(-8deg); background: #fff; }
.illustration-controls { position: absolute; bottom: 2%; width: 100%; text-align: center; }.illustration-controls > div { display: flex; gap: 9px; justify-content: center; flex-wrap: wrap; }.illustration-controls button { background: #fff; color: #222333; border: 1px solid #cacddc; padding: 8px 13px; font-size: 14px; min-height: 40px; }.illustration-controls button[aria-pressed=true] { background: #222333; color: #fff; border-color: #222333; }.illustration-controls p { color: #5f626e; font-size: 14px; margin-top: 12px; min-height: 48px; }
@keyframes toy-float { 0%,100% { transform: translateY(0) rotate(-7deg); } 50% { transform: translateY(-12px) rotate(-4deg); } }@keyframes toy-turn { to { transform: rotate(360deg); } }
@media(max-width:580px) { .system-illustration { height: 400px; max-width: 420px; }.toy-cpu { width: 155px; height: 175px; left: 27%; top: 18%; }.toy-cpu strong { font-size: 43px; }.toy-cpu > span:last-child { font-size: 14px; }.toy-eyes { gap: 23px; margin-bottom: 10px; }.toy-memory { width: 108px; height: 115px; right: 0; top: 42%; }.toy-cells { grid-template-columns: repeat(3, 17px); gap: 4px; margin-top: 9px; }.toy-cells i { height: 17px; }.toy-task { width: 75px; height: 100px; left: 1%; top: 44%; }.toy-task strong { font-size: 38px; }.illustration-sticker { font-size: 14px; padding: 9px; top: 10%; }.illustration-star { font-size: 48px; }.star-two { font-size: 34px; right: 23%; top: 64%; }.illustration-controls { bottom: 0; }.illustration-controls button { font-size: 13px; padding: 7px 10px; }.illustration-controls p { font-size: 13px; } }
</style>
