import type { Job,Segment } from "./learningDemos";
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
export function paintRace(root:HTMLElement,jobs:Job[],preemptive:boolean,t:number){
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
  const canChange=preemptive&&prev&&incoming&&prev.left>1&&prev.left<100&&start.choices.length===2;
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
    const equal=canChange&&duration===prev!.left;
    title.textContent=(duration===undefined?"原题":"只改 "+incoming?.id+" 的时长")+" · 时刻 "+t;
    summary.textContent=(equal?"剩余时间相同，不抢占。":"")+(data.active===other?"两条规则此刻都选 "+data.active+"。":
      "此刻 SRTF 选 "+(preemptive?data.active:other)+"，SJF 选 "+(preemptive?other:data.active)+"。");
  }
  draw();
  if(canChange){
    const choices:[string,number|undefined][]=[["原题",undefined],["同样长",prev.left],
      [incoming.left<prev.left?"更长":"更短",prev.left+(incoming.left<prev.left?1:-1)]];
    for(const [label,value] of choices){
      if(value===incoming.left)continue;
      const b=node(controls,"button","",label);
      b.type="button"; b.setAttribute("aria-pressed",String(value===undefined));
      b.onclick=()=>{
        controls.querySelectorAll("button").forEach(c=>c.setAttribute("aria-pressed",String(c===b)));
        draw(value);
      };
    }
  }
}
