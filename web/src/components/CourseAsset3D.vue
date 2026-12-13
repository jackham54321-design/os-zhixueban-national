<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, watch } from "vue";
import { bridgeAssetKey,type CourseAssetState,type ThreadId } from "../courseAssetBridge";
import type { AssetFrame, BenchCamera, createCourseRenderer } from "../visuals/courseAssets3d";
import type { BridgePlayback, CopyPlayback, FaultPlayback, IoPlayback, LinkingPlayback } from "../visuals/courseAssetModels";
import copy from "../data/courseAssetCopy.json";
import diskCopy from "../data/disk3dCopy.json";

const props=withDefaults(defineProps<{state:CourseAssetState;active?:boolean;motion?:boolean}>(),{active:true,motion:true});
const emit=defineEmits<{unavailable:[];"copy-playback":[value:CopyPlayback|null];"io-playback":[value:IoPlayback|null];
  "fault-playback":[value:FaultPlayback|null];"linking-playback":[value:LinkingPlayback|null];"bridge-playback":[value:BridgePlayback|null];"lesson-action":[value:ThreadId]}>();
const stage=ref<HTMLElement|null>(null),canvas=ref<HTMLCanvasElement|null>(null),canvasKey=ref(0);
const ready=ref(false),exploded=ref(false),lookingDown=ref(false),dragging=ref(false),selection=ref("");
const sample=shallowRef<AssetFrame>({more:false,parts:[],selected:"",pin:null});
const detail=computed(()=>sample.value.parts.find(p=>p.id===selection.value));
function overview():BenchCamera{
  if(props.state.topic==="address-homework")return {yaw:.11,elevation:.91,zoom:1};
  if(props.state.topic==="file-linked")return {yaw:.13,elevation:.80,zoom:1};
  if(props.state.topic==="storage-hierarchy")return {yaw:.115,elevation:.88,zoom:1};
  if(props.state.topic==="io-control")return {yaw:.105,elevation:.93,zoom:1};
  if(props.state.topic==="process-thread")return {yaw:.085,elevation:.84,zoom:1};
  if(props.state.topic==="page-fault-interrupt")return {yaw:.08,elevation:.96,zoom:1};
  if(props.state.topic==="linking-modes")return {yaw:.11,elevation:.94,zoom:1};
  if(props.state.topic==="bridge")return {yaw:.22,elevation:.52,zoom:1};
  return {yaw:.34,elevation:.59,zoom:1};
}
const camera=ref<BenchCamera>(overview());
let render:ReturnType<typeof createCourseRenderer>|undefined;
let mounted=false,intersects=false,failed=false,loading=false,epoch=0;
let raf:number|undefined,timeout:number|undefined,resize:ResizeObserver|undefined,observer:IntersectionObserver|undefined,reduced:MediaQueryList|undefined;
let finger:{id:number;x:number;y:number;touch:boolean;drag:boolean}|undefined;
let playback:CopyPlayback|null=null;
let ioPlayback:IoPlayback|null=null;
let faultPlayback:FaultPlayback|null=null;
let linkingPlayback:LinkingPlayback|null=null;
let linkingFrameKey="";
let bridgeFrameKey="",bridgePlayback:BridgePlayback|null=null;
function publishBridge(value:BridgePlayback|null,force=false){
  if(!force&&(value===bridgePlayback||value&&bridgePlayback&&value.key===bridgePlayback.key&&value.kind===bridgePlayback.kind&&value.walker===bridgePlayback.walker))return;
  bridgePlayback=value;emit("bridge-playback",value);
}
function publishLinking(value:LinkingPlayback|null,force=false){
  if(!force&&(value===linkingPlayback||value&&linkingPlayback&&value.mode===linkingPlayback.mode&&value.step===linkingPlayback.step
    &&value.kind===linkingPlayback.kind&&value.modules.join()===linkingPlayback.modules.join()))return;
  linkingPlayback=value;emit("linking-playback",value);
}
function publishFault(value:FaultPlayback|null){
  if(value===faultPlayback||value&&faultPlayback&&value.mode===faultPlayback.mode&&value.step===faultPlayback.step&&value.page===faultPlayback.page)return;
  faultPlayback=value;emit("fault-playback",value);
}
function publishIo(value:IoPlayback|null){
  if(value===ioPlayback||value&&ioPlayback&&value.mode===ioPlayback.mode&&value.step===ioPlayback.step&&value.delivered===ioPlayback.delivered)return;
  ioPlayback=value;emit("io-playback",value);
}
function publishCopy(value:CopyPlayback|null){
  if(value===playback||value&&playback&&value.mode===playback.mode&&value.step===playback.step&&value.target===playback.target)return;
  playback=value;emit("copy-playback",value);
}
function enabled(){return mounted&&!failed&&props.active&&intersects&&!document.hidden&&!!stage.value?.clientWidth&&!!stage.value?.clientHeight;}
function motion(){return props.motion&&!reduced?.matches;}
function releasePointer(){
  const old=finger;finger=undefined;dragging.value=false;
  if(old&&canvas.value?.hasPointerCapture?.(old.id))canvas.value.releasePointerCapture(old.id);
}
function clearGPU(){
  publishCopy(null);publishIo(null);publishFault(null);
  publishLinking(null,!!linkingFrameKey||props.state.topic==="linking-modes"&&!!(render||loading));linkingFrameKey="";
  publishBridge(null,!!bridgeFrameKey||props.state.topic==="bridge"&&!!(render||loading));bridgeFrameKey="";
  ++epoch;window.clearTimeout(timeout);timeout=undefined;loading=false;
  if(raf!==undefined)cancelAnimationFrame(raf);raf=undefined;releasePointer();
  const old=render;render=undefined;ready.value=false;
  if(old){old.dispose();canvasKey.value++;}
}
function unavailable(){
  if(failed||!mounted)return;failed=true;clearGPU();emit("unavailable");
}
function lost(event:Event){event.preventDefault();if(render&&event.target===canvas.value)unavailable();}
async function openEngine(){
  if(loading)return;loading=true;const attempt=++epoch;
  timeout=window.setTimeout(()=>{if(epoch===attempt)unavailable();},15_000);
  try{
    const module=await import("../visuals/courseAssets3d");await nextTick();
    if(epoch!==attempt||!enabled()||!canvas.value)return;
    render=module.createCourseRenderer(canvas.value,props.state);
    render.select(selection.value);render.setExploded(exploded.value,false,0);
    invalidate();
  }catch{if(attempt===epoch)unavailable();}
  finally{if(attempt===epoch){window.clearTimeout(timeout);timeout=undefined;loading=false;}}
}
function invalidate(){
  if(!enabled()){if(render||loading||raf!==undefined)clearGPU();return;}
  if(!render){void openEngine();return;}
  if(raf!==undefined)return;
  raf=requestAnimationFrame(now=>{
    raf=undefined;if(!enabled()||!render||!stage.value){if(render||loading)clearGPU();return;}
    try{
      render.update(props.state,motion(),now);
      render.setExploded(exploded.value,motion(),now);
      const output=render.frame(stage.value.clientWidth,stage.value.clientHeight,camera.value);
      publishCopy(output.copyPlayback??null);
      publishIo(output.ioPlayback??null);
      publishFault(output.faultPlayback??null);
      const linkKey=props.state.topic==="linking-modes"?props.state.mode+"|"+props.state.step:"";
      publishLinking(output.linkingPlayback??null,!!linkKey&&linkKey!==linkingFrameKey);linkingFrameKey=linkKey;
      const bridgeKey=props.state.topic==="bridge"?bridgeAssetKey(props.state):"";
      publishBridge(output.bridgePlayback??null,!!bridgeKey&&bridgeKey!==bridgeFrameKey);bridgeFrameKey=bridgeKey;
      sample.value=output;selection.value=output.selected;ready.value=true;
      if(camera.value.focusId&&!output.parts.some(p=>p.id===camera.value.focusId))camera.value.focusId=undefined;
      if(output.more)invalidate();
    }catch{unavailable();}
  });
}
function choose(id:string){render?.select(id);selection.value=id;if(camera.value.focusId)camera.value.focusId=id||undefined;
  if(props.state.topic==="process-thread"&&/^thread-(P1|P2|Q1|Q2)$/.test(id)){
    const thread=id.slice(7) as ThreadId;if(thread!==props.state.selected)emit("lesson-action",thread);
  }
  invalidate();
}
function focus(){if(selection.value){
  camera.value.focusId=selection.value;camera.value.zoom=1;
  if(props.state.topic==="storage-hierarchy"&&selection.value==="hdd-electronics"){
    camera.value.elevation=-.84;lookingDown.value=false;
  }
  invalidate();
}}
function zoom(delta:number){camera.value.zoom=Math.max(.75,Math.min(1.9,Math.round((camera.value.zoom+delta)*100)/100));invalidate();}
function reset(){camera.value=overview();lookingDown.value=false;invalidate();}
function top(){lookingDown.value=!lookingDown.value;camera.value.elevation=lookingDown.value?Math.PI/2:overview().elevation;camera.value.yaw=lookingDown.value?0:overview().yaw;invalidate();}
function orbit(dx:number,dy:number){lookingDown.value=false;camera.value.yaw-=dx*.008;
  const minimum=props.state.topic==="storage-hierarchy"||props.state.topic==="io-control"?-1.44:.12;
  camera.value.elevation=Math.max(minimum,Math.min(1.44,camera.value.elevation+dy*.007));invalidate();
}
function down(e:PointerEvent){
  if(!ready.value||!e.isPrimary||e.button!==0||finger)return;
  finger={id:e.pointerId,x:e.clientX,y:e.clientY,touch:e.pointerType==="touch",drag:false};
  if(!finger.touch)canvas.value?.setPointerCapture(e.pointerId);
}
function move(e:PointerEvent){
  if(!finger||finger.id!==e.pointerId)return;const dx=e.clientX-finger.x,dy=e.clientY-finger.y;
  if(!finger.drag){
    if(Math.max(Math.abs(dx),Math.abs(dy))<6)return;
    if(finger.touch&&Math.abs(dy)>Math.abs(dx)){releasePointer();return;}
    finger.drag=true;dragging.value=true;canvas.value?.setPointerCapture(e.pointerId);
  }
  finger.x=e.clientX;finger.y=e.clientY;orbit(dx,finger.touch?0:dy);
}
function up(e:PointerEvent){
  if(!finger||finger.id!==e.pointerId)return;
  if(!finger.drag&&render&&canvas.value){
    const r=canvas.value.getBoundingClientRect();choose(render.pick(e.clientX-r.left,e.clientY-r.top));
  }
  releasePointer();
}
function cancel(e:PointerEvent){if(finger?.id===e.pointerId)releasePointer();}
function key(e:KeyboardEvent){
  if(!ready.value)return;
  switch(e.key){
    case "ArrowLeft":orbit(-19,0);break;case "ArrowRight":orbit(19,0);break;
    case "ArrowUp":orbit(0,16);break;case "ArrowDown":orbit(0,-16);break;
    case "+":case "=":zoom(.20);break;case "-":zoom(-.20);break;case "Home":reset();break;
    case "Enter":focus();break;default:return;
  }e.preventDefault();
}
function measure(){
  const box=stage.value?.getBoundingClientRect();
  intersects=!!box&&box.right>0&&box.bottom>0&&box.left<innerWidth&&box.top<innerHeight;invalidate();
}
watch(()=>props.state,invalidate,{deep:true});watch(()=>props.active,invalidate);watch(()=>props.motion,invalidate);
onMounted(()=>{
  mounted=true;if(!stage.value)return;
  reduced=window.matchMedia?.("(prefers-reduced-motion: reduce)");reduced?.addEventListener?.("change",invalidate);
  document.addEventListener("visibilitychange",invalidate);
  if(typeof ResizeObserver==="function"){resize=new ResizeObserver(invalidate);resize.observe(stage.value);}
  else window.addEventListener("resize",invalidate);
  if(typeof IntersectionObserver==="function"){
    observer=new IntersectionObserver(entries=>{intersects=entries.at(-1)?.isIntersecting??false;invalidate();});observer.observe(stage.value);
  }else{window.addEventListener("scroll",measure,{capture:true,passive:true});window.addEventListener("resize",measure);measure();}
});
onBeforeUnmount(()=>{
  mounted=false;clearGPU();resize?.disconnect();observer?.disconnect();
  document.removeEventListener("visibilitychange",invalidate);reduced?.removeEventListener?.("change",invalidate);
  window.removeEventListener("scroll",measure,true);window.removeEventListener("resize",measure);window.removeEventListener("resize",invalidate);
});
</script>

