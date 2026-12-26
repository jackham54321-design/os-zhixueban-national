<script setup lang="ts">
import {onBeforeUnmount,ref,shallowRef} from "vue";
import {sampleAssignment} from "../sampleAssignment";
import {preparePicture,fullFrame,type PicturePreview,type Picture} from "../agentPicture";

const props=defineProps<{busy:boolean;initialText:string;initialScan?:boolean}>();
const emit=defineEmits<{send:[message:string,picture:Picture,preview:string,scan:boolean];cancel:[];manual:[preview:string]}>();
const shot=shallowRef<PicturePreview>(),question=ref(props.initialText),approved=ref(false),working=ref(false),warning=ref("");
const scan=ref(props.initialScan===true);
const samples=location.hostname==="127.0.0.1" && document.querySelector('meta[name="synthetic-exercises"]')!==null;
const sampleNames={paging:"分页算式",replacement:"缺页表",banker:"安全序列"};
async function example(name:string){
  clear();
  const current=revision;
  working.value=true;
  try{
    const r=await fetch("/tutor-samples/"+name+".png",{credentials:"omit"});
    if(!r.ok)throw Error();
    const blob=await r.blob();
    if(current===revision)await select(new File([blob],"example.png",{type:"image/png"}));
  }catch{if(current===revision){warning.value="示例图暂时不可用，请直接选图。";working.value=false}}
}
let revision=0,original:File|undefined;
let scheduled:ReturnType<typeof setTimeout>|undefined;
const frame=ref(fullFrame());
const sides={top:"上",bottom:"下",left:"左",right:"右"};
function reframe(reset=false){
  if(reset)frame.value=fullFrame();
  approved.value=false;working.value=true;warning.value="";
  clearTimeout(scheduled);
  const current=++revision;
  scheduled=setTimeout(()=>void process(current),140);
}
async function practice(){
  clear();working.value=true;const current=revision;
  try{
    const file=await sampleAssignment();
    if(current===revision)await select(file);
  }catch{if(current===revision){working.value=false;warning.value="练习纸暂不可用，请直接选择题图。"}}
}
function clear(){
  clearTimeout(scheduled);original=undefined;frame.value=fullFrame();revision++;shot.value=undefined;approved.value=false;warning.value="";working.value=false;
}
async function select(file?:File){
  if(!file)return;
  clear();original=file;
  await process(revision);
}
async function process(current:number){
  if(!original)return;
  working.value=true;
  try{
    const result=await preparePicture(original,{...frame.value});
    if(revision===current)shot.value=result;
  }catch(e){
    if(revision===current){shot.value=undefined;warning.value=e instanceof Error?e.message:"请重新选图。"}
  }finally{if(revision===current)working.value=false}
}
function choose(e:Event){
  const input=e.target as HTMLInputElement;
  void select(input.files?.[0]);input.value="";
}
function paste(e:ClipboardEvent){
  const file=e.clipboardData?.files[0];
  if(file?.type.startsWith("image/")){e.preventDefault();void select(file)}
}
function submit(){
  if(working.value||props.busy||!shot.value||!approved.value||(!scan.value&&!question.value.trim()))return;
  approved.value=false;
  emit("send",scan.value?"请逐项抄录这张作业，等我核对后再检查步骤。":question.value.trim(),shot.value.picture,shot.value.preview,scan.value);
}
onBeforeUnmount(clear);
</script>
<template>
  <form class="vision" aria-label="看图答疑" @submit.prevent="submit" @paste="!busy && paste($event)">
    <div class="row"><strong>一起读图</strong><button type="button" :disabled="busy" @click="emit('cancel')">返回对话</button></div>
    <div class="modes" aria-label="读图方式">
      <button type="button" :aria-pressed="!scan" :disabled="busy" @click="scan=false;approved=false">自由看图</button>
      <button type="button" :aria-pressed="scan" :disabled="busy" @click="scan=true;approved=false">核对手写步骤</button>
    </div>
    <p>{{ scan ? "支持分页、页面置换、安全序列、CPU 调度、信号量和磁盘调度。保留表头和单位，整张图只放一道题。" : "拍下手写步骤、页表或调度图。" }}请裁掉姓名、学号等个人信息。</p>
    <button type="button" class="try" v-if="scan&&!shot" :disabled="busy||working" @click="practice">试一张调度作业 · 看看哪一步排错了</button>
    <div v-if="scan && samples && !shot" class="examples">先试一张自制题图
      <button v-for="(title,key) in sampleNames" :key="key" type="button" :disabled="busy || working" @click="example(key)">{{title}}</button>
    </div>
    <div class="row">
      <label>拍照<input type="file" accept="image/*" capture="environment" :disabled="busy" @change="choose"></label>
      <label>选图<input type="file" accept="image/png,image/jpeg,image/webp" :disabled="busy" @change="choose"></label>
      <button v-if="shot" type="button" :disabled="busy" @click="clear">移除</button>
    </div>
    <p role="status" v-if="working">正在本机处理图片…</p>
    <p role="alert" v-if="warning">{{ warning }}</p>
    <details v-if="shot||warning&&original" class="crop">
      <summary>裁掉个人信息或旋转题图</summary>
      <div class="insets">
        <label v-for="(name,edge) in sides" :key="edge">{{name}}裁 {{frame[edge]}}%
          <input type="range" min="0" max="45" v-model.number="frame[edge]" :aria-label="'原图'+name+'侧裁切'" :disabled="busy" @input="reframe()">
        </label>
      </div>
      <div class="row">
        <button type="button" :disabled="busy" @click="frame.turns=(frame.turns+1)%4;reframe()">右转 90°</button>
        <button type="button" :disabled="busy" @click="reframe(true)">还原原图</button>
      </div>
    </details>
    <figure v-if="shot" :aria-busy="working">
      <img :src="shot.preview" alt="实际发送的图像预览">
      <figcaption>{{shot.picture.width}} × {{shot.picture.height}} · 确认数字、箭头和手写内容清晰可辨</figcaption>
    </figure>
    <textarea v-if="!scan" v-model="question" maxlength="2000" :disabled="busy" @input="approved=false" rows="3" aria-label="关于图片的问题" placeholder="也可粘贴截图。比如：读一下表头，我第一处填错在哪？"></textarea>
    <label class="ack"><input v-model="approved" type="checkbox" :disabled="!shot || working || busy || (!scan && !question.trim())">同意本次将预览图、问题和相关课程资料发送给阿里云百炼。单独开一段对话，本站保存文字问答，不保存图片，也不从本轮生成记忆。</label>
    <button type="submit" :disabled="busy || working || !shot || !approved || (!scan && !question.trim())">{{busy?"正在读取图中条件…":scan?"提取题设和手写步骤":"发送图文"}}</button>
    <button v-if="scan&&shot" type="button" :disabled="busy||working" @click="approved=false;emit('manual',shot.preview)">自己录入，不发图</button>
  </form>
