import { schedule, type Job } from "./learningDemos";
import { atTick, atTime } from "./scheduleLens";
import { challenge,traceTopics,type Run,type TraceSkill,type TraceSheet } from "./workTraces";

export type Focus="contrast"|"rebuild"|"apply";
export function focusFor(mismatch:number,compatible:string|null,probe?:boolean):Focus {
  if(mismatch<0||probe===true)return "apply";
  return compatible&&probe!==false?"contrast":"rebuild";
}
export function adaptation(skill:TraceSkill,correct:boolean){
  if(correct)return "这一步改对了。换一组条件，独立排完整道题。";
  if(skill==="PV")return "下题先缩到四次操作，盯住信号量第一次变负的时刻。";
  if(skill==="SSTF"||skill==="LOOK")return "下题先减到三条请求，集中判断磁头的第一步。";
  return "下题只留两个进程，先练新进程到达时要不要换人。";
}
export function evidenceLine(earlier:string,correct:boolean,review:boolean){
  const from=review?"这次到期复练，":earlier?"上题的顺序符合 "+earlier+"。这次":"这次";
  return from+"独立排对了顺序，"+(correct?"条件改变后也判断对了。下次隔一段时间再试。":"但条件改变后还会出错。下一次先练这个判断。");
}
export function nextMove(skill:TraceSkill,focus:Focus){
  if(focus==="apply")return "换一组条件，不看提示，自己排完所有步骤。";
  const contrasts:Record<TraceSkill,string>={
    SRTF:"这两种规则在新任务到达时分开。先判断此刻能不能抢占。",
    SJF:"短任务到了，先判断正在运行的任务是否必须让位。",
    PV:"把信号量的变化和等待的人数放在一起看。",
    LOOK:"先沿当前方向找，比较一下只看距离会怎样走。",
    SSTF:"不考虑方向，比较每个请求到磁头的距离。"
  };
  if(focus==="contrast")return contrasts[skill];
  if(skill==="PV")return "先不管后面的队列，只算这次 P 或 V 之后的值。";
  if(skill==="LOOK"||skill==="SSTF")return skill==="LOOK"?"先排除当前方向够不到的请求。没有候选时才折返。":"先从当前磁头位置算距离，同距按请求顺序。";
  return "先排除还没到的任务，再看已到任务还要运行多久。";
}

// The solver remains the only authority for the answer. The tutor changes the
// conditions, never the supplied exercise, and never inserts a suggested answer.
export function transfer(skill:TraceSkill,seed:number,focus:Focus,delayed=false):TraceSheet{
  if(skill!=="SRTF"&&skill!=="SJF"){
    const sheet=challenge(skill,seed,delayed);
    if(focus==="rebuild"&&!delayed){
      if(skill==="PV"){
        sheet.fields.initial="1";
        sheet.fields.events=sheet.fields.events.split(" ").slice(0,4).join(" ");
      }else sheet.fields.requests=sheet.fields.requests.split(" ").slice(1).join(" ");
    }
    return sheet;
  }
  const names=["ABC","BCA","CAB","ACB","CBA","BAC"][seed%6];
  const arrival=1+seed%3, left=4+Math.floor(seed/3)%4;
  const change=focus==="apply"?seed%3-1:-1;
  // A close pair isolates preemption. A third arrival tests generalization.
  const jobs=[names[0]+":0 "+(arrival+left),names[1]+":"+arrival+" "+(left+change)];
  if(focus!=="rebuild"||delayed)jobs.push(names[2]+":"+(arrival+2)+" 1");
  if(delayed)jobs.push("D:"+(arrival+4)+" "+(2+seed%3));
  return {kind:"cpu",fields:{algorithm:skill,jobs:jobs.join("; "),work:""}};
}
export function scene(jobs:Job[],preemptive:boolean,t:number){
  const trace=schedule(jobs,preemptive);
  const other=schedule(jobs,!preemptive);
  const tasks=atTick(jobs,trace,t);
  const active=atTime(trace,t)?.id;
  const previous=atTime(trace,t-1)?.id;
  const choices=tasks.filter(j=>j.left>0&&j.arrival<=t);
  return {trace,other,tasks,choices,active,previous};
}
export function decision(run:Run,at:number){
  const t=run.steps[at]?.start;
  if(!run.jobs||t==null)return;
  return {...scene(run.jobs,run.skill==="SRTF",t),t};
}

