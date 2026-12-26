import {schedule, type Job} from "./learningDemos";
import {atTick,explainTick} from "./scheduleLens";

export const traceTopics={SJF:"短作业优先",SRTF:"最短剩余时间",PV:"信号量与阻塞",SSTF:"最短寻道优先",LOOK:"LOOK 磁盘调度"};
export type TraceSkill=keyof typeof traceTopics;
export type TraceKind="cpu"|"sync"|"disk";
export type TraceSheet={kind:TraceKind;fields:Record<string,string>};
export const traceTitles={cpu:"CPU 调度",sync:"进程同步",disk:"磁盘调度"};
export const samples: Record<TraceKind,Record<string,string>>={
  cpu:{algorithm:"SRTF",jobs:"A:0 7; B:2 4; C:4 1",work:"A C B"},
  sync:{initial:"1",events:"A:P B:P C:P A:V B:V C:V",work:"0 0 0 1 2 3"},
  disk:{algorithm:"LOOK",start:"50",direction:"UP",requests:"18 42 65 89",work:"42 65 89 18"}
};
export const fields:Record<TraceKind,Record<string,string>>={
  cpu:{algorithm:"算法 · SJF 或 SRTF",jobs:"进程名:到达时刻 运行时长（分号分行）",work:"我的甘特图顺序（连续同名合并，省略空闲）"},
  sync:{initial:"信号量初值",events:"操作顺序 · 进程名:P 或 进程名:V",work:"每次操作后的信号量值（保留负号）"},
  disk:{algorithm:"算法 · SSTF 或 LOOK",start:"起始磁道",direction:"方向 · UP 递增 / DOWN 递减 / SSTF 填 NA",requests:"静态请求队列",work:"我的服务次序（只填请求，不加起点）"}
};
export const rules={
  cpu:"忽略切换开销。SJF 不抢占，SRTF 仅在剩余时间严格更短时抢占。空闲时同长按到达先后、再按进程名排序。",
  sync:"单个记录型信号量，P 先减，V 先加。按等待顺序唤醒，唤醒只意味着就绪。",
  disk:"请求同时到达。SSTF 同距按队列顺序，LOOK 到该方向最后一个请求再折返，不跑到盘边。"
};
export interface Tick {
  title:string; answer:string; before:string; after:string; reason:string;
  start?:number;end?:number;from?:number;to?:number;queue?:string[];value?:number;
}
export interface Run {
  jobs?:Job[];
  skill:TraceSkill; steps:Tick[]; metric:string;
  alternate?: {label:string;steps:Tick[]};
}
function requireInput(ok:unknown,message:string):asserts ok {if(!ok)throw new Error(message)}
const split=(v:string)=>v.trim().toUpperCase().split(/[\s,，、;；→]+/);
function uint(v:string,max=9999){
  requireInput(/^\d{1,5}$/.test(v)&&Number(v)<=max,"请填写 0 到 "+max+" 的整数。");
  return Number(v);
}
function cpu(jobs:Job[],mode:"SJF"|"SRTF"):Tick[]{
  const trace=schedule(jobs,mode==="SRTF");
  return trace.map(({id,start,end})=>{
    const tasks=atTick(jobs,trace,start);
    const contenders=tasks.filter(p=>p.state==="运行"||p.state==="等待");
    return {title:"时刻 "+start,answer:id,start,end,
      before:"可运行 · "+contenders.map(p=>p.id+" 剩 "+p.left).join("，"),
      after:id+" 运行至 "+end+"，还需 "+(tasks.find(p=>p.id===id)!.left-end+start),
      reason:explainTick(tasks,trace,start,mode)};
  });
}
function disk(start:number,requests:number[],mode:"SSTF"|"LOOK",up:boolean):Run{
  const steps:Tick[]=[], waiting=[...requests];
  let total=0, head=start;
  while(waiting.length){
    const from=head;
    const ahead=()=>waiting.filter(n=>up?n>=from:n<=from);
    const heading=up?"递增":"递减";
    const reverse=mode==="LOOK"&&!ahead().length;
    if(reverse)up=!up;
    const candidates=mode==="SSTF"?waiting:ahead();
    const distance=(n:number)=>Math.abs(n-from);
    const to=candidates.reduce((a,b)=>distance(a)<=distance(b)?a:b);
    total+=distance(to);
    steps.push({title:"磁头在 "+from+" 道",answer:String(to),from,to,
      before:(mode==="LOOK"?"方向"+heading+" · ":"")+"待处理 · "+waiting.join("、"),
      after:"移动 "+distance(to)+" 道，累计 "+total+" 道",
      reason:mode==="SSTF"?"比较距离："+waiting.map(n=>n+" 道相距 "+distance(n)).join("，")+"。同距按原顺序。":
        (reverse?"原方向已无请求，折返。":"")+(to===from?"当前位置有请求，无需移动。":(up?"向磁道号增大的方向":"向磁道号减小的方向")+"找最近请求。")});
    head=to;waiting.splice(waiting.indexOf(to),1);
  }
  return {skill:mode,steps,metric:"总移动量 "+total+" 道"};
}
function semaphore(initial:number,events:string[]):Run{
  const queue:string[]=[],steps:Tick[]=[];
  let value=initial;
  for(const event of events){
    const match=/^([A-Z][A-Z0-9]{0,5}):([PV])$/.exec(event);
    requireInput(match,"每项操作请写成 A:P 或 B:V，用空格隔开。");
    const [,name,op]=match;
    requireInput(!queue.includes(name),"第 "+(steps.length+1)+" 步的 "+name+" 仍在阻塞，不能执行操作。请核对事件次序。");
    const before="S = "+value+" · 等待队列 "+(queue.join(" → ")||"空");
    let reason:string;
    if(op==="P"){
      value--;
      if(value<0)queue.push(name);
      reason=value<0?"减一后小于零，"+name+" 阻塞。负值的绝对值等于等待数。":"减一后仍非负，"+name+" 获得许可，不阻塞。";
    }else{
      value++;
      const next=queue.shift();
      reason=next?"加一后仍不大于零，唤醒队首 "+next+"，它进入就绪态。":"没有等待者，增加一个可用许可。";
    }
    steps.push({title:name+" 执行 "+op,answer:String(value),before,after:"S = "+value,reason,value,queue:[...queue]});
  }
  return {skill:"PV",steps,metric:"最终等待 "+queue.length+" 个进程"};
}
export function simulate(kind:TraceKind,f:Record<string,string>):Run {
  if(kind==="disk" && f.algorithm?.trim().toUpperCase()==="LOOK")
    requireInput(f.direction?.trim()&&!/[?？]/.test(f.direction),"LOOK 需要初始方向。向大磁道号移动填 UP，向小磁道号移动填 DOWN。");
  requireInput(Object.keys(fields[kind]).filter(k=>k!=="work").every(k=>f[k]?.trim()&&!/[?？]/.test(f[k])),"先补全没读清的条件。");
  const mode=f.algorithm?.toUpperCase().trim();
  if(kind==="cpu"){
    requireInput(mode==="SJF"||mode==="SRTF","请明确是 SJF 还是 SRTF。");
    const jobs=f.jobs.trim().toUpperCase().split(/[;；\n]+/).map(row=>{
      const match=/^\s*([A-Z][A-Z0-9]{0,5})\s*[:：]\s*(\d+)[ ,，]+(\d+)\s*$/.exec(row);
      requireInput(match,"按 A:0 7; B:2 4 填写进程名、到达时刻与时长。");
      const duration=uint(match[3],100);
      requireInput(duration>0,"运行时长必须大于零。");
      return {id:match[1],arrival:uint(match[2],999),duration};
    });
    requireInput(jobs.length>=2&&jobs.length<=8&&new Set(jobs.map(j=>j.id)).size===jobs.length,"请填 2 至 8 个不重名的进程。");
    const label=mode==="SJF"?"SRTF":"SJF";
    const steps=cpu(jobs,mode);
    return {skill:mode,jobs,steps,metric:"完成时刻 "+steps.at(-1)!.end,alternate:{label,steps:cpu(jobs,label)}};
  }
  if(kind==="sync"){
    const events=split(f.events.replaceAll("：",":"));
    requireInput(events.length<=24,"最多核对 24 步操作。");
    return semaphore(uint(f.initial,99),events);
  }
  const requests=split(f.requests).map(v=>uint(v));
  requireInput(requests.length<=24,"最多核对 24 个请求。");
  const start=uint(f.start),dir=f.direction.trim().toUpperCase();
  requireInput(mode==="LOOK"||mode==="SSTF","支持 SSTF 或 LOOK。SCAN 还需边界条件，不能当作 LOOK。");
  requireInput(mode==="SSTF"?dir==="NA":["UP","DOWN"].includes(dir),"LOOK 请填 UP 或 DOWN，SSTF 填 NA。");
  const r=disk(start,requests,mode,dir==="UP");
  if(mode==="LOOK")r.alternate={label:"SSTF",steps:disk(start,requests,"SSTF",true).steps};
  return r;
}
export function parseWork(kind:TraceKind,text:string):string[]{
  requireInput(text.trim()&&!/[?？]/.test(text),"请补齐作答，不能用问号猜测。");
  const parts=split(text.normalize("NFKC").replaceAll("−","-"));
  requireInput(parts.length<=48,"作答过长，请检查分隔符。");
  if(kind==="cpu"){
    requireInput(parts.every(p=>/^[A-Z][A-Z0-9]{0,5}$/.test(p)),"请用空格分隔每段进程名。");
    return parts.filter((p,i)=>!i||p!==parts[i-1]);
  }
  return parts.map(v=>{
    requireInput((kind==="sync"?/^-?\d{1,3}$/:/^\d{1,5}$/).test(v),"每一步填一个整数，用空格分隔。");
    return String(Number(v));
  });
}
export function compare(run:Run,work:string[]){
  const expected=run.steps.map(s=>s.answer);
  const at=expected.findIndex((x,i)=>x!==work[i]);
  const mismatch=at<0&&work.length>expected.length?expected.length:at;
  const alt=run.alternate;
  const compatible=alt&&alt.steps.length===work.length&&alt.steps.every((s,i)=>s.answer===work[i]);
  return {mismatch,compatible:mismatch>=0&&compatible?alt.label:null};
}
export function challenge(skill:TraceSkill,seed:number,delayed:boolean):TraceSheet{
  const n=seed%5, swap=seed%2===0;
  if(skill==="PV"){
    const actors=["ABC","BAC","CAB"][seed%3];
    const [a,b,c]=actors;
    const initial=delayed?(swap?0:1):(swap?1:2);
    const events=delayed?[a+":P",b+":P",c+":V",c+":V",a+":P",b+":V"]:
      [a+":P",b+":P",c+":P",a+":V",b+":V"];
    return {kind:"sync",fields:{initial:String(initial),events:events.join(" "),work:""}};
  }
  if(skill==="SJF"||skill==="SRTF"){
    const durations=swap?[7+n,2,3]:[5+n,7,1];
    if(delayed)durations.push(2+n);
    const ids=["ABC","BCA","CAB"][seed%3];
    return {kind:"cpu",fields:{algorithm:skill,jobs:durations.map((d,i)=>(ids[i]??"D")+":"+[0,2,3,5][i]+" "+d).join("; "),work:""}};
  }
  return {kind:"disk",fields:{algorithm:skill,start:String(47+n),direction:skill==="SSTF"?"NA":swap?"UP":"DOWN",
    requests:[12+n,43-n,65+n,82-n,...(delayed?[55+n,25]:[])].join(" "),work:""}};
}
