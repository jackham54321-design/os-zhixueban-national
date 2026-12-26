<script setup lang="ts">
import WorkPath from "./WorkPath.vue";
import {computed,nextTick,onBeforeUnmount,ref,useId} from "vue";
import type {AgentPage} from "../courseAgentContext";
import {checkWorksheet,type Worksheet,type WorkReport} from "../courseAgentApi";
import {studyToolNames} from "../studyTools";
import StudyToolTrace from "./StudyToolTrace.vue";
import WorkReplay from "./WorkReplay.vue";
import WorkTransfer from "./WorkTransfer.vue";
import {followUp,skillFor} from "../workLesson";

const props=defineProps<{token:string;page:AgentPage;sheet:Worksheet;preview?:string;owner:string;selfEntry?:boolean;manual?:boolean;canAsk?:boolean}>();
const emit=defineEmits<{ask:[text:string]}>();
const independent=ref(false),root=ref<HTMLElement>();
async function move(transfer:boolean){
  independent.value=transfer;
  await nextTick();
  root.value?.focus({preventScroll:true});
  root.value?.scrollIntoView({block:"start"});
}
async function revise(){
  reset();
  await nextTick();
  root.value?.querySelector<HTMLTextAreaElement>("textarea[data-work]")?.focus();
}
const fields=ref({...props.sheet.fields});
const names={
  paging:[["address","逻辑地址（字节）"],["size","页大小"],["unit","页大小单位（B 或 KB）"],["table","页号:页框号（分号分行）"],["work","我的步骤 · 页号 偏移 页框号 物理地址"]],
  replacement:[["algorithm","算法（FIFO / LRU / OPT）"],["frames","页框数"],["refs","页面访问序列"],["work","我写的累计缺页次数（每次访问一项）"]],
  banker:[["available","可用资源向量"],["matrix","进程名:已分配/最大需求（分号分行）"],["work","我的安全序列（空格分开）"]]
};
const titles=names[props.sheet.kind];
const matrixKey=props.sheet.kind==="banker" ? "matrix" : "table";
const headers=matrixKey==="matrix"?["进程","已分配","最大需求"]:["页号","页框号"];
const parseGrid=()=>{
  const text=fields.value[matrixKey]??"";
  const rows=text.trim().split(/[;；\n]/).map(row=>row.trim().split(/[:：/]/).map(s=>s.trim()));
  return rows.every(r=>r.length===headers.length) && rows.length<=64 ? rows : [];
};
const grid=ref(parseGrid());
const editable=ref(grid.value.length>0);
function editCell(row:string[],index:number,event:Event){
  row[index]=(event.target as HTMLInputElement).value;
  updateCells();
}
function updateCells(){
  fields.value[matrixKey]=grid.value.map(row=>row[0]+":"+row.slice(1).join("/")).join(";");
  reset();
}
function toggleGrid(){
  grid.value=parseGrid();
  editable.value=!editable.value && grid.value.length>0;
}
const blankCell=computed(()=>editable.value && grid.value.some(row=>row.some(v=>!v.trim() || /[:：/；;]/.test(v))));
const missing=(v?:string)=>!v?.trim()||/[?？]/.test(v);
const missingTitles=computed(()=>titles.filter(([key])=>missing(fields.value[key])).map(([,text])=>text.split(/[（·]/)[0]));
const addressHintId=useId();
const sizeHintId=useId();
const pageSize=computed(()=>{
  if(props.sheet.kind!=="paging")return;
  const {size,unit}=fields.value;
  if(missing(size)||missing(unit))return;
  const amount=Number(size),scale=unit.trim();
  if(!/^[0-9]{1,15}$/.test(size.trim())||amount<1||amount>1048576)
    return {field:"size",warning:"页大小请填写 1 到 1048576 之间的整数，单位单独填写。"};
  if(!["B","kB","KB"].includes(scale))
    return {field:"unit",warning:"请对照原图确认页大小单位。字节写 B，千字节写 KB，小写 b 可能表示位。"};
  const bytes=amount*(scale==="B"?1:1024);
  return {bytes,label:bytes%1024===0?`${bytes/1024} KB = ${bytes} B`:`${bytes} B`};
});
const fieldHint=(key:string)=>{
  if(key==="address"&&addressWarning.value)return addressHintId;
  if(key===pageSize.value?.field)return sizeHintId;
};
const addressWarning=computed(()=>{
  const {address,table}=fields.value;
  if(props.sheet.kind!=="paging" || missing(address))return "";
  const bytes=/^([0-9]{1,15})(?:[ \t]*(?:B|[Bb][Yy][Tt][Ee][Ss]?))?$/.exec(address.trim());
  if(!bytes || Number(bytes[1])>281474976710655)return "请核对逻辑地址，按字节填写整数，可带单位 B。页大小的单位另填。";
  const size=pageSize.value?.bytes;
  if(!size||missing(table))return "";
  const page=Math.floor(Number(bytes[1])/size);
  const entries=parseGrid();
  if(entries.length&&!entries.some(row=>row[0]!==""&&Number(row[0])===page))
    return "当前地址对应的页号不在页表里。请核对原图的逻辑地址、页大小和页表是否完整。";
  return "";
});
const incomplete=computed(()=>blankCell.value||missingTitles.value.length>0||!!addressWarning.value||!!pageSize.value?.warning);
const working=ref(false),error=ref(""),report=ref<WorkReport>(),panel=ref<HTMLElement>();
const signal=new AbortController();
onBeforeUnmount(()=>signal.abort());
function reset(){report.value=undefined;error.value=""}
async function verify(){
  if(editable.value)updateCells();
  if(working.value||incomplete.value)return;
  working.value=true;reset();
  try{
    report.value=await checkWorksheet(props.token,props.page,{kind:props.sheet.kind,fields:fields.value},signal.signal);
  }catch{
    error.value="还不能核对。请检查数字、单位和各行列数，确认当前不在测评中。";
  }finally{working.value=false;requestAnimationFrame(()=>panel.value?.scrollIntoView({block:"start"}))}
}
</script>
<template>
  <section ref="root" tabindex="-1" class="work-review" aria-label="手写步骤核对">
    <WorkTransfer :can-ask="canAsk" @ask="$emit('ask',$event)" v-if="independent&&report" :token="token" :page="page" :owner="owner" :skill="skillFor(report.trace.input)" @back="move(false)"/>
    <template v-else>
    <WorkPath :stage="report?1:0"/>
    <span>{{manual?'逐步核对':'手写作业'}} · {{studyToolNames[sheet.kind]}}</span>
    <template v-if="!report">
    <h3>{{selfEntry?'照着原图填入题设和作答':manual?'改成你的数据，或试试这份错解':'先核对我读到的内容'}}</h3>
    <img v-if="preview" :src="preview" alt="本次作业图">
    <p v-if="!manual&&!selfEntry">请对照原图改正识别偏差，保留你原来写的步骤。离开对话后不保留这张表。</p>
    <p v-if="sheet.kind==='paging'">按字节编址。{{pageSize?.label?'本题每页 '+pageSize.label+'。':'1 KB = 1024 B。'}}</p>
    <p v-else>{{sheet.kind==='replacement'?'页框初始为空，装入空框也算缺页。':'只核对安全序列，不含额外资源申请。'}}</p>
    <form @submit.prevent="verify">
      <template v-for="[key,label] in titles" :key="key">
        <table v-if="key===matrixKey && editable" class="read-table">
          <caption>{{key==='matrix'?'资源分配表 · 每类资源用空格分开':'页表'}}</caption>
          <thead><tr><th v-for="head in headers" :key="head" scope="col">{{head}}</th></tr></thead>
          <tbody><tr v-for="(row,i) in grid" :key="i">
            <td v-for="(head,j) in headers" :key="j">
              <input :aria-invalid="missing(row[j])||/[:：/；;]/.test(row[j])" :aria-label="'第 '+(i+1)+' 行'+head" :disabled="working" :value="row[j]" maxlength="40" @input="editCell(row,j,$event)"/>
            </td>
          </tr></tbody>
        </table>
        <label v-else>
          {{label}}
          <textarea :aria-invalid="missing(fields[key])||!!fieldHint(key)" :aria-describedby="fieldHint(key)" v-model="fields[key]" :data-work="key==='work'?'':undefined" :aria-label="label" :disabled="working" maxlength="768"
            :rows="key==='matrix'?3:['table','refs','work'].includes(key)?2:1" @input="reset"/>
        </label>
        <p v-if="key===pageSize?.field" :id="sizeHintId" role="status">{{pageSize.warning}}</p>
        <button v-if="key===matrixKey && (editable || parseGrid().length)" type="button"
          class="edit-mode" :disabled="working" @click="toggleGrid">{{editable?'按行编辑':'返回表格'}}</button>
      </template>
      <p v-if="addressWarning" :id="addressHintId" role="status">{{addressWarning}}</p>
      <p v-else-if="missingTitles.length||blankCell" role="status">请补全{{missingTitles.join("、")||"表格中标出的单元格"}}。</p>
      <button type="submit" :disabled="working||incomplete">{{working?'正在按规则核对…':'确认数据，逐步核对'}}</button>
      <small>由程序核算，不发给大模型，不计成绩</small>
    </form>
    </template>
    <div ref="panel" aria-live="polite">
      <p v-if="error">{{error}}</p>
      <template v-if="report">
        <div v-if="report.mismatch" class="hint">
          <strong>第 {{report.mismatch.step}} 步 · {{report.mismatch.label}}</strong>
          <p>你写的是 {{report.mismatch.seen}}。{{report.comparison||report.blocked?'':report.mismatch.hint}}</p>
        </div>
        <div v-else class="hint good"><strong>填入的步骤都通过了</strong><p>{{report.transfer}}</p></div>
        <WorkReplay v-if="report.mismatch" :report="report"/>
        <button type="button" class="continue" @click="move(true)">合上提示，换一道题自己算 →</button>
        <button type="button" class="revise" @click="revise">回到原表，自己改一次</button>
        <button v-if="canAsk" type="button" class="revise" @click="emit('ask',followUp(report))">请助教换个例子 · 先看提问草稿</button>
        <details data-ui-transient><summary>展开程序推演</summary><StudyToolTrace :result="report.trace"/></details>
      </template>
    </div>
    </template>
  </section>