export function topic(skill:TraceSkill){return skill+" · "+traceTopics[skill]}

// A second decision with exactly one changed condition. Both outcomes are
// derived from the course solver, not from the learner's self-assessment.
export interface Probe { question:string; options:string[]; expected:string; reason:string }
export function verifyTransfer(run:Run):Probe|undefined{
  const jobs=run.jobs;
  if(jobs&&jobs.length>=2){
    const [a,b]=jobs;
    if(a.arrival>=b.arrival||jobs.slice(2).some(j=>j.arrival<=b.arrival))return;
    const left=a.duration-(b.arrival-a.arrival);
    if(left<=1)return;
    const duration=b.duration<left?left:left-1;
    const changed=jobs.map(j=>j===b?{...j,duration}:j);
    const active=scene(changed,run.skill==="SRTF",b.arrival).active!;
    const tie=duration===left;
    return {question:"只把 "+b.id+" 的运行时长改为 "+duration+"。时刻 "+b.arrival+"，谁运行？",
      options:[a.id,b.id].sort(),expected:active,
      reason:a.id+" 还剩 "+left+"，"+b.id+" 需要 "+duration+"。"+(run.skill==="SJF"?"SJF 不抢占。":tie?"同长不抢占，原进程继续。":"新进程严格更短，应当抢占。")};
  }
  if(run.skill==="PV"){
    const s=run.steps.find(step=>step.queue?.length);
    if(!s?.queue)return;
    return {question:"第 "+(run.steps.indexOf(s)+1)+" 步后，若另一个进程立刻执行 V，队首会怎样？",
      options:["直接运行","回到就绪队列","仍然阻塞"],expected:"回到就绪队列",
      reason:"V 唤醒队首 "+s.queue[0]+"，它还要等 CPU 调度才能运行。"};
  }
  if(run.skill==="LOOK"||run.skill==="SSTF"){
    const first=run.steps[0],from=first.from!;
    const destinations=run.steps.map(s=>s.to!);
    const choices=destinations.filter(v=>first.to!>from?v<from:v>from);
    if(!choices.length)return;
    const opposite=choices.sort((a,b)=>Math.abs(a-from)-Math.abs(b-from))[0];
    const target=run.skill==="LOOK"?opposite:first.to!;
    return {question:"从 "+from+" 出发，若磁头先朝"+(first.to!>from?"小":"大")+"磁道号方向移动，按原算法先选哪道？",
      options:[opposite,first.to!].sort((a,b)=>a-b).map(String),expected:String(target),
      reason:run.skill==="LOOK"?"LOOK 先在指定方向找最近请求，选 "+target+"。":"SSTF 只比较距离，初始方向不影响选择。"};
  }
}
export function traceFeedback(run:Run,at:number,compatible:string|null,answer:string|undefined){
  if(!run.jobs||at<0||!run.steps[at])return "";
  const t=run.steps[at].start!;
  const chosen=run.jobs.find(j=>j.id===answer);
  const next=run.alternate?.steps[at];
  if(compatible&&next&&next.start!==t){
    return compatible+" 的第 "+(at+1)+" 段从时刻 "+next.start+" 开始，"+run.skill+" 却在时刻 "+t+" 就要选。先对齐时间，再比较进程。";
  }
  if(chosen&&chosen.arrival>t)return chosen.id+" 到时刻 "+chosen.arrival+" 才来，时刻 "+t+" 还不能选。";
  if(answer&&!chosen)return "进程表中没有 "+answer+"，先检查进程名。";
  return "";
}
