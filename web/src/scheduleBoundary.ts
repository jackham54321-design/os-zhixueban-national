import {schedule,type Job} from "./learningDemos";
import {atTime,atTick} from "./scheduleLens";

// Counterexamples concern a single arrival, before any earlier divergence.
// Do not infer a two-way choice when other jobs could change the result.
export function boundary(jobs:Job[],time:number){
  const trace=schedule(jobs,true);
  const ready=atTick(jobs,trace,time).filter(j=>j.left>0&&j.arrival<=time);
  const old=ready.find(j=>j.id===atTime(trace,time-1)?.id);
  const incoming=ready.find(j=>j.arrival===time);
  if(ready.length!==2||!old||!incoming||old.left<=1||
    jobs.filter(j=>j.arrival<=time).length!==2)return;
  const winner=(duration:number)=>atTime(schedule(jobs.map(j=>j.id===incoming.id?{...j,duration}:j),true),time)?.id;
  function check(n:number){
    if(!Number.isInteger(n)||n<1||n>100)return "invalid";
    if(n>=old!.duration)return "notShorter";
    if(winner(n)!==old!.id)return "switch";
    if(winner(n-1)===old!.id)return "smaller";
    return "minimum";
  }
  return {old,incoming,check};
}
export type BoundaryResult="notShorter"|"switch"|"smaller"|"minimum";
export const boundaryDraft:Record<BoundaryResult,string>={
  notShorter:"我没分清原来的总时长和还需要的时间。",
  switch:"我试着找一个总时长更短却不能抢占的例子，但新任务还是抢占了。",
  smaller:"我能让原进程继续，但没找准最小的临界值。",
  minimum:"我已找出不发生抢占的最小值，请让我用另一组数据解释原因。"
};
