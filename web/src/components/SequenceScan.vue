<script setup lang="ts">
import {ref,onBeforeUnmount} from "vue";
import {recognizeDigits,type Reading} from "../digitVision";
const emit=defineEmits<{use:[text:string]}>();
const preview=ref<HTMLCanvasElement>(),readings=ref<Reading[]>([]),text=ref(""),error=ref(""),working=ref(false);
let seq=0;
let source:HTMLCanvasElement|undefined;
const area=ref<{x:number;y:number;w:number;h:number}>();
const hasSource=ref(false);
let origin:{x:number;y:number;id:number}|undefined;
function locate(e:PointerEvent){
  const box=preview.value!.getBoundingClientRect();
  return {x:Math.max(0,Math.min(1,(e.clientX-box.left)/box.width)),y:Math.max(0,Math.min(1,(e.clientY-box.top)/box.height))};
}
function start(e:PointerEvent){
  if(!e.isPrimary || !source || e.button!==0)return;
  preview.value?.setPointerCapture(e.pointerId);
  origin={...locate(e),id:e.pointerId};
}
function move(e:PointerEvent){
  if(!origin||origin.id!==e.pointerId)return;
  const {x,y}=locate(e);
  area.value={x:Math.min(origin.x,x),y:Math.min(origin.y,y),w:Math.abs(x-origin.x),h:Math.abs(y-origin.y)};
}
function finish(e:PointerEvent){
  if(!origin||origin.id!==e.pointerId)return;
  move(e);origin=undefined;
  if(e.type==="pointercancel" || !area.value || area.value.w<.025||area.value.h<.015){area.value=undefined;return}
  readArea();
}
function readArea(){
  if(!source||!preview.value)return;
  const {x,y,w,h}=area.value??{x:0,y:0,w:1,h:1};
  const crop=document.createElement("canvas");
  const left=Math.round(x*source.width),top=Math.round(y*source.height);
  crop.width=Math.min(source.width-left,Math.round(w*source.width));
  crop.height=Math.min(source.height-top,Math.round(h*source.height));
  const ctx=preview.value.getContext("2d")!;
  ctx.drawImage(source,0,0);
  readings.value=[];text.value="";error.value="";
  try{
    crop.getContext("2d")!.drawImage(source,-left,-top);
    const result=recognizeDigits(crop);
    readings.value=result;text.value=result.map(b=>b.digit).join(" ");
    for(const b of result){
      ctx.strokeStyle=b.uncertain?"#ec562b":"#25806c";ctx.lineWidth=2;
      ctx.strokeRect(left+b.x-2,top+b.y-2,b.w+4,b.h+4);
    }
  }catch{error.value="这块区域没读清，请重新框选一行或手动输入。"}
}
function clear(){
  source=undefined;hasSource.value=false;area.value=undefined;origin=undefined;
  seq++;working.value=false;readings.value=[];text.value="";error.value="";
  if(preview.value)preview.value.width=1;
}
onBeforeUnmount(clear);
async function scan(file?:File) {
  if(!file)return;
  clear();
  if(!["image/png","image/jpeg","image/webp"].includes(file.type)||file.size>8*1024*1024){
    error.value="请选择不超过 8 MB 的 PNG、JPEG 或 WebP。";return;
  }
  const token=seq;
  working.value=true;
  try{
    const image=await createImageBitmap(file);
    try{
      if(token!==seq||!preview.value)return;
      const c=preview.value;
      const scale=Math.min(2,1800/image.width,1800/image.height);
      c.width=Math.max(1,Math.round(image.width*scale));c.height=Math.max(1,Math.round(image.height*scale));
      const ctx=c.getContext("2d",{willReadFrequently:true})!;
      ctx.fillStyle="white";ctx.fillRect(0,0,c.width,c.height);ctx.drawImage(image,0,0,c.width,c.height);
      source=document.createElement("canvas");source.width=c.width;source.height=c.height;
      source.getContext("2d")!.drawImage(c,0,0);hasSource.value=true;
      if(c.width>=c.height*2.2)readArea();
    }finally{image.close()}
  }catch{if(token===seq)error.value="没能读出这一行，请裁掉题干、表头和阴影，或手动输入。"}
  finally{if(token===seq)working.value=false}
}
function choose(event:Event){const el=event.target as HTMLInputElement;void scan(el.files?.[0]);el.value=""}
function paste(e:ClipboardEvent){const file=e.clipboardData?.files[0];if(file){e.preventDefault();void scan(file)}}
</script>
<template>
  <details class="scan" data-ui-transient @paste="paste" @toggle="!($event.target as HTMLDetailsElement).open && clear()">
    <summary>从照片或截图读入序列</summary>
    <p>可粘贴截图或拍下一行页号。每页一位数字，白底深字，数字之间留空。图片只在这台设备处理，手写结果请逐位核对。</p>
    <div class="sources"><label>拍照<input type="file" accept="image/jpeg,image/png,image/webp" capture="environment" @change="choose"/></label>
      <label>选取图片<input type="file" accept="image/jpeg,image/png,image/webp" @change="choose"/></label></div>
    <p v-if="hasSource">拖动框选一行页号，避开表头。<button @click="area=undefined;readArea()">读取整图</button></p>
    <div class="crop" v-show="hasSource">
      <canvas ref="preview" aria-label="原图与数字定位框" @pointerdown="start" @pointermove="move" @pointerup="finish" @pointercancel="finish"/>
      <i v-if="area" :style="{left:area.x*100+'%',top:area.y*100+'%',width:area.w*100+'%',height:area.h*100+'%'}"/>
    </div>
    <p v-if="working" role="status">正在本机识别…</p><p v-else-if="error" role="alert">{{error}}</p>
    <template v-if="readings.length">
      <label>校对识别结果 · {{readings.length}} 位{{readings.some(b=>b.uncertain)?"，橙框需重点核对":""}}<input v-model="text" maxlength="160" autocomplete="off" /></label>
      <button type="button" :disabled="!/^\d(\s+\d){0,63}$/.test(text.trim())" @click="emit('use',text.trim()); clear()">确认并填入</button>
    </template>
    <button v-if="hasSource" type="button" @click="clear">放弃</button>
  </details>
</template>
<style scoped>
.scan{margin:8px 0;font-size:14px;line-height:1.6}
summary{cursor:pointer;color:#2946b7;padding:10px 0}
.sources{display:flex;gap:8px}
.sources label{position:relative;overflow:hidden;border:1px dashed #8691b4;border-radius:12px;flex:1;text-align:center;padding:11px;cursor:pointer;background:white}
.sources label:focus-within{outline:2px solid #2548db}
.sources input{position:absolute;inset:0;width:100%;opacity:0;cursor:pointer}
.crop{position:relative;width:fit-content;max-width:100%;margin:12px auto}
canvas{display:block;max-width:100%;max-height:290px;touch-action:none;cursor:crosshair}
.crop i{position:absolute;outline:2px solid #3c50cf;pointer-events:none}
.scan label>input:not([type=file]){display:block;box-sizing:border-box;width:100%;font-size:16px;padding:10px;margin:8px 0}
.scan button{padding:9px 12px;min-height:44px;margin-right:4px}
</style>
