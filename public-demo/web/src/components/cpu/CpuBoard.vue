<script setup lang="ts">
import { computed, useId } from "vue";
import type { TaskSnapshot } from "../../scheduleLens";

const props = defineProps<{ tasks: TaskSnapshot[]; time: number; playing: boolean }>();
const running = computed(() => props.tasks.find(job => job.state === "运行"));
const uid = "socket-" + useId();
const pad = (id: string) => "url(#" + uid + id + ")";
const wires = ["M0 32H50L85 68H148", "M0 100H148", "M0 168H50L85 132H148"];
</script>

<template>
  <div class="cpu-board" :class="{ live: playing }" :data-running="running?.id">
    <div class="cpu-banks" aria-label="任务状态">
      <div v-for="job in tasks" :key="job.id" class="cpu-bank"
        :data-job="job.id" :data-state="job.state">
        <strong>{{ job.id }}</strong>
        <div class="cpu-demand">
          <span>{{ job.arrival }} 到达<span class="bank-dot"> · </span>需 {{ job.duration }}</span>
          <svg viewBox="0 0 70 6" width="100%" height="5" preserveAspectRatio="none" aria-hidden="true">
            <rect v-for="i in job.duration" :key="i" :x="(i-1)*10" width="8.8" height="6" rx="1"
              :class="{spent:i>job.left}" />
          </svg>
        </div>
        <span class="cpu-state">{{ job.state === '等待' || job.state === '运行' ? job.state + ' · 余 ' + job.left : job.state }}</span>
      </div>
    </div>
    <svg viewBox="0 0 320 200" class="cpu-socket" preserveAspectRatio="none" aria-hidden="true">
      <defs>
        <linearGradient :id="uid+'base'" x2=".9" y2="1">
          <stop stop-color="#8293bd"/><stop offset=".5" stop-color="#546895"/><stop offset="1" stop-color="#23345b"/>
        </linearGradient>
        <linearGradient :id="uid+'rim'" x2=".15" y2="1">
          <stop stop-color="#e7ebff"/><stop offset="1" stop-color="#91a9db"/>
        </linearGradient>
        <linearGradient :id="uid+'core'" x2=".3" y2="1">
          <stop stop-color="#263458"/><stop offset="1" stop-color="#101935"/>
        </linearGradient>
        <linearGradient :id="uid+'glass'" x2="1" y2="1">
          <stop stop-color="white" stop-opacity=".55"/><stop offset=".52" stop-color="white" stop-opacity=".02"/>
          <stop offset="1" stop-color="#101935" stop-opacity=".1"/>
        </linearGradient>
        <g :id="uid+'pins'">
          <path v-for="i in 14" :key="i" :d="'M'+(-59+(i-1)*9)+' -67v-11'" stroke="#d9b782" stroke-width="4" stroke-linecap="round" />
          <path v-for="i in 14" :key="'g'+i" :d="'M'+(-60+(i-1)*9)+' -69v-9'" stroke="#ffedc1" stroke-width="1.3" />
        </g>
      </defs>
      <g stroke="#899cc6" stroke-opacity=".4" stroke-width="1" fill="none">
        <path d="M0 7h61l42 42h45M0 13h57l42 42h40M0 190h60l42-42h40M0 196h63l41-41h43M0 88h54l12-12h72M0 112h55l12 12h68M216 0v28m8-28v30M172 0v30M184 0v29M217 180v20m8-20v20M179 169v31m-8 0v-31" />
        <path d="M235 46h35l34-34h18M239 52h34l32-32h15M248 59h30l18-18h26M270 79h22l18-18h10M270 86h25l18-18h7M265 99h55M260 108h60M265 119h20l24 24h14M256 127h24l24 24h17M228 149h40l39 39h14M229 156h36l39 39h17"/>
        <circle v-for="x in [20, 30, 40]" :key="x" :cx="x" cy="68" r="2.2" />
        <circle cx="298" cy="171" r="3" /><circle cx="91" cy="175" r="3" />
      </g>
      <g v-for="(job,i) in tasks" :key="job.id" :data-job="job.id" class="wire" :class="{selected:job.state==='运行'}">
        <path :d="wires[i]" fill="none" stroke-width="4" />
        <path v-if="job.state==='运行'" :key="job.id+time" class="packet" :d="wires[i]" fill="none" stroke="white" stroke-width="4" pathLength="100" stroke-linecap="round" />
        <circle cx="12" :cy="32+i*68" r="5" stroke-width="2.5" fill="#151e38" />
      </g>
      <g transform="translate(197 100)">
        <rect x="-73" y="-61" rx="13" width="146" height="144" fill="#0b1027" opacity=".6" />
        <use v-for="i in 4" :key="i" :href="'#'+uid+'pins'" :transform="'rotate('+i*90+')'" />
        <rect x="-69" y="-65" width="138" height="138" rx="11" :fill="pad('base')" stroke="#95a3c1" />
        <rect x="-69" y="-70" width="138" height="137" rx="10" :fill="pad('rim')" />
        <rect x="-65" y="-66" width="130" height="130" rx="8" :fill="pad('base')" />
        <rect x="-59" y="-60" width="118" height="118" rx="6" :fill="pad('core')" stroke="#182343" stroke-width="3" />
        <g v-for="i in 4" :key="'c'+i" :transform="'rotate('+i*90+')'">
          <circle cx="-54" cy="-54" r="2" fill="#d5ab72" />
          <path d="M-45 -51h90M-51 -45v90" stroke="#7886ae" fill="none" stroke-opacity=".45"/>
        </g>
        <g :key="running?.id" class="cpu-silicon">
          <rect x="-45" y="-46" width="90" height="90" rx="8" fill="currentColor" />
          <rect x="-45" y="-46" width="90" height="90" rx="8" :fill="pad('glass')"/>
          <rect x="-41" y="-42" width="82" height="82" rx="5" fill="none" stroke="#172044" opacity=".26"/>
          <text y="-15" class="cpu-engraving">CPU</text>
          <text y="26" class="cpu-etch">{{ running?.id ?? '—' }}</text>
        </g>
      </g>
    </svg>
  </div>
