<script setup lang="ts">
import { computed, ref, onMounted } from "vue";
import { useMotionMode } from "../motionStudio";
import DiskScene3D from "./DiskScene3D.vue";
import type { DiskSceneState } from "../visuals/diskScene3d";

const mode = useMotionMode();
const views = [
  {key:"wide", label:"全景", text:"磁头装在摆臂末端。改变目标磁道，观察摆臂怎样移动。"},
  {key:"head", label:"磁头特写", text:"磁头需要移动到目标磁道上方。两条磁道的编号相差越大，需要跨过的磁道就越多。"},
  {key:"surface", label:"盘面", text:"同心圆代表磁道。到达目标磁道后，还要等所需的扇区转到磁头下方。"}
] as const;
const shot = ref<typeof views[number]["key"]>("wide");
const start=ref(12), track=ref(40), failed=ref(false);
const state=computed<DiskSceneState>(()=>({
  mode:"seek",surfaces:4,tracksPerSurface:100,sectorsPerTrack:12,selectedSurface:0,
  selectedTrack:track.value,selectedSector:2,rotationRadians:0,phase:"idle",exploded:false,seekFromTrack:start.value
}));
onMounted(()=>{ document.title="磁头怎样找到照片？ · OS 智学伴"; });
</script>

<template>
  <main class="lens" :class="{arrive:mode==='immersive'}" aria-labelledby="lens-title">
    <RouterLink to="/welcome">← 回到微缩电脑</RouterLink>
    <h1 id="lens-title">磁头怎样找到照片？</h1>
    <div class="lens-work">
      <div>
        <div class="views" v-if="!failed" role="group" aria-label="切换镜头">
          <button v-for="v in views" :key="v.key" :aria-pressed="shot===v.key" @click="shot=v.key">{{ v.label }}</button>
        </div>
        <DiskScene3D v-if="!failed" :state="state" :shot="shot" :motion="mode!=='focus'" @unavailable="failed=true" />
        <div v-else class="sketch">
          <p>当前设备使用平面图。蓝圈是起点，橙圈是目标。</p>
          <svg viewBox="0 0 320 245" role="img" aria-label="起始磁道和目标磁道示意">
            <circle cx="160" cy="120" r="112" fill="#edf0ff" stroke="#24293b" stroke-width="2"/>
            <circle v-for="i in 10" :key="i" cx="160" cy="120" :r="25+8*i" fill="none" stroke="#bdc4dd"/>
            <circle cx="160" cy="120" r="23" fill="white" stroke="#313545"/>
            <circle cx="160" cy="120" :r="108-start*.8" fill="none" stroke="#304ed5" stroke-width="3"/>
            <circle cx="160" cy="120" :r="108-track*.8" fill="none" stroke="#e47738" stroke-width="4"/>
          </svg>
        </div>
      </div>
      <aside>
        <span class="kicker">机械硬盘 · 寻道</span>
        <h2>从 {{start}} 道到 {{track}} 道</h2>
        <p aria-live="polite">{{ views.find(v=>v.key===shot)?.text }}</p>
        <label>目标磁道 <output>{{track}}</output>
          <input v-model.number="track" type="range" min="0" max="99" step="1" aria-label="目标磁道">
        </label>
        <div class="ends"><span>0 · 外圈</span><span>99 · 内圈</span></div>
        <div class="readout">跨过 <strong>{{Math.abs(track-start)}}</strong> 条磁道</div>
        <button class="next" @click="start=track" :disabled="start===track">把这里设为起点</button>
        <button @click="start=12;track=40;shot='wide'">重来</button>
      </aside>
    </div>
  </main>
</template>

<style scoped>
.lens{width:min(1200px,calc(100% - 80px));margin:0 auto;padding:38px 0 80px;color:#232335}
.lens a{color:#324bca;font-weight:600;text-decoration:none}
.lens h1{font-size:clamp(31px,4vw,52px);margin:19px 0 32px;letter-spacing:-.045em;line-height:1.3}
.lens-work{display:grid;grid-template-columns:minmax(0,1.88fr) minmax(300px,1fr);gap:clamp(24px,3vw,54px);align-items:center}
.views{display:flex;gap:8px;margin-bottom:15px}
.lens button{font-size:15px;line-height:1.4;min-height:43px;border-radius:11px;color:#29293a;background:white;border:1px solid #dcddd8;padding:8px 17px;box-shadow:none;cursor:pointer;font-weight:600}
.lens button[aria-pressed=true]{background:#d9f45c;box-shadow:0 2px #29293a;border-color:#29293a}
.lens aside{border-radius:24px;background:white;padding:clamp(18px,2.3vw,34px);border:1px solid #e0e1dc}
.kicker,.ends{font-size:14px;color:#52566b}
.lens h2{font-size:clamp(22px,2vw,30px);margin:12px 0}
.lens p{line-height:1.8;color:#50556a;font-size:16px;margin:10px 0 22px;min-height:5.4em}
.lens label{font-weight:650;color:#232335;display:block}
.lens output{float:right;color:#344cd5;font-variant-numeric:tabular-nums}
.lens input{padding:0;display:block;width:100%;margin:0;accent-color:#344cd5;height:42px;cursor:ew-resize}
.ends{display:flex;justify-content:space-between}
.readout{margin:20px 0;font-size:17px}.readout strong{font-size:38px;color:#314dce;margin:0 4px;font-variant-numeric:tabular-nums}
.lens .next{color:white;background:#334ed8;margin-right:9px}
.lens button:disabled{opacity:.6;cursor:default}
.sketch svg{width:100%;max-height:380px}
@media(prefers-reduced-motion:no-preference){.arrive .lens-work{animation:arrive .42s cubic-bezier(.18,.72,.3,1)}}
@keyframes arrive{from{opacity:.4;transform:translateY(8px) scale(.99)}}
@media(max-width:860px){.lens{width:calc(100% - 32px);padding:24px 0 40px}.lens-work{grid-template-columns:100%;gap:18px}.lens h1{margin:10px 0 20px}.lens p{min-height:0}.lens button{padding:8px 13px}.views button{flex:auto}.lens aside{border-radius:17px}}
</style>
