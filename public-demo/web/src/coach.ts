import type { InjectionKey } from "vue";
import type { StudyProblem } from "./studyTools";

export const launchCoach: InjectionKey<(course:string,seed?:Problem)=>Promise<boolean>> = Symbol("launch-coach");
export type Problem = Extract<StudyProblem,{kind:"replacement"}>;
export type Challenge = { problem:Problem; prediction:number|"hit"|"empty"|"unsure"; transfer:boolean };
export type Row = { reference:number; hit:boolean; evicted:number|null; frames:(number|null)[]; faults:number };
export type Trace = { event:"trace"; algorithm:Problem["algorithm"]; rows:Row[] };
export type Compare = { event:"compare"; algorithm:Problem["algorithm"]; rows:Row[]; split:number|null };
export type Decision = { event:"decision"; correct:boolean; expected:Challenge["prediction"];
  action:"transfer"|"contrast"|"rebuild"|"stop"; rule:string; hint:string; observation:string;
  concept:"KP-05-024"|"KP-05-027"; next:Problem|null };

const validNumber=(n:unknown)=>typeof n==="number"&&Number.isInteger(n)&&n>=0&&n<=1000000;
export function isProblem(p:Problem):boolean {
  return !!p && p.kind==="replacement" && ["FIFO","LRU","OPT"].includes(p.algorithm) &&
    Number.isInteger(p.frame_count)&&p.frame_count>=1&&p.frame_count<=8 &&
    Array.isArray(p.references)&&p.references.length>0&&p.references.length<=64&&p.references.every(validNumber);
}
export function readRefs(text:string) {
  const pieces=text.trim().split(/[\s,，、;；→]+/);
  return pieces.length<=64&&pieces.every(x=>/^\d{1,7}$/.test(x)&&validNumber(Number(x))) ? pieces.map(Number) : [];
}
function check(event:Trace|Compare|Decision,step:number,p:Problem) {
  if(!event || event.event!==["trace","compare","decision"][step])return false;
  if(event.event==="decision") return typeof event.correct==="boolean"&&
    ["rebuild","contrast","transfer","stop"].includes(event.action)&&
    ["KP-05-024","KP-05-027"].includes(event.concept)&&
    [event.hint,event.rule,event.observation].every(v=>typeof v==="string"&&v.length<=512)&&
    (event.action==="stop" ? event.next===null : !!event.next&&isProblem(event.next)) &&
    (validNumber(event.expected)||event.expected==="hit"||event.expected==="empty");
  return event.algorithm===(step===0?p.algorithm:p.algorithm==="FIFO"?"LRU":"FIFO") &&
    (event.event==="trace" || event.split===null || (validNumber(event.split)&&event.split<p.references.length)) &&
    Array.isArray(event.rows)&&event.rows.length===p.references.length&&event.rows.every((r,i)=>
      r.reference===p.references[i]&&typeof r.hit==="boolean"&&validNumber(r.faults)&&
      (r.evicted===null||validNumber(r.evicted))&&Array.isArray(r.frames)&&r.frames.length===p.frame_count&&
      r.frames.every(n=>n===null||validNumber(n)));
}
export async function readCoach(stream:ReadableStream<Uint8Array>,p:Problem,show:(e:Trace|Compare|Decision)=>void){
  const reader=stream.getReader(), decoder=new TextDecoder("utf-8",{fatal:true});
  let buf="", index=0, total=0;
  try {
    while(true){
      const {value,done}=await reader.read();
      if(done)break;
      if((total+=value.length)>65536)throw new Error("oversize");
      buf+=decoder.decode(value,{stream:true});
      const lines=buf.split("\n");buf=lines.pop()!;
      for(const line of lines){
        const e=JSON.parse(line);
        if(!check(e,index++,p))throw new Error("invalid event");
        show(e);
      }
    }
    if(index!==3 || (buf+decoder.decode()).trim())throw new Error("incomplete");
  } finally { await reader.cancel().catch(()=>{});reader.releaseLock(); }
}
