<script setup lang="ts">
import {computed,onBeforeUnmount,ref} from "vue";
import {libraryRequest} from "../api";
import CourseGraph from "./CourseGraph.vue";
const props=defineProps<{scope:string;token:string;teacher?:boolean}>();
const stages=["diagnose","foundation","stretch","recall"] as const;
type Stage=typeof stages[number];
type Experiment={concept:string;rule:string;cases:[string,string][]};
type Check={state?:string;goal?:string;calculation?:string;priority?:boolean;agree:boolean;proof?:{kind:string;page:number;text:string};note:string};
type Review={guarded?:boolean;original?:Record<Stage,string[]>;changed?:Stage[];status?:string;evidence_first?:boolean;outline?:string[];distinct_sources?:number;objections?:Record<string,string>;unit:Unit;checks:Record<Stage,Check>;first:Stage[];adopted:boolean};
type Unit={contrast?:Experiment;title:string;course:string;body:string;source:string;quote:string;terms:string[];misconception:string;correction:string;requires:string[];lab:string}&Record<Stage,string[]>;
type Material={sha:string;name:string;kind:string;count:number};
type Card={unit:Unit;book:string;start:number;end:number;slides:string[];exercises:Record<string,number>;supplements?:Record<string,number>};
type Draft={guarded?:boolean;verify?:boolean;name:string;generate:boolean;revision:string;previous:string;cards:Card[];files:Material[];labs:string[]};
type Frame={items:string[];active:number;note:string;extra:string;edges?:string[];visited?:string[]};
type Page={source:string;text:string;page:number;kind:string};
type Answer={mode:string;hits:Page[];text:string;quote?:string;follow?:string};
type Study=Omit<Card,"unit">&{files:Material[];ai:boolean;feedback?:{experiment?:Experiment;contrast?:string[];answer:string;why:string};view:{
 experiment?:Experiment;lessons:string[];current:string;body:string;source:string;terms:string[];requires:string[];
 lab?:{sample:string;title:string;hint:string};quiz:{question?:string;key?:string;choices?:string[];phase:string;due?:number};
 advice:{target?:string;reason?:string}}};
