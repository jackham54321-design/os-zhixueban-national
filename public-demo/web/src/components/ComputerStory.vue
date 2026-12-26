<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, useId, watch } from "vue";
import { useMotionMode } from "../motionStudio";
import type { createMiniComputer } from "../visuals/miniComputer";

const mode = useMotionMode();
const traceId = useId();
const parts = [
  { key:"disk", title:"磁盘", color:"#ffac85", copy:"照片文件保存在磁盘里。如果内存里还没有这张照片，系统就安排读取它的数据。" },
  { key:"ram", title:"内存", color:"#65e6bb", copy:"读出的文件数据先放进内存。程序可以取用这些数据，不必每次都去读磁盘。" },
  { key:"cpu", title:"CPU", color:"#d9f45c", copy:"在这个例子里，CPU 执行看图程序的解码指令，把压缩数据还原为像素。" }
] as const;
type Part = typeof parts[number]["key"] | "all";
const focus = ref<Part>("all"), split = ref(false), playing = ref(false), progress = ref(-1);
const stage = computed(() => progress.value < 0 ? focus.value : progress.value < .33 ? "disk" : progress.value < .68 ? "ram" : "cpu");
const complete = computed(()=> progress.value===1 || (mode.value==="focus" && focus.value==="cpu"));
const copy = computed(() => parts.find(p => p.key === stage.value)?.copy ?? "假设照片还没读入内存。点开文件，跟着一段数据走过磁盘、内存和 CPU。");
const canvas = ref<HTMLCanvasElement>(), failed = ref(false), ready = ref(false);
let scene: ReturnType<typeof createMiniComputer> | undefined;
let frame=0, last=0, clock=0, yaw=0, pitch=0, visible=false, loading=false, disposed=false;
let idleTimer:number|undefined;
let resize:ResizeObserver | undefined, observer:IntersectionObserver | undefined;
let drag: {id:number; x:number; y:number; yaw:number; pitch:number; moved:boolean} | undefined;
function canDraw(){ return !disposed && visible && !document.hidden; }
function schedule(){
  window.clearTimeout(idleTimer);
  if(!canDraw() || frame) return;
  if(!scene && !failed.value) { void load(); return; }
  if(scene || playing.value) frame=requestAnimationFrame(draw);
}
async function load(){
  if(loading || disposed) return;
  loading=true;
  try {
    const {createMiniComputer}=await import("../visuals/miniComputer");
    if(!canDraw() || !canvas.value) return;
    scene=createMiniComputer(canvas.value);
    schedule();
  } catch { fallback(); } finally {loading=false;}
}
function fallback(){
  failed.value=true; ready.value=false;
  scene?.dispose(); scene=undefined; schedule();
}
function draw(now:number){
  frame=0;
  if(!canDraw()) return;
  const dt=last?Math.min(.25,(now-last)/1000):0;
  if(progress.value<0 || playing.value) clock+=dt;
  last=now;
  if(playing.value){
    progress.value=Math.min(1,progress.value+dt/9);
    if(progress.value>=1) playing.value=false;
  }
  const el=canvas.value;
  let pending=false;
  if(scene && el && el.clientWidth && el.clientHeight){
    try {
      const immersive=mode.value==="immersive";
      const flow = progress.value;
      const orbit = immersive && !drag && focus.value==="all" ? .095*Math.sin(clock*.65) : 0;
      pending=scene.render({width:el.clientWidth,height:el.clientHeight,
        dpr:Math.min(devicePixelRatio||1,el.clientWidth<500?1.5:2),focus:focus.value,split:split.value,
        yaw:yaw+orbit, pitch,time:clock,guided:immersive,
        flow:flow<0 ? -1 : Math.min(1,flow/.84),delta:dt||1/60,motion:mode.value!=="focus"});
      ready.value=true;
    } catch { fallback(); }
  }
  if(playing.value) schedule();
  else if(scene && mode.value==="immersive" && focus.value==="all" && !drag && progress.value<0) {
    idleTimer=window.setTimeout(schedule,32);
  } else if(pending) schedule();
  else last=0;
}
function refresh(){
  if(!canDraw()) { window.clearTimeout(idleTimer); cancelAnimationFrame(frame); frame=last=0; }
  else schedule();
}
function choose(part:Part) {
  playing.value=false; progress.value=-1;
  focus.value=part; yaw=pitch=0; schedule();
}
function reset(){split.value=false; choose("all");}
function togglePlay(){
  if(mode.value==="focus"){
    const order:Part[]=["all","disk","ram","cpu"];
    choose(order[(order.indexOf(focus.value)+1)%order.length]); return;
  }
  if(progress.value < 0 || progress.value===1) { focus.value="all"; yaw=pitch=0; progress.value=0; }
  playing.value=!playing.value; schedule();
}
function pointerDown(e:PointerEvent){
  if(!e.isPrimary || e.button!==0) return;
  if(mode.value==="immersive" && focus.value==="all") yaw+=.095*Math.sin(clock*.65);
  drag={id:e.pointerId,x:e.clientX,y:e.clientY,yaw,pitch,moved:false};
  canvas.value?.setPointerCapture(e.pointerId);
}
function move(e:PointerEvent){
  if(!drag || e.pointerId!==drag.id) return;
  const dx=e.clientX-drag.x,dy=e.clientY-drag.y;
  if(!drag.moved && Math.hypot(dx,dy)<6) return;
  drag.moved=true; yaw=drag.yaw+dx*.009;
  if(e.pointerType!=="touch") pitch=Math.max(-.45,Math.min(.65,drag.pitch+dy*.006));
  schedule();
}
function end(e:PointerEvent){
  if(!drag || e.pointerId!==drag.id) return;
  if(!drag.moved && e.type==="pointerup" && scene && canvas.value){
    const box=canvas.value.getBoundingClientRect();
    const part=scene.pick(e.clientX-box.left,e.clientY-box.top);
    if(part) choose(part);
  }
  if(mode.value==="immersive" && focus.value==="all") yaw-=.095*Math.sin(clock*.65);
  drag=undefined; schedule();
}
watch(mode, () => {
  if(mode.value==="focus" && progress.value>=0) choose(stage.value);
  schedule();
});
function measureVisibility() {
  const bounds = canvas.value?.getBoundingClientRect();
  visible = !!bounds && bounds.bottom > 0 && bounds.top < window.innerHeight && bounds.width > 0;
  refresh();
}
onMounted(()=>{
  if(!canvas.value) return;
  if (typeof ResizeObserver === "function") {
    resize=new ResizeObserver(schedule);
    resize.observe(canvas.value);
  } else window.addEventListener("resize", schedule);
  if (typeof IntersectionObserver === "function") {
    observer=new IntersectionObserver(entries=>{ visible=!!entries.at(-1)?.isIntersecting; refresh(); });
    observer.observe(canvas.value);
  } else {
    window.addEventListener("scroll", measureVisibility, { capture:true, passive:true });
    window.addEventListener("resize", measureVisibility);
    measureVisibility();
  }
  document.addEventListener("visibilitychange",refresh);
});
onBeforeUnmount(()=>{
  disposed=true; window.clearTimeout(idleTimer); cancelAnimationFrame(frame); resize?.disconnect(); observer?.disconnect();
  window.removeEventListener("resize", schedule);
  window.removeEventListener("resize", measureVisibility);
  window.removeEventListener("scroll", measureVisibility, true);
  document.removeEventListener("visibilitychange",refresh); scene?.dispose();
});
</script>