</template>
<style scoped>
.work-review{margin:16px 0;padding:16px;border:1px solid #c6d3fa;border-radius:18px;background:#f3f6ff;color:#212842;line-height:1.6;min-width:0;overflow-wrap:anywhere}
.work-review>span{color:#374abb;font-weight:650;font-size:13px}
.work-review h3{font-size:18px;margin:4px 0 12px}
.work-review img{width:100%;display:block;border-radius:9px}
.work-review p{margin:7px 0;font-size:14px}
.work-review label,.work-review small{display:block;margin:10px 0;font-size:13px}
.work-review textarea{font:16px/1.45 var(--ui-font);color:#1c2342;display:block;width:100%;box-sizing:border-box;margin-top:4px;padding:9px 11px;border-radius:9px;border:1px solid #bac6e2;resize:vertical;background:white}
.work-review button{width:100%;border:0;border-radius:12px;padding:12px 8px;background:#344bcd;color:white;font:650 15px/1.5 var(--ui-font)}
.work-review button:disabled{opacity:.55}
.work-review button.revise{background:white;color:#3549bc;border:1px solid #d8def1}
.work-review button.continue,.work-review button.revise{margin-top:8px;cursor:pointer}
.work-review:focus{outline:none}
.read-table{width:100%;table-layout:fixed;border-collapse:collapse;font-size:13px}
.read-table caption{text-align:left;color:#38425e;padding:6px 0}
.read-table th{color:#263668;text-align:center;padding:6px 2px}
.read-table td{padding:3px 2px;min-width:0}
.read-table input{box-sizing:border-box;width:100%;min-width:0;text-align:center;color:#172345;background:#fff;border:1px solid #c2cce3;font:16px/1.45 var(--ui-font);border-radius:8px;padding:8px 2px}
.work-review .edit-mode{display:block;margin-left:auto;width:auto;color:#354caa;background:transparent;font-size:13px;padding:7px 4px}
.work-review :is(input,textarea,button):focus-visible{outline:3px solid #3950cb;outline-offset:1px}
.work-review summary{cursor:pointer;padding:12px 0;color:#273eb0;font-weight:600}
.hint{background:#ffe5d0;padding:14px;border-radius:12px}
.good{background:#dff6c7}
section :is(textarea,input)[aria-invalid="true"]{background:#fff8de;border-color:#b47714}
</style>
