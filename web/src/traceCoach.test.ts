import {it,expect} from "vitest";
import {decision,focusFor,traceFeedback,transfer,verifyTransfer} from "./traceCoach";
import {simulate,samples,type TraceSkill} from "./workTraces";
it("distinguishes segment number from clock time without inferring an unseen rule",()=>{
 const run=simulate("cpu",samples.cpu);
 expect(decision(run,1)?.choices.map(j=>j.left)).toEqual([5,4]);
 expect(traceFeedback(run,1,"SJF","C")).toContain("时刻 7");
 expect(traceFeedback(run,1,null,"C")).toContain("时刻 4");
 expect(traceFeedback(run,1,null,"C")).not.toContain("SJF");
 expect(focusFor(1,"SJF",false)).toBe("rebuild");
 expect(focusFor(1,"SJF",true)).toBe("apply");
});
it("asks an answerable changed-condition question on every fresh exercise",()=>{
 for(const skill of ["SJF","SRTF","PV","LOOK","SSTF"] as TraceSkill[])
 for(const aim of ["rebuild","contrast","apply"] as const)
 for(const delayed of [true,false])
 for(let n=0;n<24;n++){
  const sheet=transfer(skill,n,aim,delayed);
  expect(sheet.fields.work).toBe("");
  const run=simulate(sheet.kind,sheet.fields);
  const q=verifyTransfer(run)!;
  expect(q.options).toContain(q.expected);
  expect(new Set(q.options).size).toBeGreaterThan(1);
  if(run.jobs){
   const [a,b]=run.jobs;
   expect(q.expected).toBe(skill==="SJF"||b.duration<a.duration-b.arrival?a.id:b.id);
  }
 }
});
