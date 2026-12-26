import type { AgentPage } from "./courseAgentContext";
import type { Worksheet, WorkReport } from "./courseAgentApi";
import type { StudyProblem, StudyToolResult } from "./studyTools";
import { readUiPreference, writeUiPreference } from "./uiPreferences";
import {traceTopics,type TraceSkill} from "./workTraces";

export const samples:Record<Worksheet["kind"],Worksheet["fields"]> = {
  replacement:{algorithm:"LRU",frames:"3",refs:"1 2 3 1 4 2 5 1",work:"1 2 3 3 4 4 5 6"},
  paging:{address:"7169",size:"2",unit:"KB",table:"0:8;1:2;2:9;3:7;4:5",work:"3 1024 7 15361"},
  banker:{available:"1 1",matrix:"P0:1 0/3 1;P1:0 2/1 4;P2:1 2/2 2",work:"P0 P2 P1"}
};
export const topics = {
  ...traceTopics,
  FIFO:"先进先出",LRU:"最近最久未使用",OPT:"最佳置换",paging:"分页地址",banker:"安全序列"
};
export type Skill = keyof typeof topics;
export type ClassicSkill=Exclude<Skill,TraceSkill>;
export const skillFor=(p:StudyProblem):ClassicSkill=>p.kind==="replacement"?p.algorithm:p.kind;
// Only concept labels and verified rule choices enter a follow-up draft.
export function followUp(report:WorkReport):string {
  const p=report.trace.input;
  let topic:string;
  if(p.kind==="replacement"){
    topic=report.comparison?"为什么 FIFO 和 LRU 会先换出不同的页，过几步累计缺页数才不同":
      p.algorithm+" 下，怎样区分命中、装入空框和换出已有页";
  }else if(p.kind==="paging"){
    topic=(report.mismatch?.step??4)<=2?"逻辑地址怎样分成页号和页内偏移":"为什么地址转换只替换页号，保留页内偏移";
  }else topic="银行家算法怎样根据已完成的进程更新可用资源，再判断下一个进程";
  return "我想弄懂"+topic+"。请换一个小例子，先让我预测关键一步，等我回答再讲。";
}
export interface Task {problem:StudyProblem; prompt:string; fields:string[]}
export function variant(skill:ClassicSkill, seed:number, delayed=false):Task {
  const n=seed%7+1;
  if(skill==="paging"){
    const page=1+seed%3, size=delayed?4:1+seed%2, offset=23+seed%231;
    const address=page*size*1024+offset;
    const page_table=[0,1,2,3].map(i=>({page:i,frame:4+(n+3*i)%8}));
    return {problem:{kind:"paging",page_table,address,page_size:size,page_unit:"KB"},
      prompt:"按字节编址，每页 "+size+" KB，逻辑地址 "+address+"。页号 → 页框号为 "+page_table.map(e=>e.page+" → "+e.frame).join("、")+"。",
      fields:["页内偏移（B）","物理地址（B）"]};
  }
  if(skill==="banker"){
    // Each process releases a resource needed by the next one.
    const available=[n,2+seed%3], other=delayed?1:0;
    const work=[...available];
    const order=["ABC","BCA","CAB","CBA","BAC","ACB"][seed%6];
    const processes=Array.from(order,(name,i)=>{
      const allocation=[1,1];
      if(i<2)allocation[(i+other)%2]=1+seed%2;
      const maximum=work.map((v,j)=>v+allocation[j]);
      if(i===0)maximum[other]--;
      allocation.forEach((v,j)=>{work[j]+=v});
      return {name,allocation,maximum};
    });
    if(delayed)processes[1].maximum[0]--;
    processes.sort((a,b)=>a.name.localeCompare(b.name));
    return {problem:{kind:"banker",available,processes},
      prompt:"可用资源 ("+available+")。各进程的已分配 / 最大需求如下。\n"+processes.map(p=>p.name+"　("+p.allocation+") / ("+p.maximum+")").join("\n"),
      fields:["安全序列（如 ABC）"]};
  }
  const frame_count=delayed?4:3;
  const base=Array.from({length:frame_count},(_,i)=>(n+3*i)%11);
  const next=(n+3*frame_count)%11;
  const victim=1+seed%(frame_count-1);
  const touches=base.filter((_,i)=>i!==victim);
  if(seed%2)touches.reverse();
  const future=skill==="OPT"?base.filter((_,i)=>i!==seed%frame_count):
    [base[seed%frame_count],base[(seed+1)%frame_count],...(seed%3?[base[0]]:[])];
  const references=[...base,...touches,next,...future];
  return {problem:{kind:"replacement",frame_count,references,algorithm:skill},
    prompt:skill+"，"+frame_count+" 个空页框。依次访问\n"+references.join("  ")+"\n请写出首次换出的页号和最终缺页总次数。",
    fields:["首次换出的页号","缺页总次数"]};
}
// These variants have a unique safe order and a unique first victim, including OPT.
export function expected(result:StudyToolResult):string[] {
  if(result.status!=="computed")throw Error();
  if(result.kind==="banker"){
    const sequence=result.facts.sequence;
    if(result.outcome!=="safe"||!Array.isArray(sequence)||sequence.length!==3)throw Error();
    return [sequence.join("")];
  }
  const values=result.kind==="paging"?[result.facts.offset,result.facts.physical_address]:
    [result.steps.find(s=>s.values?.evicted!=null)?.values?.evicted,result.facts.faults];
  if(!values.every(Number.isSafeInteger))throw Error();
  return values.map(String);
}
export function parseAnswers(skill:Skill, raw:string[]):string[]|null {
  const text=raw.map(s=>s.normalize("NFKC").trim().toUpperCase());
  if(skill==="banker"){
    const order=text[0].replace(/[\s,、→>-]/g,"");
    return [...order].sort().join("")==="ABC"?[order]:null;
  }
  return text.length===2 && text.every(s=>/^\d{1,9}$/.test(s))?text.map(s=>String(Number(s))):null;
}