const labels={diagnose:"诊断",foundation:"基础",stretch:"迁移",recall:"隔日复测"};
const opened=ref(false),busy=ref(false),notice=ref(""),name=ref("");
const split=ref(false),portable=ref(true),batchConsent=ref(false),failed=ref<number[]>([]);
const kinds=[["book","教材"],["slides","课件"],["exercises","习题"]] as const;
const inputs:Record<string,File[]>={book:[],slides:[],exercises:[]};
const draft=ref<Draft>(),checked=ref<number[]>([]),chapter=ref(0),unit=computed(()=>draft.value?.cards[chapter.value]?.unit);
const courses=ref<{name:string;rev:string}[]>([]),revision=ref(""),study=ref<Study>(),view=computed(()=>study.value?.view);
const search=ref(""),reply=ref<Answer>(),source=ref<Page>(),params=ref(""),frames=ref<Frame[]>([]),frame=ref(0),live=ref(false);
const selected=ref(""),page=ref(0),file=computed(()=>study.value?.files.find(f=>f.sha===selected.value));
const total=computed(()=>draft.value?.cards.reduce((n,c)=>n+Object.keys(c.exercises).length,0));
const current=computed(()=>frames.value[frame.value]);
const original=ref(""),consent=ref(false);
const first=computed(()=>selected.value===study.value?.book?study.value.start:0);
const end=computed(()=>selected.value===study.value?.book?study.value.end:(file.value?.count??0));
const supplement=ref(false),guarded=ref(false),planned=ref(false),checkFailed=ref<number[]>([]);
const consentScope=computed(()=>portable.value&&guarded.value?`教材、课件摘录、目录及新生成的草稿（千问出题、DeepSeek 复查、千问复核，每讲最多${supplement.value?"四":"三"}次）`:portable.value&&(thorough.value||planned.value)?`教材、课件、习题摘录及目录（每讲至多${planned.value?'一':experimental.value?'五':'三'}次）`:'教材摘录与目录（每讲一次）');
const experiments=ref<number[]>([]),thorough=ref(false),experimental=ref(false),reports=ref<Record<number,Review>>({}),scenario=ref(0),revealed=ref(false);
const edited=ref<Record<number,boolean>>({});
function touched(){uncheck();edited.value[chapter.value]=true}
function priority(i:number){return stages.filter(s=>reports.value[i]?.checks[s].priority).length}
const report=computed(()=>reports.value[chapter.value]);
const experiment=computed(()=>study.value?.feedback?.experiment??view.value?.experiment);
function uncertain(i:number){return stages.filter(s=>reports.value[i]&&!reports.value[i].checks[s].agree).length}
function restore(stage:Stage){
 const old=report.value?.original?.[stage];
 if(!old||!unit.value)return;
 unit.value[stage]=[...old];touched();
}
async function author(d:Draft,index:number){
 const task={revision:d.revision,index,action:"generate",approved_material:true,inspect:portable.value&&thorough.value,preserve:!experimental.value,planned:planned.value&&portable.value,cross_check:portable.value&&guarded.value&&supplement.value};
 if(guarded.value&&portable.value){
   if(!d.verify||!d.guarded)throw Error("未启用复核");
   const base=await api<{unit:Unit;ticket:string}>("standard-draft",task);
   d.cards[index].unit=base.unit;
   checked.value=checked.value.filter(i=>i!==index);
   experiments.value=experiments.value.filter(i=>i!==index);
   edited.value[index]=false;
   delete reports.value[index];
   checkFailed.value=checkFailed.value.filter(i=>i!==index+1);
   notice.value="第 "+(index+1)+" 讲原稿已就绪，正在检查答案和适用条件…";
   if(!alive)return base.unit;
   try{
     const result=await api<Review>("check-standard",{...task,ticket:base.ticket});
     reports.value[index]=result;
     if(result.status!=="complete")checkFailed.value.push(index+1);
     return result.unit;
   }catch{
     checkFailed.value.push(index+1);
     return base.unit;
   }
 }
 if((thorough.value||planned.value)&&portable.value){
  if(!d.verify)throw Error("资料未获准");
  const result=await api<Review>("verify",task);
  edited.value[index]=false;reports.value[index]=result;
  return result.unit;
 }
 delete reports.value[index];
 return api<Unit>("generate",task)
}
function generate(){return guard(async()=>{
 const d=draft.value;if(!d||!consent.value)return;
 notice.value="正在核对本节资料与模型草稿…";
 const result=await author(d,chapter.value);
 d.cards[chapter.value].unit=result;uncheck();consent.value=false;notice.value="已生成候选内容，需重新核对。";
})}
let timer:ReturnType<typeof setInterval>|undefined,alive=true;
function stop(){clearInterval(timer);timer=undefined}
onBeforeUnmount(()=>{stop();alive=false});
const api=<T,>(action:string,body?:unknown)=>libraryRequest<T>(props.token,props.scope,action,body);
async function guard(fn:()=>Promise<void>){
 if(busy.value)return;
 busy.value=true;notice.value="";
 try{await fn()}catch{notice.value="操作未完成。请检查资料、审核内容和课程权限。若版本有变，请重新加载。"}
 finally{busy.value=false}
}
function choose(kind:string,e:Event){
 inputs[kind]=Array.from((e.target as HTMLInputElement).files??[]).sort((a,b)=>a.name.localeCompare(b.name,"zh",{numeric:true}));
 batchConsent.value=false;
}
async function fillMissing(d:Draft,useStandard=false){
 if(!batchConsent.value||!d.generate)return;
 failed.value=[];
 for(const [i,c] of d.cards.entries()){
  if(!alive)return;
  if(c.unit.diagnose[0]||checked.value.includes(i)||edited.value[i])continue;
  notice.value="正在生成第 "+(i+1)+" / "+d.cards.length+" 节，已完成的内容会保留。";
  try{
   const result=useStandard?await api<Unit>("generate",{revision:d.revision,index:i,action:"generate",approved_material:true}):await author(d,i);
   c.unit=result;
   if(!useStandard&&checkFailed.value.includes(i+1)&&reports.value[i]?.status!=="partial")break;
  }catch(e){
   failed.value.push(i+1);
   if(!e||typeof e!=="object"||!("status" in e)||e.status!==422)break;
  }
 }
 batchConsent.value=false;
 notice.value=d.cards.some(c=>!c.unit.diagnose[0])?"还有未完成的章节。手工编辑过的草稿不会被批量替换。":"草稿已生成，逐节核对后即可开放。";
}
function build(){return guard(async()=>{
 if(portable.value&&split.value&&inputs.book.length!==1){notice.value="自动分章请选择一本有连续章节标题的分页教材。";return}
 if(!inputs.book.length){notice.value="请先选择教材。";return}
 if(!name.value){notice.value="请填写课程名。";return}
 const files=[];
 for(const [kind] of kinds)for(const f of inputs[kind]){
  if(!alive)return;
  notice.value="正在提取 · "+f.name;
  const a=await api<{sha:string}>("file",f); files.push({kind,sha:a.sha})
 }
 if(!alive)return;
 notice.value="正在整理章节、实验和习题…";
 draft.value=await api<Draft>("draft",{files,name:name.value,portable:portable.value,split:portable.value&&split.value});
 checkFailed.value=[];edited.value={};experiments.value=[];reports.value={};checked.value=[];chapter.value=0;notice.value="";
 if(portable.value&&batchConsent.value){
  if(!draft.value.generate||((thorough.value||planned.value||guarded.value)&&!draft.value.verify)||(guarded.value&&!draft.value.guarded))notice.value="当前服务未启用模型或材料未获准发送，未调用模型。";
  else await fillMissing(draft.value);
 }
})}
function uncheck(){experiments.value=experiments.value.filter(i=>i!==chapter.value);checked.value=checked.value.filter(i=>i!==chapter.value)}
function approve(){return guard(async()=>{
 const d=draft.value;if(!d)return;
 await api("approve",{revision:d.revision,previous:d.previous,units:d.cards.map(c=>c.unit),checked:checked.value,experiments:experiments.value});
 notice.value="已在本课程开放，学生可以从学习首页进入。";draft.value=undefined;
})}
function reset(){stop();scenario.value=0;revealed.value=false;reply.value=undefined;source.value=undefined;original.value="";frames.value=[];search.value=""}
async function load(index:number,action="open",choice?:number|null){
 const s=await api<Study>("lesson",{revision:revision.value,index,action,choice,ticket:study.value?.view.quiz.key??""});
 reset();chapter.value=index;study.value=s;params.value=s.view.lab?.sample??"";
 selected.value=s.book;page.value=s.start;
}
function refresh(){return guard(async()=>{
 reset();study.value=undefined;courses.value=await api("courses");revision.value=courses.value[0]?.rev??"";
 if(revision.value)await load(0);else notice.value="暂无已开放的课程。"
})}
function toggle(){opened.value=!opened.value;if(!opened.value)stop();else if(!props.teacher)void refresh()}
function go(i:number){return guard(()=>load(i))}
function ask(){return guard(async()=>{
 if(!search.value.trim())return;
 notice.value=live.value?"正在检索和核对引文…":"查找中…";
 reply.value=undefined;
 reply.value=await api<Answer>("lesson",{action:live.value?"ask":"search",index:chapter.value,revision:revision.value,value:search.value});
 notice.value=reply.value.hits.length?"":"本章暂无匹配依据，请补充英文术语或换个关键词。"
})}
function read(id:string,p:number){return guard(async()=>{
 original.value="";
 const f=study.value!.files.find(t=>t.sha===id)!;
 const r=await api<{text:string}>("lesson",{action:"read",index:chapter.value,revision:revision.value,file:id,page:p});
 selected.value=id;page.value=p;source.value={source:f.name,kind:f.kind,page:p+1,text:r.text}
})}
function imagePage(){return guard(async()=>{
 const r=await api<{image:string}>("lesson",{action:"image",index:chapter.value,revision:revision.value,file:selected.value,page:page.value});
 original.value="data:image/png;base64,"+r.image;
})}
function lab(){return guard(async()=>{
 stop();frames.value=[];frame.value=0;
 frames.value=(await api<{frames:Frame[]}>("lesson",{action:"run",revision:revision.value,index:chapter.value,value:params.value})).frames;
})}
function play(){
 stop();frame.value=0;
 timer=setInterval(()=>{if(frame.value<frames.value.length-1)frame.value++;else stop()},1000)
}
</script>
<template>
<section class="library">
<button class="open" type="button" :aria-expanded="opened" @click="toggle"><b>{{teacher?"导入与审核课程":"我的拓展课程"}}</b><span>{{opened?"收起":"打开 →"}}</span></button>
<fieldset v-if="opened" :disabled="busy">
<p role="status" v-if="notice">{{notice}}</p>
<template v-if="teacher">
<template v-if="!draft">
<label>课程名 <input v-model.trim="name" maxlength="60"></label>
<label><input type="checkbox" v-model="portable" @change="batchConsent=false"> 通用建课 · 无需预制模板</label>
<label v-if="portable"><input type="checkbox" v-model="split" @change="batchConsent=false"> 整本教材自动分章</label>
<p v-if="portable">{{split?"上传一本分页教材，章首页需有独立的 Chapter 1 或第 1 章等连续标题。识别后请核对章节范围。":"每个教材文件作为一讲，按文件名顺序排列。"}}课件与习题按章编号。</p>
<p>选择文字版 PDF、DOCX、PPTX、Markdown 或 TXT。额外习题按章分文件，例如 02-习题.pdf。默认本机解析，开放后本课学生可阅读所选资料。</p>
<label v-for="[kind,text] in kinds" :key="kind">{{text}}<input :data-kind="kind" type="file" accept=".pdf,.md,.txt,.pptx,.docx" multiple @change="choose(kind,$event)"></label>
<label v-if="portable"><input type="checkbox" v-model="guarded" @change="batchConsent=false;supplement=false;planned=false;thorough=false;experimental=false"> 标准稿增强核验 · 先保留原题，再逐题检查，可还原（试用）</label>
<label v-if="portable&&guarded"><input type="checkbox" v-model="supplement" @change="batchConsent=false"> 加查一遍当前题目 · 只标疑点，不改答案（每讲多一次）</label>
<details v-if="portable&&!guarded"><summary>其他试验方式{{planned?" · 按学习目标出题":thorough?" · 独立核题":""}}</summary>
<label v-if="portable&&!guarded"><input type="checkbox" v-model="planned" @change="batchConsent=false;thorough=false;experimental=false"> 按学习目标出题 · 逐题定位教材，复算可验证的数值（试用）</label>
<label v-if="portable&&!planned&&!guarded"><input type="checkbox" v-model="thorough" @change="batchConsent=false;experimental=false"> 独立核题 · 保留标准出题，打乱选项盲解并检查解析（每讲三次请求）</label>
<label v-if="portable&&thorough"><input type="checkbox" v-model="experimental" @change="batchConsent=false"> 试验模式 · 多源出题、修订与对照实验（每讲最多五次请求，需额外审核）</label></details>
<label v-if="portable"><input type="checkbox" v-model="batchConsent"> 我有权将{{consentScope}}发送至百炼，自动生成全课草稿</label>
<button class="action" @click="build">生成课程草稿</button>
</template>
<template v-if="draft && unit">
<p class="audit warn" v-if="checkFailed.length">第 {{checkFailed.join("、")}} 讲未完成全部核验，原题已保留。请人工检查，未自动重试。</p>
<h3>{{draft.name}} · 审核 {{checked.length}} / {{draft.cards.length}}</h3>
<div v-if="draft.generate && portable && draft.cards.some(c=>!c.unit.diagnose[0])">
<p v-if="failed.length">待处理章节 · {{failed.join("、")}}</p>
<label><input type="checkbox" v-model="batchConsent"> 确认向百炼发送缺失章节的{{consentScope}}</label>
<button :disabled="!batchConsent" @click="guard(()=>fillMissing(draft!))">仅生成缺失章节</button>
<button v-if="planned||guarded" :disabled="!batchConsent" @click="guard(()=>fillMissing(draft!,true))">改用标准出题补齐空白章节（只发教材摘录与目录）</button></div>
<p>{{draft.files.length}} 份资料 · {{draft.cards.length}} 讲<span v-if="total"> · {{total}} 道已定位习题</span>。请核对原文和题目后逐节确认。</p>
<details v-if="split&&portable"><summary>查看分章范围</summary><p v-for="c in draft.cards" :key="c.unit.title">{{c.unit.title}} · {{c.unit.source}}</p></details>
<select v-model="chapter" aria-label="审核章节" @change="consent=false"><option v-for="(c,i) in draft.cards" :value="i" :key="i">{{checked.includes(i)?"✓ ":uncertain(i)?"待查 "+uncertain(i)+" 题 · ":""}}{{c.unit.title}}</option></select>
<template v-if="draft.generate"><label><input type="checkbox" v-model="consent"> 确认有权将本节{{consentScope}}发送给百炼，生成后会替换本节草稿</label><button :disabled="!consent" @click="generate">AI 生成本节</button></template>
<article v-if="report" class="audit" :class="{warn:uncertain(chapter)}">
<p v-if="edited[chapter]">内容已修改，下方仅保留修改前的核查意见，请按新稿复核。</p>
<template v-if="report.guarded">
<strong>原稿核验 · {{report.changed?.length??0}} 道修订建议</strong>
<p>请确认标答、必要条件和解析。系统未发现疑点的题仍需审阅。</p>
<details><summary>核对教学目标与章节目录</summary>
<ul><li v-for="s in stages" :key="s">{{labels[s]}} · {{report.checks[s].goal||"待核实"}}</li></ul>
<p v-for="h in report.outline" :key="h">{{h}}</p></details>
</template><template v-else-if="report.evidence_first"><strong>本讲出题计划 · 引用 {{report.distinct_sources}} 个不同段落</strong>
<ol><li v-for="s in stages" :key="s">{{labels[s]}} · {{report.checks[s].goal}}</li></ol>
<details v-if="report.outline?.length"><summary>对照教材目录，检查遗漏</summary><p v-for="h in report.outline" :key="h">{{h}}</p></details>
<p>出处定位只说明原文存在。复算只核对算式与选项，仍需检查条件、结论和解释。</p></template>
<template v-else><strong>{{uncertain(chapter)?"重点核对 "+uncertain(chapter)+" 题":"四题盲解一致"}}</strong>
<p v-if="report.objections?.correction" class="audit warn">讲解待核 · {{report.objections.correction}}</p>
<p v-if="report.objections?.contrast" class="audit warn">实验待核 · {{report.objections.contrast}}</p>
<p>{{report.adopted?"已修订并重验。":""}}盲解只核对选择和出处。请另核对讲解、先修与对照实验。</p></template>
<div class="bar"><button v-for="(c,i) in draft.cards" v-show="priority(i)&&!checked.includes(i)" :key="c.unit.title" @click="chapter=i;consent=false">优先 · 第 {{i+1}} 讲 {{priority(i)}} 题</button></div>
</article>
<div :key="chapter" @input="touched" @change="touched">
<p>{{unit.source}}</p><blockquote v-if="!report?.evidence_first">{{unit.quote}}</blockquote><details><summary>核对本节原文</summary><pre>{{unit.body}}</pre></details>
<p v-for="f in draft.files.filter(f=>draft!.cards[chapter].slides.includes(f.sha)||draft!.cards[chapter].supplements?.[f.sha])" :key="f.sha">随本节开放 · {{f.name}}（{{f.count}} 页）</p>
<label>常见误区<textarea v-model="unit.misconception" /></label>
<label>讲解<textarea v-model="unit.correction" /></label>
<label>先修关系（多选）<select multiple v-model="unit.requires"><option v-for="c in draft.cards" :key="c.unit.title" :disabled="c.unit.title===unit.title" :value="c.unit.course+' / '+c.unit.title">{{c.unit.title}}</option></select></label>
<details v-if="unit.contrast" open><summary>条件对照实验</summary>
<label>概念<input v-model="unit.contrast.concept"></label><label>规律<textarea v-model="unit.contrast.rule"/></label>
<div class="cards"><div v-for="(pair,i) in unit.contrast.cases" :key="i">
<label>条件 {{i+1}}<textarea v-model="pair[0]"/></label><label>结果<textarea v-model="pair[1]"/></label></div></div>
</details>
<label v-if="!portable">实验<select v-model="unit.lab"><option value="none">无</option><option v-for="key in draft.labs" :key="key">{{key}}</option></select></label>
<div class="cards"><div v-for="stage in stages" :key="stage"><strong>{{labels[stage]}}</strong>
<details v-if="report" class="audit" :class="{warn:!report.checks[stage].agree}" :open="report.checks[stage].priority??!report.checks[stage].agree">
<summary v-if="report.guarded">{{report.checks[stage].state==="patched"?"修订建议 · 查看原稿":report.checks[stage].priority?"请重点核查":report.checks[stage].state==="local"?"仅完成本地检查":"查看依据"}} · {{report.checks[stage].goal}}</summary>
<summary v-else-if="report.evidence_first">{{report.checks[stage].priority?"待核查":"查看依据"}} · {{report.checks[stage].goal}}</summary>
<summary v-else>{{report.checks[stage].agree?"盲解一致 · 查看依据":report.checks[stage].priority?"优先核查 · 两项检查均有疑点":"待核查 · 展开意见"}}</summary>
<div v-if="report.original&&report.changed?.includes(stage)" class="original-review">
<p v-for="(before,j) in report.original[stage]" :key="j"><b>{{["原题","原答案","原干扰项","原解析"][j]}}</b>　{{before}}</p>
<button type="button" @click="restore(stage)" :disabled="unit[stage].every((s,j)=>s===report?.original?.[stage][j])">还原此题</button>
</div>
<code v-if="report.checks[stage].calculation">{{report.checks[stage].calculation}}</code><p>{{report.checks[stage].note}}</p><pre v-if="report.checks[stage].proof">{{report.checks[stage].proof?.kind}} · 第 {{report.checks[stage].proof?.page}} 页
{{report.checks[stage].proof?.text}}</pre></details>
<label v-for="(l,i) in ['题干','正确项','干扰项','解释']" :key="i">{{l}}<textarea v-model="unit[stage][i]" /></label></div></div>
</div>
<label v-if="unit.contrast"><input type="checkbox" v-model="experiments" :value="chapter" @change="checked=checked.filter(i=>i!==chapter)"> 已单独核对两个条件与预测，同意开放本节对照实验（默认不开放）</label>
<div class="bar"><label><input type="checkbox" v-model="checked" :value="chapter"> 本节已核对</label>
<button @click="chapter++;consent=false" :disabled="chapter+1>=draft.cards.length">下一节</button>
<button class="action" :disabled="checked.length!==draft.cards.length" @click="approve">确认并向本课学生开放</button></div>
</template></template>
<template v-else>
<div class="bar"><select v-if="courses.length" v-model="revision" aria-label="拓展课程" @change="study=undefined;go(0)"><option v-for="c in courses" :key="c.rev" :value="c.rev">{{c.name}}</option></select><button @click="refresh">重新加载</button></div>
<template v-if="study && view">
<select aria-label="学习章节" :value="chapter" @change="go(Number(($event.target as HTMLSelectElement).value))"><option v-for="(title,i) in view.lessons" :key="title" :value="i">{{title.split(" / ").at(-1)}}</option></select>
<div class="cards"><div>
<h3>独立练习</h3>
<p v-if="view.advice.reason">{{view.advice.reason}}</p>
<button v-if="view.advice.target && view.advice.target!==view.current" @click="go(view.lessons.indexOf(view.advice.target))">{{view.advice.target}} →</button>
<blockquote v-if="study.feedback">{{study.feedback.answer}} · {{study.feedback.why}}</blockquote>
<article v-if="experiment" class="audit" :key="view.current">
<strong>换个条件试试 · {{experiment.concept}}</strong>
<p>先预测结果，再揭晓。切换条件，观察结论什么时候改变。</p>
<div class="bar"><button v-for="(pair,i) in experiment.cases" :key="i" :aria-pressed="scenario===i" :class="{action:scenario===i}" @click="scenario=i;revealed=false">{{pair[0]}}</button></div>
<button v-if="!revealed" @click="revealed=true">看预测结果</button>
<div v-else aria-live="polite"><strong>{{experiment.cases[scenario][1]}}</strong><p>{{experiment.rule}}</p></div>
</article>
<p class="prompt">{{view.quiz.question??(view.quiz.due?"复习时间 · "+new Date(view.quiz.due*1000).toLocaleString():"本轮已结束，可继续学习其他章节。")}}</p>
<div class="bar" v-if="view.quiz.choices"><button v-for="(v,j) in [...view.quiz.choices,'没把握']" :key="j" @click="guard(()=>load(chapter,'answer',j===2?null:j))">{{v}}</button></div>
<p>仅保存本人的自测进度，不计入原课成绩。</p>
<template v-if="view.lab"><h3>{{view.lab.title}}</h3><label>{{view.lab.hint}}<input v-model="params"></label><button @click="lab">推演</button>
<template v-if="current"><CourseGraph v-if="current.edges && current.visited" :edges="current.edges" :visited="current.visited" :items="current.items" />
<div class="bar"><b v-for="(v,i) in current.items" :key="i" :class="{active:i===current.active}">{{v}}</b></div><p>{{current.note}} {{current.extra}}</p>
<div class="bar"><button @click="stop();frame--" :disabled="!frame">上一步</button><button @click="play">播放</button><button @click="stop();frame++" :disabled="frame+1>=frames.length">下一步</button></div></template></template>
</div><div>
<h3>问本章</h3><p>{{view.terms.join(" · ")}}</p>
<textarea v-model="search" aria-label="本章问题" placeholder="输入问题或原文关键词"></textarea>
<label v-if="study.ai"><input type="checkbox" v-model="live"> 在线讲解 · 向百炼发送问题及本章教材片段</label>
<button class="action" @click="ask">{{live?"提问并核对":"检索资料"}}</button>
<template v-if="reply"><p>{{reply.mode}}</p><p>{{reply.text}}</p><blockquote v-if="reply.quote">{{reply.quote}}</blockquote><p>{{reply.follow}}</p>
<details v-for="hit in reply.hits" :key="hit.source+hit.page"><summary>{{hit.source}} · 第 {{hit.page}} 页</summary><pre>{{hit.text}}</pre></details></template>
</div></div>
<h3>教材与课件</h3>
<div class="bar"><select v-model="selected" aria-label="资料文件" @change="page=first;source=undefined;original=''"><option v-for="f in study.files" :key="f.sha" :value="f.sha">{{f.name}} · {{f.count}} 页</option></select>
<button @click="read(selected,page)">查看第 {{page+1}} 页</button>
<button @click="read(selected,page-1)" :disabled="page<=first">上一页</button><button @click="read(selected,page+1)" :disabled="page+1>=end">下一页</button></div>
<div class="bar"><button v-for="f in study.files.filter(t=>study!.slides.includes(t.sha))" :key="f.sha" @click="read(f.sha,0)">{{f.name}}</button></div>
<h3 v-if="Object.keys(study.exercises).length">章末习题 · 按题号查原文</h3>
<div class="bar"><button v-for="(p,id) in study.exercises" :key="id" @click="read(study!.book,p)">{{id}}</button></div>
<article v-if="source"><strong>{{source.source}} · 第 {{source.page}} 页</strong>
<button v-if="source.source.toLowerCase().endsWith('.pdf')" @click="original?original='':imagePage()">{{original?'返回文字':'查看原页图表'}}</button>
<img v-if="original" :src="original" alt="原始资料页面" style="width:100%"><pre v-else>{{source.text||"此页没有可选文字"}}</pre></article>
</template></template>
</fieldset></section></template>
<style scoped>
.original-review{background:#fff;padding:10px;border-radius:10px;margin:10px 0}.original-review b{color:#4036a1}
.audit{padding:12px 16px;background:#eff9e1;border-radius:12px;margin:10px 0}.audit.warn{background:#fff0da}.audit p{margin:5px 0}
.library{background:#fff;border:1px solid #dfdfd8;border-radius:16px;margin:15px 0;color:#252538;font-size:16px;line-height:1.6;overflow-wrap:anywhere}
.open,.bar{display:flex;align-items:center;gap:9px;flex-wrap:wrap}
.library .open{justify-content:space-between;width:100%;border:0;padding:15px 18px;background:#fff;border-radius:16px}
.open b{font-size:18px}.open span{color:#364ecb}fieldset{min-width:0;border:0;padding:4px 18px 18px;margin:0}
button,select,textarea,input:not([type=checkbox]){font:inherit;min-height:44px;border-radius:11px;border:1px solid #d8d9e4;background:white;color:#242437;padding:9px 12px;max-width:100%;min-width:0}
input:not([type=checkbox]),textarea,select{display:block;width:100%}.bar select{flex:1;min-width:150px}.bar{margin:12px 0}
textarea{resize:vertical}label{display:block;margin:10px 0}button,summary{cursor:pointer}button:hover{background:#f3f1ff}button:disabled{opacity:.5}
.action{background:#354cc9;color:white}.action:hover{background:#203799}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(310px,100%),1fr));gap:14px;margin:16px 0}
@media(min-width:1050px){.cards:has(>div:nth-child(4)){grid-template-columns:repeat(2,minmax(0,1fr))}}
.cards>div,article{min-width:0;background:#faf9f4;padding:16px;border-radius:14px}
blockquote{margin:12px 0;background:#f0f9ce;padding:12px;border-radius:10px}pre{white-space:pre-wrap;max-height:360px;overflow:auto;font:inherit;overflow-wrap:anywhere}
h3,.prompt{font-size:19px;font-weight:650}.bar b{background:#d8ccff;padding:10px;border-radius:8px}.bar .active{background:#d8f669}
@media(max-width:560px){fieldset{padding:6px 12px 14px}.cards>div{padding:12px}}
</style>