<template>
  <section class="story" :class="{ still: mode==='focus', immersive:mode==='immersive' }">
    <div class="story-intro">
      <div class="story-tag"><i></i>操作系统实验室</div>
      <h1 id="public-title">打开一张照片，<br>电脑在<em>忙什么</em>？</h1>
    </div>
    <div class="bench">
      <div class="model" :class="{ transmitting:playing }">
        <svg v-if="mode==='immersive' && ready && focus==='all'" class="traces" viewBox="0 0 600 400" aria-hidden="true" fill="none">
          <g stroke-linecap="round" stroke-linejoin="round" stroke-width="2.2">
            <path :id="traceId+'inlet'" d="M14 176h43l42-42h88l32-32h61" stroke="#a59be9"/>
            <path :id="traceId+'outlet'" d="M330 276h82l24-24h47l34-34h58" stroke="#48bfa6"/>
            <g class="charge" stroke-width="4">
              <use :href="'#'+traceId+'inlet'" style="color:#5034d8"/><use :href="'#'+traceId+'outlet'" style="color:#008169"/>
            </g>
            <circle cx="14" cy="176" r="6" fill="#c0b1ff" stroke="#514999"/>
            <circle cx="575" cy="218" r="6" fill="#84f4cf" stroke="#267766"/>
          </g>
        </svg>
        <canvas ref="canvas" aria-label="微缩计算机，拖动旋转，点选磁盘、内存或 CPU" tabindex="0"
          @pointerdown="pointerDown" @pointermove="move" @pointerup="end" @pointercancel="end" @lostpointercapture="end"
          @keydown.left.prevent="yaw-=.2; schedule()" @keydown.right.prevent="yaw+=.2; schedule()" @keydown.home.prevent="reset"
          @webglcontextlost.prevent="fallback" />
        <div v-if="!ready" class="diagram" :role="failed?'group':'status'">
          <template v-if="failed"><span v-for="p in parts" :key="p.key" :style="{background:p.color,opacity:stage===p.key||stage==='all'?1:.55}">{{p.title}}</span></template>
          <template v-else>正在组装电脑…</template>
        </div>
      </div>
      <div class="bench-tools" v-if="!failed">
        <button @click="split=!split;schedule()" :aria-pressed="split">
          <svg viewBox="0 0 24 24"><path d="m2 7 10-5 10 5-10 5zM2 12l10 5 10-5M2 17l10 5 10-5"/></svg>{{ split?'合拢':'拆开' }}</button>
        <span>拖动旋转 · 点选部件</span>
        <button @click="reset"><svg viewBox="0 0 24 24"><path d="M4 4v6h6M4 10a8 8 0 1 1 1 7"/></svg>复位</button>
      </div>
    </div>
    <div class="story-detail">
      <div class="parts" aria-label="查看数据途经的部件">
        <template v-for="(p,i) in parts" :key="p.key">
          <svg v-if="i" viewBox="0 0 22 14"><path d="M1 7h19m-6-6 6 6-6 6"/></svg>
          <button :style="{'--part':p.color}" :aria-pressed="stage===p.key" @click="choose(p.key)"><i></i>{{p.title}}</button>
        </template>
      </div>
      <div class="story-caption" aria-live="polite">
        <template v-if="complete">
          <svg class="photo" role="img" aria-label="解码完成的湖畔日落像素画" viewBox="0 0 40 32" shape-rendering="crispEdges">
            <path fill="#a4b4ff" d="M0 0h40v32H0z"/><path fill="#f9bbab" d="M0 10h40v22H0z"/>
            <path fill="#ffef8c" d="M25 5h5v1h2v2h1v5h-1v2h-2v1h-5v-1h-2v-2h-1V8h1V6h2z"/>
            <path fill="white" d="M4 6h3V4h5v1h2v2h5v1H4z"/>
            <path fill="#7369b2" d="M0 15h5v-2h3v-2h2V9h3v2h2v2h3v2h4v2h11v-3h4v-2h3v18H0z"/>
            <path fill="#b5e9dc" d="M0 19h40v13H0z"/><path fill="#fffcce" d="M23 19h9v1h-9zm3 2h5v1h-5zm-2 2h4v1h-4z"/>
            <path fill="#367e6f" d="M0 13h2v2h3v2h3v2h6v2h6v1H0zm40 6h-3v3h-3v3h-6v2h-4v2h-9v3h25z"/>
            <path fill="#20284f" d="M0 25h3v-7h1v-3h1v3h1v6h4v-3h1v3h1v3h5v2h4v3H0z"/>
          </svg>
          <p>照片解码完成。CPU 把文件里的压缩数据还原成了像素。</p>
        </template>
        <p v-else>{{ copy }}</p>
      </div>
      <div class="actions">
        <button class="run" @click="togglePlay">
          <svg viewBox="0 0 20 20" fill="currentColor"><path :d="playing?'M4 3h4v14H4zM12 3h4v14h-4z':'M4 2 18 10 4 18Z'"/></svg>
          {{mode==='focus' ? (focus==='cpu'?'回到全景':'查看下一步') : playing?'暂停演示':progress===1?'再看一遍':progress>0?'继续演示':'播放数据流'}}
          <span v-if="progress>=0" :style="{transform:'scaleX('+progress+')'}"></span>
        </button>
        <RouterLink to="/lab/disk">观察磁头 <span aria-hidden="true">↗</span></RouterLink>
      </div>
    </div>
  </section>