</template>
<style scoped>
.vision{padding:18px;min-height:0;overflow:auto;overscroll-behavior:contain;display:grid;align-content:start;gap:14px;line-height:1.65}
.modes{display:grid;grid-template-columns:1fr 1fr;gap:4px;padding:4px;background:#eeedf5;border-radius:14px}
.vision .modes button{padding:5px;color:#484964;background:transparent;border:1px solid transparent}
.vision .modes [aria-pressed=true]{background:#fff;color:#293eba;box-shadow:0 2px 5px #2b316817}
.examples{font-size:13px;display:flex;gap:5px;flex-wrap:wrap;align-items:center}
.vision .examples button{padding:6px 9px;min-height:40px;background:#f7f9ea;color:#344423}
.row{display:flex;gap:10px;align-items:center;flex-wrap:wrap}
strong{font-size:20px;margin-right:auto}
.vision p,figure{margin:0}
.row label,.vision button{font:600 14px/1.5 var(--ui-font);color:#26305a;position:relative;display:inline-flex;align-items:center;justify-content:center;min-height:44px;padding:0 16px;border:1px solid var(--line);border-radius:12px;background:white;cursor:pointer}
.row label{background:#edf1ff;color:#243da4;font-weight:650;overflow:hidden}
.row label:focus-within{outline:2px solid #294bcf}
.row input{position:absolute;inset:0;opacity:0;width:100%;cursor:pointer}
summary{color:#253ba6;cursor:pointer;line-height:44px}
.insets{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px;margin-bottom:10px;font-size:14px}
.insets input{display:block;width:100%;margin:0;min-height:38px;accent-color:#304aca}
.vision .try{background:#eff9b8;color:#283a19}
.vision>*{min-width:0}
figure[aria-busy=true]{opacity:.45}
img{display:block;width:100%;max-height:46dvh;height:auto;object-fit:contain;border:1px solid var(--line);border-radius:10px}
figcaption,.ack{font-size:13px;color:var(--muted)}
.ack input{margin-right:6px;width:18px;height:18px;vertical-align:middle}
.vision textarea{width:100%;min-width:0;box-sizing:border-box;font:inherit;font-size:16px;padding:12px;border-radius:12px;border:1px solid var(--line)}
.vision button:not(:disabled):hover{border-color:#314bce}
.vision button[type=submit]{background:#314bce;color:white;font-weight:650}
.vision button:disabled{opacity:.53;cursor:default}
</style>