</template>

<style scoped>
.cpu-board {
  --board-ink: #192039;
  display: grid;
  grid-template-columns: 46% 54%;
  align-items: stretch;
  border-radius: 14px;
  padding: 6px 0 6px clamp(9px, 3.6cqi, 22px);
  color: #f1f4ff;
  background-color: var(--board-ink);
  background-image: radial-gradient(circle, #a5c0f426 .8px, transparent 1px),
    radial-gradient(ellipse at 72% 50%, #364771, transparent 62%);
  background-size: 12px 12px, 100% 100%;
  box-shadow: inset 0 1px 3px #11173448;
  overflow: hidden;
}
.cpu-banks { display: grid; grid-template-rows: repeat(3,1fr); align-items: center; min-width: 0; }
.cpu-bank {
  min-width: 0;
  display: grid;
  grid-template-columns: auto 1fr auto;
  gap: clamp(7px, 2cqi, 13px);
  align-items: center;
  padding: 7px 10px 7px 7px;
  border-radius: 8px;
  border: 1px solid #8498c36b;
  background: #222f50;
  font-size: clamp(12px, 2.3cqi, 14px);
  font-variant-numeric: tabular-nums;
  line-height: 1.35;
  white-space: nowrap;
  transition: background .24s, border-color .24s;
}
.cpu-bank[data-state=运行] { border-color: var(--task); background: #304063; }
.cpu-bank strong {
  color: var(--board-ink); background: var(--task);
  font: 800 clamp(14px, 3cqi, 20px)/1.75 system-ui,sans-serif;
  text-align: center; width: 1.75em; border-radius: 5px;
}
.cpu-demand { display: grid; gap: 5px; min-width: 0; }
.cpu-demand svg { max-width: 90px; }
.cpu-demand rect { fill: var(--task); }
.cpu-demand .spent { fill: #5b6a88; }
.cpu-state { color: #cbd6f0; font-size: .94em; }
[data-state=运行] .cpu-state { color: var(--task); font-weight: 600; }
.cpu-socket { width: 100%; max-height: 208px; min-height: 164px; align-self: center; }
.wire { stroke: #7382a8; }
.wire.selected { stroke: var(--task); }
.wire .packet { stroke-dasharray: 9 110; stroke-dashoffset: -110; animation: travel .55s ease-in-out; }
.live .wire .packet { animation: travel .85s linear infinite; }
@keyframes travel { from { stroke-dashoffset: 10; } to { stroke-dashoffset: -105; } }
.cpu-silicon { animation: latch .4s ease-out; transform-origin: center; color: #b1bdd7; }
.cpu-board[data-running=A] .cpu-silicon { color: var(--cpu-a); }
.cpu-board[data-running=B] .cpu-silicon { color: var(--cpu-b); }
.cpu-board[data-running=C] .cpu-silicon { color: var(--cpu-c); }
.cpu-silicon text { text-anchor: middle; fill: #161e39; font-family: system-ui, sans-serif; font-weight: 800; }
.cpu-engraving { font-size: 17px; letter-spacing: 2px; }
.cpu-etch { font-size: 43px; }
@keyframes latch { from { transform: translateY(-4px) scale(.94); opacity: .72; } }
@container (max-width: 495px) {
  .cpu-board { grid-template-columns: 45% 55%; }
  .cpu-socket { min-height: 145px; width: 118%; margin-left: -18%; }
  .cpu-banks { z-index: 1; }
  .cpu-bank { background: #222f50; }
  .cpu-bank { grid-template-columns: auto 1fr; gap: 1px 8px; padding: 4px 5px; }
  .cpu-bank strong { grid-row: 1/3; }
  .cpu-demand svg { display: none; }
  .cpu-state { font-size: 12px; }
}
@container (max-width: 340px) {
  .cpu-board { grid-template-columns: 46% 54%; }
  .cpu-bank { gap: 2px 5px; font-size: 11.5px; }
  .cpu-bank strong { font-size: 13px; }
  .cpu-socket { min-height: 137px; width: 132%; margin-left: -28%; }
}
</style>
