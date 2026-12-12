<script setup lang="ts">
import { ref } from "vue";
const active = ref(0);
const tasks = ["浏览网页", "听一首歌", "打开游戏"];
const explanations = ["浏览器的计算任务进入就绪队列。", "播放器等待声音数据时，可以让出CPU。", "游戏与其他任务轮流获得CPU时间。"];
</script>

<template>
  <figure class="system-illustration" aria-label="计算机内部的概念示意">
    <svg viewBox="0 0 520 244" aria-hidden="true" class="system-drawing">
      <path d="M58 117C80 43 226 10 294 20s186 61 168 135-148 85-241 66S35 181 58 117" fill="#eaebf9" />
      <g fill="none" stroke-width="2" stroke="#6979ac" stroke-linejoin="round" stroke-linecap="round">
        <path d="M75 109h83l24-24h54M75 119h88l24-24h49M75 129h93l24-24h44" />
        <path d="M328 114h24l25 25h45M328 124h20l25 25h49M328 134h16l25 25h53" />
        <path d="M379 40v35m-17-18h34m-29-12 24 24m-24 0 24-24M135 192h18m-9-9v18" stroke="#2f4ed1" stroke-width="3"/>
      </g>
      <path v-if="active!==1" :key="active" class="transfer" d="M80 119h83l24-24h49"
        pathLength="100" stroke-linecap="round" fill="none" stroke="#2f4ed1" stroke-width="5" />
      <g class="mini-window" :key="'app-'+active">
        <rect x="22" y="66" width="125" height="109" rx="13" fill="#1a233a"/>
        <rect x="18" y="61" width="125" height="109" rx="13" fill="#fff" stroke="#1a233a" stroke-width="2.5"/>
        <g stroke="#1a233a" stroke-width="2.5">
          <path d="M19 86h123"/><circle v-for="i in 3" :key="i" :cx="21+i*13" cy="74" r="2" fill="#1a233a"/>
        </g>
        <g v-if="active===0">
          <rect x="33" y="99" width="93" height="14" rx="3" fill="#b9c8ff"/>
          <rect x="33" y="120" width="34" height="33" rx="4" fill="#ffb89c"/>
          <path d="M76 124h47m-47 12h47m-47 12h31" stroke="#354266" stroke-width="4" stroke-linecap="round"/>
        </g>
        <g v-else-if="active===1">
          <circle cx="61" cy="128" r="24" fill="#293556"/><circle cx="61" cy="128" r="10" fill="#daf379"/>
          <path d="M96 134v-26l24-6v26" fill="none" stroke="#2f4ed1" stroke-width="4" stroke-linejoin="round"/>
          <ellipse cx="90" cy="136" rx="8" ry="6" fill="#2f4ed1"/><ellipse cx="114" cy="130" rx="8" ry="6" fill="#2f4ed1"/>
        </g>
        <g v-else>
          <path d="M45 119q4-20 21-14 16 5 30 0 18-4 22 14l5 22q-3 19-19 4l-10-9H69l-11 10q-18 12-17-5Z" fill="#b9c8ff" stroke="#1a233a" stroke-width="3"/>
          <path d="M55 122h14m-7-7v14" stroke="#1a233a" stroke-width="4" stroke-linecap="round"/>
          <circle cx="99" cy="124" r="4" fill="#2f4ed1"/><circle cx="109" cy="116" r="4" fill="#1a233a"/>
        </g>
      </g>
      <g transform="translate(259 113) rotate(-6)">
        <g stroke="#1a233a" stroke-width="4" stroke-linecap="round">
          <path v-for="n in 7" :key="n" :d="'M'+(n*16-64)+' -80v11m0 139v11M-80 '+(n*16-64)+'h12m136 0h12'" />
        </g>
        <rect x="-65" y="-63" width="138" height="138" rx="22" fill="#1a233a" />
        <rect x="-70" y="-70" width="138" height="138" rx="22" fill="#d6f260" stroke="#1a233a" stroke-width="3"/>
        <g :key="'eyes-'+active" class="eyes" fill="#1a233a">
          <rect x="-24" y="-40" width="10" :height="active===1?6:19" rx="5"/>
          <rect x="10" y="-40" width="10" :height="active===1?6:19" rx="5"/>
          <path :d="active===1?'M-11 -15H8':'M-16 -14Q-2 2 12-14'" stroke="#1a233a" stroke-width="4" fill="none" stroke-linecap="round"/>
        </g>
        <text x="-1" y="40" font-size="38" font-weight="820" text-anchor="middle" fill="#1a233a">CPU</text>
      </g>
      <g transform="translate(438 150) rotate(7)">
        <rect x="-46" y="-53" width="104" height="115" rx="15" fill="#1a233a"/>
        <rect x="-51" y="-58" width="104" height="115" rx="15" fill="#3454d2" stroke="#1a233a" stroke-width="3"/>
        <text y="-21" text-anchor="middle" fill="white" font-size="21" font-weight="640">内存</text>
        <g :key="'cells-'+active" class="cells">
          <rect v-for="n in 6" :key="n" :x="(n-1)%3*25-35" :y="n>3 ? 18 : -7" width="19" height="19" rx="4"
            :fill="n <= [3,2,5][active] ? '#d6f260' : '#b9c8ff'" stroke="#1a233a" stroke-width="1.6"/>
        </g>
      </g>
      <g transform="translate(75 193)">
        <rect x="-40" y="-6" width="90" height="32" rx="16" fill="#fff" stroke="#6979ac" stroke-width="1.5"/>
        <text x="5" y="17" text-anchor="middle" font-size="19" font-weight="620" fill="#213764">{{ ['就绪','等数据','轮转'][active] }}</text>
      </g>
    </svg>
    <figcaption class="illustration-controls">
      <div role="group" aria-label="切换电脑上的任务">
        <button v-for="(task, index) in tasks" :key="task" type="button" :aria-pressed="active===index" @click="active=index">{{ task }}</button>
      </div>
      <p aria-live="polite"><span :key="active">{{ explanations[active] }}</span></p>
    </figcaption>
  </figure>
</template>

<style scoped>
.system-illustration { margin: 0; width: 100%; max-width: 520px; justify-self: center; }
.system-drawing { display:block; width:100%; margin:0 auto 15px; }
.illustration-controls > div { display: flex; gap: 7px; justify-content: center; }
.illustration-controls > div button { padding: 6px 15px; min-height: 44px; color: var(--ink); background: white; border: 1px solid #a9afbf; font-size: 14px; font-weight: 550; }
.illustration-controls > div button[aria-pressed=true] { background: var(--accent); color: white; }
.illustration-controls p { margin: 13px 0 0; text-align: center; line-height: 1.7; font-size: 15px; color: #414965; }
.mini-window, .eyes, .cells, .illustration-controls p span { display: block; transform-origin: center; transform-box: fill-box; animation: switch-task .32s ease-out; }
.transfer { stroke-dasharray: 12 115; stroke-dashoffset: -105; animation: change-lane .7s ease-in-out; }
@keyframes change-lane { from { stroke-dashoffset: 15; } }
@keyframes switch-task { from { transform: scale(.965) translateY(4px); opacity:.6; } }
@media (max-width:440px) {
  .illustration-controls > div { gap:5px; }
  .illustration-controls > div button { padding-inline:10px; font-size:13px; }
  .illustration-controls p { font-size:14px; }
}
</style>
