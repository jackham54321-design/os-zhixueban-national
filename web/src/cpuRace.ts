import type { Job,Segment } from "./learningDemos";
import {boundary,type BoundaryResult} from "./scheduleBoundary";
import {explainTick} from "./scheduleLens";
import {scene} from "./traceCoach";

export function node<K extends keyof HTMLElementTagNameMap>(parent:HTMLElement,tag:K,cls:string,text=""){
  const element=document.createElement(tag);
  element.className=cls;
  element.textContent=text;
  parent.append(element);
  return element;
}
export function remaining(parent:HTMLElement, jobs:Job[], t:number,preemptive:boolean){
  const frame=scene(jobs,preemptive,t);
  const rows=node(parent,"div","race-bars");
  const peak=Math.max(...frame.choices.map(c=>c.left));
  for(const task of frame.choices){
    const row=node(rows,"div","race-meter");
    node(row,"b","",task.id);
    const scale=node(row,"div","race-scale");
    const fill=node(scale,"div","ink-"+jobs.findIndex(j=>j.id===task.id));
    fill.style.width=(100*task.left/peak)+"%";
    if(peak<=12)fill.style.setProperty("--unit",100/task.left+"%");
    node(row,"span","","剩 "+task.left);
  }
}

// Aligned elapsed time, including genuine gaps. Short spans are also given
// an accessible interval label; no minimum width that distorts the clock.
export function paintRace(root:HTMLElement,jobs:Job[],preemptive:boolean,t:number,onTry?:(result:BoundaryResult)=>void){
  const start=scene(jobs,preemptive,t);
  const prev=start.choices.find(j=>j.id===start.previous);
  const incoming=start.choices.find(j=>j.arrival===t);
  root.replaceChildren();
  root.classList.add("race");
  const title=node(root,"div","race-heading","时刻 "+t+" · 两种规则怎么选？");
  const output=node(root,"div","race-output");
  const controls=node(root,"div","race-controls");
  const summary=node(root,"p","race-summary");
  summary.setAttribute("role","status");
  const problem=preemptive?boundary(jobs,t):undefined;
  const canChange=problem&&prev&&incoming;
  const reason=node(root,"p","race-reason");
  const detail=node(root,"details","race-task");
  detail.hidden=!problem;
  function draw(duration?:number){
    const current=jobs.map(j=>j.id===incoming?.id&&duration!=null?{...j,duration}:j);
    const data=scene(current,preemptive,t);
    const end=Math.max(data.trace.at(-1)!.end,data.other.at(-1)!.end);
    output.replaceChildren();
    remaining(output,current,t,preemptive);
    const plot=node(output,"div","race-plot");
    const pos=(x:number)=>x*100/end+"%";
    const series=(label:string,trace:Segment[])=>{
      node(plot,"b","race-key",label);
      const line=node(plot,"div","race-line");
      for(const s of trace){
        const bar=node(line,"span","ink-"+jobs.findIndex(j=>j.id===s.id));
        bar.style.left=pos(s.start); bar.style.width=pos(s.end-s.start);
        const text=s.id+" · "+s.start+" 到 "+s.end;
        bar.title=text;bar.setAttribute("aria-label",text);
        const inner=node(bar,"b","",s.id);
        if(s.id.length>2)inner.hidden=true;
      }
    };
    series(preemptive?"SRTF":"SJF",data.trace);
    series(preemptive?"SJF":"SRTF",data.other);
    const marker=node(plot,"div","race-cursor");
    marker.style.left=pos(t);
    const axis=node(plot,"div","race-axis");
    node(axis,"span","","0");
    if(t/end>.12&&t/end<.88)node(axis,"b","",String(t)).style.left=pos(t);
    node(axis,"span","",String(end));
    const other=data.other.find(s=>s.start<=t&&s.end>t)?.id;
    const equal=canChange&&(duration??incoming.left)===prev.left;
    reason.hidden=!!equal;
    reason.textContent=explainTick(data.tasks,data.trace,t,preemptive?"SRTF":"SJF");
    root.dataset.mode=duration==null?"original":"changed";
    title.textContent=(duration===undefined?"原题":"只改 "+incoming?.id+" 的时长　"+incoming?.duration+" → "+duration)+" · 时刻 "+t;
    summary.textContent=(equal?"剩余时间相同，不抢占。":"")+(data.active===other?"两条规则此刻都选 "+data.active+"。":
      "此刻 SRTF 选 "+(preemptive?data.active:other)+"，SJF 选 "+(preemptive?other:data.active)+"。");
  }
  draw();
  if(canChange){
    const choices:[string,number|undefined][]=[["原题",undefined],["同样长",prev.left],
      [incoming.left<prev.left?"更长":"更短",prev.left+(incoming.left<prev.left?1:-1)]];
    node(detail,"summary","","我来出反例");
    const old=prev.id,id=incoming.id;
    node(detail,"p","",old+" 总共需要 "+prev.duration+"。只改 "+id+" 的时长，让它总用时更短，却不能在时刻 "+t+" 抢占 "+old+"。最少填几？");
    const row=node(detail,"div","race-answer");
    const input=node(row,"input","");
    input.inputMode="numeric";input.autocomplete="off";input.maxLength=3;
    input.setAttribute("aria-label",id+" 的最短时长");
    const submit=node(row,"button","","验证反例");submit.type="button";
    const reply=node(detail,"p","race-reply");reply.setAttribute("role","status");
    const setActive=(el?:HTMLElement)=>controls.querySelectorAll("button").forEach(c=>c.setAttribute("aria-pressed",String(c===el)));
    const reset=()=>{reply.textContent="";input.value=""};
    detail.ontoggle=()=>{if(!detail.open){reset();setActive(controls.querySelector("button")!);draw()}};
    input.oninput=()=>{reply.textContent=""};
    submit.onclick=()=>{
      const n=Number(input.value.trim());
      const result=problem.check(n);
      if(result==="invalid"||!/^\d+$/.test(input.value.trim())){
        reply.textContent="请填 1 到 100 之间的整数。";return;
      }
      setActive(n===incoming.duration?controls.querySelector("button")!:undefined);draw(n===incoming.duration?undefined:n);onTry?.(result);
      reply.textContent={
        notShorter:"先看总时长。"+n+" 没有比 "+prev.duration+" 短。",
        switch:id+" 仍会抢占。试着增大时长，同时保持比 "+prev.duration+" 短。",
        smaller:"这个反例成立！但再少 1 也行。试着找到最小值。",
        minimum:"找到了！填 "+n+" 时 "+old+" 继续，减到 "+(n-1)+" 就换成 "+id+"。决定抢占的是剩余时间。"
      }[result];
    };
    input.onkeydown=e=>{if(e.key==="Enter"){e.preventDefault();submit.click()}};
    for(const [label,value] of choices){
      if(value===incoming.left)continue;
      const b=node(controls,"button","",label);
      b.type="button"; b.setAttribute("aria-pressed",String(value===undefined));
      b.onclick=()=>{
        reset();setActive(b);
        draw(value);
      };
    }
  }
}
