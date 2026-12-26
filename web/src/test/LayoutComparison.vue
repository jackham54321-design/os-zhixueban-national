<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from "vue";
import scope from "../data/finalReviewScope.json";

const pages = [
  {key:"home",title:"学习台",url:"/learn",hint:"看继续学习、今日复习和三条路线。"},
  {key:"find",title:"找课",url:"/learn/408",hint:"搜索「死锁」，或直接展开章节。"},
  {key:"read",title:"读课",url:"/learn/points/OS408-OV-KP-01",hint:"同一节 408 课，比较正文、导航与自测。"},
  {key:"lab",title:"三维实验",url:"/learn/final/essentials/linking-modes",hint:"清新版可直接操作三维。我的上版需先答题，Claude 原版只有二维。"},
  {key:"teacher",title:"教师",url:"/learn",hint:"两班虚构学生，可切换班级。新旧样板可点学生行展开详情。"}
];
const versions = [
  {name:"Claude 原版",port:4208},
  {name:"我的上版",port:4209},
  {name:"清新版",port:4207}
];
const selected = ref(pages.find(p=>p.key===location.hash.slice(1))??pages[0]!);
const wantPair = ref(true);
const current = ref(window.innerWidth < 852 ? 0 : 2);
const phone = ref(false);
const width = ref(0);
const height = ref(0);
const area = ref<HTMLElement>();
const pair = computed(()=>wantPair.value && width.value>=820 && current.value!==0);
const visible = computed(()=>pair.value?[0,current.value]:[current.value]);
function pageHash(){ selected.value = pages.find(p=>p.key===location.hash.slice(1))??pages[0]!; }
function mode(toggle:boolean) {
  if (toggle && current.value===0) current.value=2;
  wantPair.value=toggle;
}
function source(port:number){
  const {key,url}=selected.value;
  const q=new URLSearchParams({ uiState:"sample",uiRole:key==="teacher"?"teacher":"student",
    courseId:key==="lab"?scope.course_id:"course-1" });
  if(key==="read"){q.set("pathType","exam_408");q.set("stageId","OS408-OV-STG-L01");}
  return "http://127.0.0.1:"+port+url+"?"+q;
}
const frameSize = computed(()=>{
  const available = Math.max(1,(width.value-(pair.value?14:0))/visible.value.length-2);
  const target = phone.value?390:pair.value?Math.max(1140,available):available;
  const scale = Math.min(1,available/target);
  return {width:target+"px",height:Math.ceil(Math.max(1,height.value-44)/scale)+"px",
    transform:"scale("+scale+")",transformOrigin:"top left",left:Math.max(0,(available-target*scale)/2)+"px"};
});
const observer=new ResizeObserver(([e])=>{
  if (!e || e.contentRect.width < 1 || e.contentRect.height < 1) return;
  width.value=e.contentRect.width;height.value=e.contentRect.height;
});
onMounted(()=>{observer.observe(area.value!);window.addEventListener("hashchange",pageHash)});
onBeforeUnmount(()=>{observer.disconnect();window.removeEventListener("hashchange",pageHash)});
</script>
<template>
<main>
  <header>
    <strong><i></i> OS 智学伴 <small>本机对照 · 模拟数据</small></strong>
    <nav aria-label="对照页面">
      <a v-for="p in pages" :key="p.key" :href="'#'+p.key" :aria-current="selected.key===p.key?'page':undefined">{{p.title}}</a>
    </nav>
  </header>
  <div class="tools">
    <div class="tabs" aria-label="选择版本">
      <button v-for="(v,i) in versions" :key="v.port" v-show="!pair || i!==0" :aria-pressed="current===i" @click="current=i">{{v.name}}</button>
    </div>
    <span>{{selected.hint}}</span>
    <button class="phone" :aria-pressed="phone" @click="phone=!phone">手机宽度</button>
    <button v-if="width>=820" :aria-pressed="pair" @click="mode(!pair)">{{pair?'切到单页':'并排对比'}}</button>
  </div>
  <div ref="area" class="area">
    <template v-for="(v,i) in versions" :key="v.port">
      <section v-if="width && visible.includes(i)">
        <div class="label"><strong>{{v.name}}</strong><a :href="source(v.port)" target="_blank" rel="noopener">单独打开 ↗</a></div>
        <div class="stage"><iframe :key="selected.key" :title="v.name+' · '+selected.title" :src="source(v.port)" :style="frameSize"></iframe></div>
      </section>
    </template>
  </div>
</main>
</template>
<style scoped>
* {box-sizing:border-box}
main {height:100dvh;display:flex;flex-direction:column;background:#f6f6ef;color:#242433;font:14px/1.5 system-ui,"PingFang SC",sans-serif;padding:0 16px 12px}
header,.label,.tools,nav,.tabs,header strong {display:flex;align-items:center;gap:8px}
header {padding:10px 0;border-bottom:1px solid #dfdfd8;justify-content:space-between;flex-wrap:wrap}
header strong {font-size:17px;letter-spacing:-.02em}
header i {width:15px;height:15px;background:#cced45;border:1px solid #b4d33b;border-radius:5px;box-shadow:4px 3px #b9abff;margin:0 5px 4px 2px}
small,.tools span {font-size:13px;color:#626373;font-weight:450;letter-spacing:0}
nav a,button {text-decoration:none;cursor:pointer;border:1px solid transparent;white-space:nowrap;color:inherit;padding:7px 13px;background:none;font:inherit;border-radius:9px;font-weight:550}
nav a[aria-current] {background:#daeaff;color:#203faa}
.tools {padding:8px 0;gap:9px}
.tools span {margin-right:auto}
.tools button {background:white;border-color:#e0e0dc}
.tabs button[aria-pressed=true],.tools .phone[aria-pressed=true] {background:#304ed2;color:white;border-color:transparent}
.tools .tabs {gap:5px}
.area {display:flex;flex:1;gap:14px;min-height:0}
section {flex:1;min-width:0;overflow:hidden;border:1px solid #dbdedf;border-radius:14px;background:white;display:flex;flex-direction:column}
.label {justify-content:space-between;border-bottom:1px solid #e4e4de;padding:0 16px;height:42px}
.label a {color:#2f4ed1;text-decoration:none;font-size:13px}
.label strong::before {content:"";display:inline-block;background:#b3a7f2;width:10px;height:10px;border-radius:4px;margin-right:8px}
section+section .label strong::before {background:#d2ed58}
.stage {position:relative;flex:1;background:#efefe9;overflow:hidden}
iframe {position:absolute;top:0;border:0;background:#faf9f3}
a:focus-visible,button:focus-visible{outline:2px solid #2f4ed1;outline-offset:2px}
button:hover,nav a:hover {border-color:#8596e6}
@media(max-width:960px){.tools {flex-wrap:wrap}.tools span {width:100%;order:3}.tools .tabs{margin-right:auto}}
@media(max-width:820px){main{padding:0 6px 6px}header{justify-content:center;padding:5px 0}header strong,.phone {display:none}nav{gap:3px;width:100%;justify-content:space-between}nav a,button{padding:8px 6px;font-size:13px}.tools{justify-content:center;gap:2px;padding:4px 0}.tabs {width:100%}.tabs button{flex:1}.tools span{font-size:12px;margin:4px 5px}.label{height:36px}.label strong{font-size:13px}}
</style>