export type Review = {skill:Skill;due:number;ready?:boolean;stage?:number;key?:string};
export const isDue=(item:Review,now:number)=>item.ready??(item.due<=now);
// The same appointment opens the same problem on another device. No draft
// answers leave the first device. Ordinary, unscheduled practice stays random.
export function practiceSeed(review?:Review){
  if(!review)return Math.floor(Math.random()*10000);
  let seed=17;
  for(const c of [review.skill,review.due,review.stage].join("/")){
    seed=(Math.imul(31,seed)+c.charCodeAt(0))>>>0;
  }
  return seed%10000;
}
export function scopeFor(owner:string,page:AgentPage){
  if(!owner||!page.course_path_binding_id||!page.content_version_id||page.formal_assessment||
     page.exam_question_id||page.school_question_id)return null;
  return {owner,key:JSON.stringify(["worksheet-review",page.course_id,page.path_type,
    page.course_path_binding_id,page.content_version_id])};
}
export type Scope = ReturnType<typeof scopeFor>;
const day=86400000;
export function reviews(scope:Scope, now:number):Review[]{
  if(!scope)return [];
  return (Object.keys(topics) as Skill[]).flatMap(skill=>{
    const due=readUiPreference(scope.owner,scope.key+skill);
    return typeof due==="number"&&Number.isSafeInteger(due)&&due>0&&due>now-7*day&&due<=now+day?[{skill,due}]:[];
  }).sort((a,b)=>a.due-b.due);
}
export function saveReview(scope:Scope,skill:Skill,due:number){
  if(!scope)return false;
  writeUiPreference(scope.owner,scope.key+skill,due);
  const ok=readUiPreference(scope.owner,scope.key+skill)===due;
  if(ok)window.dispatchEvent(new Event("os-coach-change"));
  return ok;
}
