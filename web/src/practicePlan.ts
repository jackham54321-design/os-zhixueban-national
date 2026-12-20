import { traceTopics,type TraceSkill } from "./workTraces";
import {type Focus} from "./traceCoach";
export interface Appointment { skill:TraceSkill; due:number; level:number; focus:Focus; seed:number }
const day=86400000;
const storageKey=(skill:TraceSkill)=>"os-practice:next:"+skill;
export const skills=Object.keys(traceTopics) as TraceSkill[];
export function appointment(skill:TraceSkill):Appointment|undefined{
  const raw=localStorage.getItem(storageKey(skill));
  if(!raw)return;
  const a=JSON.parse(raw);
  if(a?.skill!==skill||!Number.isSafeInteger(a.due)||a.due<1||!Number.isInteger(a.level)||a.level<0||a.level>2||
    !Number.isSafeInteger(a.seed)||a.seed<0||a.seed>1e9||!["contrast","rebuild","apply"].includes(a.focus))throw Error("plan");
  return a;
}
export function planNext(skill:TraceSkill,focus:Focus,seed:number,now:number,review?:Appointment){
  const level=review&&review.skill===skill&&review.due<=now&&focus==="apply"?review.level+1:0;
  if(level>=3)return;
  return {skill,due:now+day*[1,3,7][level],level,focus,seed};
}
// Require an explicit choice and the same pending task before changing a reminder.
export function updatePlan(skill:TraceSkill,previous?:Appointment,next?:Appointment) {
  try{
    if(JSON.stringify(appointment(skill))!==JSON.stringify(previous)||next&&next.skill!==skill)return false;
    if(next)localStorage.setItem(storageKey(skill),JSON.stringify(next));
    else localStorage.removeItem(storageKey(skill));
    return JSON.stringify(appointment(skill))===JSON.stringify(next);
  }catch{return false}
}