</template>

<style scoped>
.story { display:grid;grid-template-columns: 43% 57%;grid-template-rows:1fr auto 1fr; padding:clamp(34px,4.4vw,68px) 0; align-items:center; border-bottom:1px solid #dedfd9; color:#202136; }
.story-intro{grid-row:1;align-self:end}
.story-detail{grid-row:2/4;align-self:start;max-width:430px}
.story-tag,.parts,.actions,.bench-tools,.story button,.actions a {display:flex;align-items:center}
.story-tag {gap:10px;color:#354ed4;font-size:16px;font-weight:650}
.story-tag i {width:17px;height:17px;background:#d9f45c;border:2px solid #25263a;border-radius:5px;box-shadow:3px 3px #232337;transform:rotate(-10deg)}
.story h1 {font-size:clamp(38px,4.55vw,67px);font-weight:850;letter-spacing:-.057em;line-height:1.26;margin:23px 0 29px;white-space:nowrap}
.story em {position:relative;font-style:normal;color:#334fda;isolation:isolate}
.story em:after {content:"";position:absolute;bottom:3%;height:23%;left:0;right:0;background:#d9f45c;z-index:-1;transform:rotate(-2deg);border-radius:50% 8% 48% 8%}
.story button,.story a {font:inherit;font-weight:620;color:inherit;min-height:42px;padding:0 14px;background:white;border-radius:13px;border:1px solid #dedfd9;box-shadow:none;cursor:pointer;text-decoration:none;justify-content:center;gap:8px}
.story svg {width:19px;height:19px}
.story svg:not([fill]){fill:none;stroke:currentColor;stroke-width:1.8;stroke-linejoin:round;stroke-linecap:round}
.parts{gap:10px;white-space:nowrap;font-size:15px}
.parts>svg{color:#818599}
.parts i{width:11px;height:11px;border-radius:4px;background:var(--part);box-shadow:inset 0 0 0 1px #20213627}
.parts button[aria-pressed=true]{background:var(--part);border-color:#232337;box-shadow:0 3px #232337}
.parts button[aria-pressed=true] i{background:#232337}
.story-detail p {font-size:17px;line-height:1.85;margin:22px 0 26px;color:#515468;min-height:3.7em;text-wrap:pretty}
.actions{gap:24px}
.story .run {isolation:isolate;position:relative;height:54px;min-width:154px;overflow:hidden;color:#fff;background:#334ed8;border:0;box-shadow:0 4px #1e329d;font-size:17px}
.run span {position:absolute;inset:0;background:#13298e;z-index:-1;transform-origin:left}
.story .actions a{padding:0;color:#3046c1;background:transparent;border:0}
.story-caption{display:flex;align-items:center;gap:18px}
.story .photo{width:73px;height:auto;flex:none;border:4px solid white;outline:1px solid #25263933;border-radius:5px;transform:rotate(-6deg);box-shadow:0 5px 8px #26293821}
.story .photo+p{font-size:16px;min-height:3.94em}
.actions a span {font-size:21px}
.bench {grid-area:1/2/4/3;min-width:0;position:relative}
.model{position:relative;width:100%;aspect-ratio:1.49}
.story .model .traces{position:absolute;inset:0;width:100%;height:100%;pointer-events:none}
.model .charge{stroke-dasharray:16 330;opacity:0}
.story.still .model:before,.story.still em:after{display:none}
.story.still .story-tag i{box-shadow:none;transform:none;background:#d1dbff}
.story.still .run,.story.still .parts button{box-shadow:none}
.story.still .parts button[aria-pressed=true]{background:white;border-color:#394fbe;color:#2e46b7}
.story.still .parts button[aria-pressed=true] i{background:var(--part)}
.model:before{content:"";position:absolute;inset:0;background:radial-gradient(#bcb9a8 1px,transparent 1.4px) center/17px 17px;mask-image:radial-gradient(ellipse,#000 15%,transparent 72%);pointer-events:none}
.model canvas{width:100%;height:100%;position:absolute;inset:0;touch-action:pan-y pinch-zoom;cursor:grab}
.model canvas:active{cursor:grabbing}
.bench-tools{gap:21px;justify-content:center;color:#606476;font-size:13px}
.bench-tools button{min-height:40px;font-size:14px;color:#25243a}
.bench-tools button[aria-pressed=true]{background:#e4dcff}
.diagram{position:absolute;inset:0;display:flex;align-items:center;justify-content:center;gap:12px;color:#54586c}
.diagram span{padding:22px 12px;border-radius:13px;box-shadow:0 6px #25263a;font-weight:750;color:#25263a}
.diagram span+span:before{content:"→";margin-left:-25px;margin-right:9px}
.story :focus-visible {outline:3px solid #3655ef;outline-offset:4px}
@media(prefers-reduced-motion:no-preference){
 .story:not(.still) button {transition:transform .18s ease,box-shadow .18s ease,background .22s}
 .story:not(.still) button:hover {transform:translateY(-2px)}
 .story:not(.still) button:active {transform:translateY(2px)}
 .story:not(.still) .photo{animation:develop .55s cubic-bezier(.18,.9,.3,1.22)}
 .story.immersive .model:before{animation:breathe 5s ease-in-out infinite alternate}
 .story.immersive .story-tag i{animation:tilt 3.2s ease-in-out infinite alternate}
 .story.immersive .transmitting .charge{opacity:1;animation:send 1.4s linear infinite}
 .story.immersive .parts button[aria-pressed=true] i{animation:tick .44s cubic-bezier(.2,.85,.42,1.35)}
 .story.immersive .run:after{content:"";position:absolute;inset:0;pointer-events:none;transform:translateX(-115%);background:linear-gradient(112deg,transparent 30%,#ffffff42 50%,transparent 70%)}
 .story.immersive .run:is(:hover,:focus-visible):after{animation:shine .66s ease-out}
}
@keyframes send{to{stroke-dashoffset:-346}}
@keyframes tick{from{transform:rotate(-90deg) scale(.55)}65%{transform:rotate(16deg) scale(1.3)}}
@keyframes shine{to{transform:translateX(115%)}}
@keyframes develop {from{opacity:0;transform:translateY(6px) scale(.68) rotate(8deg)}}
@keyframes breathe{from{opacity:.55}to{opacity:1;transform:scale(.97)}}
@keyframes tilt{to{transform:translateY(-4px) rotate(12deg)}}
@media(max-width:1010px){
 .story{grid-template-columns:46% 54%;grid-template-rows:auto auto}
 .story-detail{padding-right:12px}
 .story-detail p{font-size:16px;min-height:5.55em}
 .parts{gap:6px}.parts button{padding:0 10px}
 .story h1{font-size:4.95vw}
}
@media(max-width:780px){
 .story{display:flex;flex-direction:column;align-items:stretch;gap:10px;padding:28px 0 36px}
 .story-intro{align-self:stretch}
 .story-tag{font-size:14px}.story h1{font-size:clamp(32px,9.4vw,48px);margin:14px 0 0}
 .model{aspect-ratio:1.38;max-height:370px}
 .bench-tools{gap:12px;font-size:12px}.bench-tools button{padding:0 10px;min-height:38px}
 .story-detail{max-width:none;padding:0;margin-top:10px}
 .parts{justify-content:space-between;gap:5px}.parts button{flex:1;font-size:14px}
 .story-detail p{min-height:0;margin:15px 0 20px;line-height:1.7}
 .story .photo+p{min-height:0}.story-caption{gap:12px}.story .photo{width:56px}
 .actions{gap:20px}
}
</style>
