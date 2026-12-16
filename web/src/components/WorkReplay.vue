<script setup lang="ts">
import { computed, defineAsyncComponent, ref, watch } from "vue";
import type { WorkReport } from "../courseAgentApi";
import { useMotionMode } from "../motionStudio";
import type { Row } from "../coach";
const props=defineProps<{report:WorkReport}>();
const fault=defineAsyncComponent(()=>import("./CoachFault.vue"));
const model=ref(false), motion=useMotionMode();
const {trace,comparison,blocked,mismatch}=props.report;
const problem=trace.input;
const where=(mismatch?.step??trace.steps.length)-1;
const start=(comparison?.start??where+1)-1;
const pos=ref(start), guess=ref<number>();
const correction=ref(""), retryNote=ref("");
const rows=trace.steps.map(s=>s.values as Row);
const base=computed(()=>rows[pos.value]);
const lines=computed(()=>[
  {label:problem.kind==="replacement"?problem.algorithm:"",row:base.value},
  ...(comparison ? [{label:comparison.algorithm,row:comparison.rows[pos.value]}]:[])
]);
const prior=computed(()=>rows[start-1]?.frames??[]);
const predict=computed(()=>comparison&&guess.value===undefined);
watch(pos,()=>{model.value=false});
// Use the current residency, not the first occurrence in the entire reference string.
function reason(label:string, row:Row){
  if(!comparison||pos.value!==start||row.evicted===null)return "";
  const history=label===comparison.algorithm?comparison.rows:rows;
  const page=row.evicted;
  let loaded=start-1;
  while(loaded>0&&history[loaded-1].frames.includes(page))loaded--;
  let touched=start-1;
  while(touched>loaded&&history[touched].reference!==page)touched--;
  return label==="FIFO"?"页 "+page+" 在第 "+(loaded+1)+" 步装入，排在队首。":
    "页 "+page+" 上次在第 "+(touched+1)+" 步用过，离现在最久。";
}
function action(row:Row){
  return row.hit?"命中":row.evicted===null?"装入空框":"换出 "+row.evicted;
}
const paging=computed(()=>{
  const f=trace.facts;
  if(problem.kind!=="paging")return [];
  return [
    ["页号",problem.address+" ÷ "+f.page_size_bytes+" 取商",f.page],
    ["偏移","同一次除法取余",f.offset],
    ["页框号","用页号 "+f.page+" 查表",f.frame],
    ["物理地址",f.frame+" × "+f.page_size_bytes+" + "+f.offset,f.physical_address]
  ];
});
function tryOffset(){
  const text=correction.value.normalize("NFKC").trim();
  if(!/^\d{1,15}$/.test(text))return;
  retryNote.value=Number(text)===paging.value[where][2]?"这一步改对了。":"再看高亮的这一步，核对运算和单位。";
}
function tryOrder(name:string){
  const canRun=name===""?!blocked?.eligible.length:blocked?.eligible.includes(name);
  retryNote.value=canRun?"这一步判断正确。":"检查每一种资源，有一项不够就要等。";
}
</script>
<template>
<section class="replay" :class="{animate:motion==='immersive'}" aria-label="按作业数据回放">
  <template v-if="problem.kind==='replacement'">
    <template v-if="comparison">
      <strong>先退回第 {{start+1}} 步，看看换出了谁</strong>
      <p>到第 {{where+1}} 步为止，你填的各列都与 {{comparison.algorithm}} 一致。{{comparison.prefix_only?'之后有出入。':''}}试试是不是换页顺序影响了结果。</p>
      <template v-if="predict">
        <p>前 {{start}} 次访问为 {{problem.references.slice(0,start).join('、')}}。接着访问页 {{rows[start].reference}}，按 {{problem.algorithm}} 应该换出哪一页？</p>
        <div class="buttons"><button v-for="n in prior" :key="String(n)" @click="guess=Number(n)">页 {{n}}</button>
          <button @click="guess=-1">没把握</button></div>
      </template>
      <p v-else>{{guess===rows[start].evicted?'判断正确。':guess===-1?'一起看两条轨迹。':'这一步应该换出页 '+rows[start].evicted+'。'}}{{trace.assumptions[1]}}</p>
    </template>
    <template v-if="!predict">
      <div class="bar"><button :disabled="pos===0" aria-label="上一步访问" @click="pos--">←</button>
        <b>第 {{pos+1}} / {{rows.length}} 步 · 访问页 {{base.reference}}</b>
        <button :disabled="pos===rows.length-1" aria-label="下一步访问" @click="pos++">→</button></div>
      <div aria-live="polite">
        <div v-for="({label,row},index) in lines" :key="label" class="lane" :class="{alt:index}">
          <div class="line"><b>{{label}}</b><span>{{action(row)}} · 累计缺页 {{row.faults}} 次</span></div>
          <small v-if="reason(label,row)">{{reason(label,row)}}</small>
          <div class="rack">
            <span v-for="(value,i) in row.frames" :key="i+'-'+value+'-'+pos" :class="{current:value===row.reference}">
              <small>框 {{i}}</small><b>{{value??'空'}}</b>
            </span>
          </div>
        </div>
      </div>
      <template v-if="comparison">
        <div class="buttons"><button :aria-pressed="pos===start" @click="pos=start">换出不同页 · {{start+1}}</button>
          <button :aria-pressed="pos===where" @click="pos=where">缺页数不同 · {{where+1}}</button></div>
        <p v-if="pos===where">访问页 {{base.reference}} 之前，{{problem.algorithm}} 下它{{base.hit?'仍在':'已不在'}}内存，{{comparison.algorithm}} 下恰好相反。</p>
      </template>
      <p v-else>{{trace.assumptions[1]}}</p>
      <button v-if="!base.hit||model" class="link" :aria-expanded="model" @click="model=!model">{{model?'收起三维实验':'三维实验 · 缺页后发生了什么？'}}</button>
      <component v-if="model" :is="fault"/>
    </template>
  </template>
  <template v-else-if="problem.kind==='paging'">
    <strong>页大小 {{trace.facts.page_size_bytes}} B · 逻辑地址 {{problem.address}}</strong>
    <template v-if="!retryNote&&mismatch">
      <p v-if="where===2">页号 → 页框号<br/>{{problem.page_table.map(x=>x.page+' → '+x.frame).join('、')}}</p>
      <p v-else-if="where===3">已查到页框 {{trace.facts.frame}}，页内偏移 {{trace.facts.offset}} B。</p>
      <form @submit.prevent="tryOffset">
        <label>再算一次{{mismatch.label}}<input v-model="correction" inputmode="numeric" maxlength="15" autocomplete="off"/></label>
        <div class="buttons"><button :disabled="!/^\d{1,15}$/.test(correction.normalize('NFKC').trim())">核对这一步</button>
          <button type="button" @click="retryNote='页号换成页框号，偏移保持不变。'">看拆解</button></div>
      </form>
    </template>
    <template v-else>
      <p>{{retryNote}}</p>
      <div v-for="([label,rule,out],i) in paging" :key="i" class="equation" :class="{flag:i===where&&mismatch}">
        <span>{{label}}<small>{{rule}}</small></span><b>{{out}}</b>
      </div>
    </template>
  </template>
  <template v-else-if="blocked&&mismatch">
    <strong>{{blocked.prefix.length?'已完成 '+blocked.prefix.join(' → '):'还没有进程完成'}} · 试着运行 {{mismatch.seen}}</strong>
    <div v-for="(need,i) in blocked.need" :key="i" class="equation" :class="{flag:need>blocked.available[i]}">
      <span>资源 {{i+1}}<small>还需 {{need}}，可用 {{blocked.available[i]}}</small></span>
      <b>{{need>blocked.available[i]?'差 '+(need-blocked.available[i]):'足够'}}</b>
    </div>
    <template v-if="!retryNote&&problem.kind==='banker'">
      <p>当前可用 ({{blocked.available.join('，')}})。还可以先完成谁？</p>
      <div class="buttons">
        <button v-for="p in problem.processes.filter(p=>!blocked!.prefix.includes(p.name))" :key="p.name" @click="tryOrder(p.name)">
          {{p.name}} · 还需 ({{p.maximum.map((v,i)=>v-p.allocation[i]).join('，')}})
        </button>
        <button @click="tryOrder('')">都不行</button><button @click="retryNote='先找每项需求都不超过可用量的进程。'">看拆解</button>
      </div>
    </template>
    <p v-else>{{retryNote}}{{blocked.eligible.length?'此刻可先完成 '+blocked.eligible.join('、')+'，归还资源后再比较。':'此刻没有能完成的剩余进程。安全性检查未通过，不能据此断言已死锁。'}}</p>
  </template>
