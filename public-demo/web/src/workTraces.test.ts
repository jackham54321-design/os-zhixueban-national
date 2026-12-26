import {expect,it} from "vitest";
import {challenge, compare, parseWork,samples,simulate,type TraceKind,type TraceSkill} from "./workTraces";
import {mergeReviews} from "./workAccount";

it("only points to a rival rule when the whole answer fits",()=>{
  const run=simulate("cpu",samples.cpu);
  expect(run.steps.map(s=>[s.answer,s.start,s.end])).toEqual([["A",0,2],["B",2,4],["C",4,5],["B",5,7],["A",7,12]]);
  expect(compare(run,parseWork("cpu","A A C B"))).toEqual({mismatch:1,compatible:"SJF"});
  expect(compare(run,["A","C"])).toEqual({mismatch:1,compatible:null});
  expect(compare(run,["A","B","C","B","A","C"]).mismatch).toBe(5);
  expect(simulate("cpu",{algorithm:"SRTF",jobs:"A:2 4;B:4 2;C:10 3"}).steps.map(s=>s.start)).toEqual([2,6,10]);
  expect(()=>simulate("cpu",{algorithm:"SRTF",jobs:"A:0 1; A:0 2"})).toThrow();
});
it("releases blocked processes in order without calling them running",()=>{
  const run=simulate("sync",samples.sync);
  expect(run.steps.map(s=>s.value)).toEqual([0,-1,-2,-1,0,1]);
  expect(run.steps.map(s=>s.queue)).toEqual([[],["B"],["B","C"],["C"],[],[]]);
  expect(run.steps[3].reason).toContain("就绪");
  expect(()=>simulate("sync",{initial:"0",events:"A:P A:V"})).toThrow(/仍在阻塞/);
  expect(parseWork("sync","−１，−２")).toEqual(["-1","-2"]);
});
it("LOOK reverses only after exhausting the current direction, SSTF uses input order on ties",()=>{
  const run=simulate("disk",samples.disk);
  expect(run.steps.map(s=>s.to)).toEqual([65,89,42,18]);
  expect(run.metric).toContain("110");
  expect(run.steps[2].reason).toContain("折返");
  expect(compare(run,parseWork("disk",samples.disk.work)).compatible).toBe("SSTF");
  const input={algorithm:"SSTF",start:"50",direction:"NA",requests:"60 50 40 50"};
  expect(simulate("disk",input).steps.map(s=>s.to)).toEqual([50,50,60,40]);
  for(const algorithm of ["SCAN","LOOK"])expect(()=>simulate("disk",{...input,algorithm})).toThrow();
});
it("keeps parameterized drills solvable and the queue invariant intact",()=>{
  for(const skill of ["PV","SRTF","SJF","LOOK","SSTF"] as TraceSkill[])
    for(let i=0;i<60;i++)for(const delayed of [false,true]){
      const {kind,fields}=challenge(skill,i,delayed);
      expect(fields.work).toBe("");
      const run=simulate(kind,fields);
      expect(run.skill).toBe(skill);
      if(skill==="PV")for(const step of run.steps)expect(step.queue?.length).toBe(Math.max(0,-step.value!));
      if(kind==="disk")expect(run.steps.map(s=>s.to).sort()).toEqual(fields.requests.split(" ").map(Number).sort());
      if(kind==="cpu")expect(run.steps.reduce((t,s)=>t+s.end!-s.start!,0)).toBe(
        fields.jobs.split("; ").reduce((sum,p)=>sum+Number(p.split(" ")[1]),0));
      expect(compare(run,parseWork(kind,run.steps.map(s=>s.answer).join(" "))).mismatch).toBe(-1);
    }
  for(const k of Object.keys(samples) as TraceKind[]){
    expect(()=>parseWork(k,"?")).toThrow();
  }
});
it("uses server readiness and keeps other local appointments",()=>{
  const list=mergeReviews([{skill:"PV",due:55},{skill:"LRU",due:22}],
    {keys:{PV:"a"},items:[{skill:"PV",due:100,ready:false}]});
  expect(list).toEqual([{skill:"LRU",due:22},{skill:"PV",due:100,ready:false,key:"a"}]);
});

it("asks for a missing LOOK direction before attempting a trace",()=>{
  for(const direction of ["", "？", "?"])
    expect(()=>simulate("disk",{...samples.disk,direction})).toThrow(/UP.*DOWN/);
});
