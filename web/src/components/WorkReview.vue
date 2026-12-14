<script setup lang="ts">
import {computed,onBeforeUnmount,ref} from "vue";
import type {AgentPage} from "../courseAgentContext";
import {checkWorksheet,type Worksheet,type WorkReport} from "../courseAgentApi";
import {studyToolNames} from "../studyTools";
import StudyToolTrace from "./StudyToolTrace.vue";

const props=defineProps<{token:string;page:AgentPage;sheet:Worksheet;preview?:string}>();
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
const incomplete=computed(()=>blankCell.value || titles.some(([key])=>!fields.value[key]?.trim()||/[?？]/.test(fields.value[key])));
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
  }finally{working.value=false;requestAnimationFrame(()=>panel.value?.scrollIntoView({block:"nearest"}))}
}
</script>
<template>
  <section class="work-review" aria-label="手写步骤核对">
    <span>手写作业 · {{studyToolNames[sheet.kind]}}</span>
    <h3>先核对我读到的内容</h3>
    <img v-if="preview" :src="preview" alt="刚才发送的题图">
    <p>请对照原图改正识别偏差，保留你原来写的步骤。离开对话后不保留这张表。</p>
    <form @submit.prevent="verify">
      <template v-for="[key,label] in titles" :key="key">
        <table v-if="key===matrixKey && editable" class="read-table">
          <caption>{{key==='matrix'?'资源分配表 · 每类资源用空格分开':'页表'}}</caption>
          <thead><tr><th v-for="head in headers" :key="head" scope="col">{{head}}</th></tr></thead>
          <tbody><tr v-for="(row,i) in grid" :key="i">
            <td v-for="(head,j) in headers" :key="j">
              <input :aria-label="'第 '+(i+1)+' 行'+head" :disabled="working" :value="row[j]" maxlength="40" @input="editCell(row,j,$event)"/>
            </td>
          </tr></tbody>
        </table>
        <label v-else>
          {{label}}
          <textarea v-model="fields[key]" :aria-label="label" :disabled="working" maxlength="768"
            :rows="key==='matrix'?3:['table','refs','work'].includes(key)?2:1" @input="reset"/>
        </label>
        <button v-if="key===matrixKey && (editable || parseGrid().length)" type="button"
          class="edit-mode" :disabled="working" @click="toggleGrid">{{editable?'按行编辑':'返回表格'}}</button>
      </template>
      <p v-if="incomplete" role="status">有数字没看清。请补上问号或空缺，再核对步骤。</p>
      <button type="submit" :disabled="working||incomplete">{{working?'正在按规则核对…':'确认数据，逐步核对'}}</button>
      <small>由程序核算，不发给大模型，不计成绩</small>
    </form>
    <div ref="panel" aria-live="polite">
      <p v-if="error">{{error}}</p>
      <template v-if="report">
        <div v-if="report.mismatch" class="hint">
          <strong>从第 {{report.mismatch.step}} 步再看一次</strong>
          <p>{{report.mismatch.label}} · 你写的是 {{report.mismatch.seen}}</p>
          {{report.mismatch.hint}}
        </div>
        <div v-else class="hint good"><strong>填入的步骤都通过了</strong><p>{{report.transfer}}</p></div>
        <details><summary>展开程序推演</summary><StudyToolTrace :result="report.trace"/></details>
      </template>
    </div>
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
</style>