</section>
</template>
<style scoped>
.replay{border:1px solid #dcdfee;background:#fff;border-radius:16px;padding:12px;margin:10px 0;color:#22263c;font-size:14px;line-height:1.6;overflow-wrap:anywhere}
p{margin:8px 0}strong{font-size:16px;line-height:1.45}
button{min-height:44px;border:1px solid #d2d8ea;background:white;color:#2d42bd;cursor:pointer;border-radius:11px;font:600 14px/1.5 var(--ui-font);padding:7px 10px}
button:disabled{opacity:.4}button[aria-pressed=true]{background:#e9eeff;border-color:#4560ef}
.line,.bar,.equation,.buttons{display:flex;align-items:center;justify-content:space-between;gap:6px}
.bar button{width:44px;font-size:20px}.buttons{flex-wrap:wrap;margin:8px 0}.buttons button{flex:auto}
input{width:100%;box-sizing:border-box;min-height:44px;font-size:16px;padding:6px 10px;color:#25283b;background:white;border:1px solid #aab5d8;border-radius:10px}
.lane{border-radius:12px;padding:10px;background:#edf1ff;margin:9px 0}.alt{background:#fff0e6}
.rack{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(52px,100%),1fr));gap:6px;margin-top:6px}
.rack span{background:white;border-radius:9px;text-align:center;box-shadow:0 2px 0 #262a551a;padding:5px;font-variant-numeric:tabular-nums}
.rack b{font-size:17px}.rack .current{background:#d6f562;box-shadow:inset 0 0 0 1px #899f35}.alt .current{background:#ffbf9f;box-shadow:inset 0 0 0 1px #d27c53}
small{display:block;font-size:12px;color:#4f5366}.link{width:100%;color:#3346b6;background:#f7f5ff}
.equation{padding:9px;border-radius:10px}.equation b{font-variant-numeric:tabular-nums}.flag{background:#ffe5d1}
@media(prefers-reduced-motion:no-preference){.animate .current{animation:arrive .3s ease-out}}
@keyframes arrive{from{transform:translateY(-5px);opacity:.6}}
</style>