<template>
  <div class="bench-inspector">
    <div ref="stage" class="bench-stage" :class="{'is-dragging':dragging,'is-hardware':['storage-hierarchy','io-control','process-thread','page-fault-interrupt','linking-modes','bridge'].includes(state.topic)}">
      <canvas :key="canvasKey" ref="canvas" tabindex="0" role="img"
        aria-label="可互动三维实验台。方向键旋转，加减键缩放，Home 键复位。"
        @pointerdown="down" @pointermove="move" @pointerup="up" @pointercancel="cancel" @lostpointercapture="cancel"
        @keydown="key" @webglcontextlost="lost" />
      <span v-if="!ready" class="bench-loading" role="status">{{ copy.loading }}</span>
      <span v-if="ready && detail && sample.pin" class="bench-pin" aria-hidden="true"
        :style="{left:sample.pin.x+'px',top:sample.pin.y+'px'}">{{ detail.label }}</span>
      <template v-if="ready && sample.banks">
        <svg class="bench-leaders" aria-hidden="true">
          <path v-if="sample.selectionCorners" class="hardware-selection" :d="sample.selectionCorners" />
          <g v-for="bank in sample.banks" :key="bank.id">
            <template v-if="bank.linked!==false">
              <line class="bank-leader" :x1="bank.tipX" :y1="bank.tipY" :x2="bank.x" :y2="bank.y" />
              <circle v-if="bank.level||bank.mechanism" :cx="bank.tipX" :cy="bank.tipY" r="2" />
            </template>
          </g>
          <line v-for="mark in sample.offsets" :key="mark.id" :x1="mark.tipX" :y1="mark.tipY" :x2="mark.x" :y2="mark.y" />
          <line v-if="sample.packet" class="copy-label-leader" :x1="sample.packet.tipX" :y1="sample.packet.tipY" :x2="sample.packet.x" :y2="sample.packet.y" />
          <line v-if="sample.ioCue" class="copy-label-leader" :x1="sample.ioCue.tipX" :y1="sample.ioCue.tipY" :x2="sample.ioCue.x" :y2="sample.ioCue.y" />
          <line v-if="sample.faultCue" class="copy-label-leader" :x1="sample.faultCue.tipX" :y1="sample.faultCue.tipY" :x2="sample.faultCue.x" :y2="sample.faultCue.y" />
          <line v-if="sample.linkingCue" class="copy-label-leader" :x1="sample.linkingCue.tipX" :y1="sample.linkingCue.tipY" :x2="sample.linkingCue.x" :y2="sample.linkingCue.y" />
          <line v-if="sample.bridgeCue" class="copy-label-leader" :x1="sample.bridgeCue.tipX" :y1="sample.bridgeCue.tipY" :x2="sample.bridgeCue.x" :y2="sample.bridgeCue.y" />
        </svg>
        <span v-for="bank in sample.banks" :key="bank.id" class="bench-bank" :data-bank-label="bank.id"
          :class="{'hardware-label':bank.level||bank.mechanism,'has-copy':bank.resident,'is-inspected':bank.inspected}" :data-resident="bank.resident" :data-anchor-visible="bank.linked" :title="bank.mechanism?bank.text:undefined"
          :aria-label="bank.level ? bank.text+(bank.resident?' 已有数据副本':' 暂无数据副本') : undefined"
          :style="{left:bank.x+'px',top:bank.y+'px',width:bank.width ? bank.width+'px' : undefined}">
          <template v-if="bank.level">{{ bank.text.split(' · ')[0] }}<b v-if="bank.resident">D</b></template><span v-else-if="bank.mechanism" class="mechanism-caption">{{ bank.text }}</span><template v-else>{{ bank.text }}</template>
        </span>
        <span v-for="mark in sample.offsets" :key="mark.id" class="bench-offset" :data-byte-marker="mark.id"
          :aria-label="(mark.id==='logical'?'逻辑页偏移 ':mark.id==='block'?'块内偏移 ':'页框偏移 ')+mark.text"
          :style="{left:mark.x+'px',top:mark.y+'px'}">{{ mark.text }}</span>
        <span v-if="sample.packet" class="copy-packet-label" aria-hidden="true" :data-copy-packet="sample.packet.phase"
          :data-source="sample.packet.source" :data-target="sample.packet.target" :data-progress="sample.packet.progress.toFixed(3)"
          :style="{left:sample.packet.x+'px',top:sample.packet.y+'px'}">D</span>
        <span v-if="sample.ioCue" class="copy-packet-label io-cue-label" aria-hidden="true" :data-io-cue="sample.ioCue.kind" :data-stage="sample.ioCue.stage"
          :data-wire="sample.ioCue.wire" :data-units="sample.ioCue.units" :style="{left:sample.ioCue.x+'px',top:sample.ioCue.y+'px'}">{{ sample.ioCue.text }}</span>
        <span v-if="sample.faultCue" class="copy-packet-label io-cue-label" aria-hidden="true" :data-fault-cue="sample.faultCue.kind"
          :data-stage="sample.faultCue.stage" :data-route="sample.faultCue.route" :style="{left:sample.faultCue.x+'px',top:sample.faultCue.y+'px'}">{{ sample.faultCue.text }}</span>
        <span v-if="sample.linkingCue" class="copy-packet-label io-cue-label" aria-hidden="true" :data-linking-cue="sample.linkingCue.kind"
          :data-module="sample.linkingCue.module" :style="{left:sample.linkingCue.x+'px',top:sample.linkingCue.y+'px'}">{{ sample.linkingCue.text }}</span>
        <span v-if="sample.bridgeCue" class="copy-packet-label io-cue-label bridge-walker-cue" aria-hidden="true" :data-bridge-cue="sample.bridgeCue.kind"
          :data-walker="sample.bridgeCue.walker" :data-direction="sample.bridgeCue.direction" :style="{left:sample.bridgeCue.x+'px',top:sample.bridgeCue.y+'px'}">{{ sample.bridgeCue.text }}</span>
      </template>
    </div>
    <div v-if="state.topic==='storage-hierarchy' && ready" class="hardware-path-key"><i aria-hidden="true"></i>本例数据路径</div>
    <div v-if="state.topic==='io-control' && ready" class="hardware-path-key io-path-key"><i aria-hidden="true"></i>数据路径<i class="signal-key" aria-hidden="true"></i>控制 / 通知</div>
    <div v-if="state.topic==='process-thread' && ready" class="hardware-path-key">资源归属示意</div>
    <div v-if="state.topic==='linking-modes' && ready" class="hardware-path-key io-path-key"><i aria-hidden="true"></i>装入<i class="signal-key" aria-hidden="true"></i>调用</div>
    <div v-if="state.topic==='bridge' && ready" class="hardware-path-key bridge-direction-key"><i aria-hidden="true"></i>南→北<i aria-hidden="true"></i>北→南</div>
    <div v-if="state.topic==='page-fault-interrupt' && ready" class="hardware-path-key io-path-key"><template v-if="state.mode!=='external'"><i aria-hidden="true"></i>页调入</template><i class="signal-key" aria-hidden="true"></i>通知 / 返回</div>
    <div class="bench-tools" role="group" aria-label="三维观察方式">
      <button :disabled="!ready" type="button" :aria-pressed="exploded" @click="exploded=!exploded;invalidate()">{{ copy.explode }}</button>
      <button :disabled="!ready" type="button" :aria-pressed="lookingDown" @click="top">{{ diskCopy.top_view }}</button>
      <button :disabled="!ready" type="button" @click="reset">{{ diskCopy.reset_view }}</button>
      <div class="bench-zoom"><button type="button" aria-label="缩小视图" :disabled="!ready||camera.zoom<=.75" @click="zoom(-.2)">−</button>
        <button type="button" aria-label="放大视图" :disabled="!ready||camera.zoom>=1.9" @click="zoom(.2)">＋</button></div>
    </div>
    <div class="bench-part">
      <select :value="selection" :disabled="!ready" aria-label="选择模型部件" @change="choose(($event.target as HTMLSelectElement).value)">
        <option value="">选择部件</option>
        <option v-for="p in sample.parts" :key="p.id" :value="p.id">{{ p.label }}{{ p.id.startsWith('free-')?' · '+p.detail.split(' · ')[0]:'' }}</option>
      </select>
      <button type="button" :disabled="!ready||!selection" @click="focus">聚焦所选</button>
      <span aria-live="polite">{{ detail ? detail.detail : copy.selection_hint }}</span>
    </div>
  </div>
</template>

<style scoped>
.bench-inspector{min-width:0;overflow:hidden;border:1px solid #b8c0cc;border-radius:16px;color:#303c50;background:#fafaf6}
.bench-stage{position:relative;isolation:isolate;height:clamp(305px,35vw,420px);overflow:hidden;background:radial-gradient(ellipse at 55% 29%,#fafbf7 14%,#e9eceb 85%,#e2e6e7 100%)}
.bench-stage.is-hardware{height:clamp(390px,39vw,500px);background:radial-gradient(ellipse at 50% 40%,#f9faf7 12%,#e7eae7 88%,#dfe4e1 100%)}
.bench-stage canvas{position:absolute;inset:0;display:block;width:100%;height:100%;touch-action:pan-y pinch-zoom;cursor:grab}
.bench-stage.is-dragging canvas{cursor:grabbing}.bench-stage canvas:focus-visible{outline:3px solid #515a96;outline-offset:-4px}
.bench-loading{position:absolute;inset:0;display:grid;place-items:center;font-size:14px;pointer-events:none}
.bench-pin{position:absolute;pointer-events:none;transform:translate(-50%,-135%);padding:3px 8px;border-radius:5px;background:#2f3c52;color:#fff;font:650 12px/1.45 var(--ui-font,sans-serif);white-space:nowrap}
.bench-pin::after{content:"";position:absolute;left:50%;top:100%;height:8px;border-left:1px solid #35435b}
.bench-leaders{position:absolute;inset:0;width:100%;height:100%;pointer-events:none;stroke:#74552c;stroke-width:1.25}
.bench-leaders .bank-leader{stroke:#73808c;stroke-width:1}
.bench-bank{position:absolute;pointer-events:none;transform:translate(-50%,-50%);padding:0 4px;border-bottom:2px solid #736c9b;background:#f7f8f4eb;border-radius:3px;color:#354158;white-space:nowrap;font:700 13px/1.35 var(--ui-font,sans-serif)}
.bench-bank[data-bank-label=frames]{border-color:#52867b}
.is-hardware .bank-leader{stroke:#64746f;stroke-width:1;opacity:.72}
.is-hardware .bench-leaders circle{fill:#397469;stroke:#fff;stroke-width:1}
.is-hardware .hardware-selection{fill:none;stroke:#507768;stroke-width:1.4;stroke-linecap:round}
.is-hardware .copy-label-leader{stroke:#966125;stroke-width:1}
.copy-packet-label{position:absolute;pointer-events:none;display:grid;place-items:center;width:17px;height:15px;transform:translate(-50%,-50%);box-sizing:border-box;color:#fff9df;background:#854b17;border:1px solid #f3ce96;border-radius:3px;font:750 11px/1 system-ui,sans-serif}
.hardware-path-key{display:flex;align-items:center;gap:7px;padding:3px 11px;color:#475e57;background:#f2f4f0;font:600 12px/1.4 var(--ui-font,sans-serif)}
.hardware-path-key i{width:23px;height:2px;background:#16796d;position:relative}.hardware-path-key i::after{content:"";position:absolute;right:0;top:-3px;border-left:6px solid #16796d;border-block:4px solid transparent}
.hardware-label{display:flex;align-items:center;justify-content:center;gap:5px;box-sizing:border-box;height:25px;padding:0 5px;border:1px solid #adbab3;border-radius:5px;background:#f7f9f6;color:#32413c;font:650 13px/1 var(--ui-font,sans-serif);box-shadow:0 1px 2px #263c3212}
.hardware-label.has-copy{border-color:#7b9b91}.hardware-label b{display:inline-grid;place-items:center;flex:0 0 16px;height:16px;border-radius:3px;background:#285f54;color:white;font:700 11px/1 system-ui,sans-serif}
.hardware-label.is-inspected{outline:1px solid #588477;outline-offset:1px}
.mechanism-caption{overflow:hidden;text-overflow:ellipsis}.io-cue-label{width:auto;min-height:18px;padding:0 5px;white-space:nowrap}
.io-path-key i{background:#267bdf}.io-path-key i::after{border-left-color:#267bdf}
.io-path-key .signal-key{margin-left:12px;background:repeating-linear-gradient(90deg,#c16a25 0 4px,transparent 4px 7px)}.io-path-key .signal-key::after{border-left-color:#c16a25}
.bridge-direction-key i{background:#267bda}.bridge-direction-key i::after{border-left-color:#267bda}
.bridge-direction-key i:nth-of-type(2){margin-left:12px;background:#bc692e;transform:rotate(180deg)}.bridge-direction-key i:nth-of-type(2)::after{border-left-color:#bc692e}
.bridge-walker-cue[data-direction=SN]{background:#275e9b;border-color:#bad7f4}
.bench-offset{position:absolute;pointer-events:none;transform:translate(-50%,-50%);padding:1px 4px;border:1px solid #9c8558;border-radius:4px;background:#fff7de;color:#493c28;white-space:nowrap;font:700 12px/1.35 var(--ui-font,sans-serif)}
.bench-tools,.bench-part{display:flex;align-items:center;gap:5px;padding:3px 8px;border-top:1px solid #cbd2d8}
.bench-tools{background:#edf0ef}.bench-part{flex-wrap:wrap;background:#fbfbf7}
.bench-tools button,.bench-part button,.bench-part select{min-height:42px;min-width:41px;border:1px solid transparent;border-radius:7px;background:transparent;padding:3px 9px;color:#35425b;font:650 13px/1.4 var(--ui-font,sans-serif);cursor:pointer}
.bench-part select{max-width:100%;border-color:#cfD5dc;padding-inline:5px}.bench-part span{font-size:13px;line-height:1.45}
.bench-tools button:enabled:hover,.bench-part button:enabled:hover,.bench-tools button[aria-pressed=true]{background:#dddfef;border-color:#c5c7dc}
.bench-inspector button:disabled,.bench-part select:disabled{opacity:.48;cursor:default}
.bench-inspector button:focus-visible,.bench-inspector select:focus-visible{outline:2px solid #535597;outline-offset:-2px}
.bench-zoom{display:flex;margin-inline-start:auto}.bench-zoom button{font-size:19px}
@media(max-width:480px){.bench-stage{height:clamp(225px,68vw,290px)}.bench-tools,.bench-part{gap:0;padding:2px 4px}.bench-tools button,.bench-part button{min-width:34px;padding-inline:6px}.bench-part span{padding:3px 4px}}
@media(max-width:480px){.bench-stage.is-hardware{height:clamp(278px,86vw,352px)}}
@media(max-width:365px){
  .bench-inspector .bench-tools{flex-wrap:wrap;justify-content:center;row-gap:3px}
  .bench-inspector .bench-tools button{min-height:44px;padding-inline:6px}
  .bench-tools .bench-zoom{margin-inline:0}
  .bench-tools .bench-zoom button{min-width:44px}
}
</style>
