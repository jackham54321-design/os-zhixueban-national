import type { StudyProblem, StudyToolResult } from "./studyTools";
import { expected, type ClassicSkill } from "./workLesson";

export function transferProbe(problem:StudyProblem, firstAnswer:string){
  if(problem.kind==="paging"){
    // WorkLesson variants use KB and reserve frames 4–11 for the original table.
    const size=problem.page_size!*1024;
    const page=Math.floor(problem.address/size);
    const frame=12+page;
    const page_table=problem.page_table.map(e=>e.page===page?{...e,frame}:e);
    return {problem:{...problem,page_table},field:"新的物理地址（B）",
      question:`只把页 ${page} 映射到页框 ${frame}。逻辑地址仍是 ${problem.address}，每页 ${problem.page_size} KB。现在的物理地址是多少？`};
  }
  if(problem.kind==="banker"){
    const more=1+problem.available[0]%3;
    const available=problem.available.map(x=>x+more);
    return {problem:{...problem,available},field:"可选进程数",
      question:`只把可用资源改为 (${available})。按上表，第一步有几个进程的剩余需求可以得到满足？`};
  }
  const references=problem.references.slice();
  const base=references.slice(0,problem.frame_count);
  const swap=references.findIndex(x=>!base.includes(x));
  let change="交换头两次访问";
  if(problem.algorithm==="FIFO"){
    [references[0],references[1]]=[references[1],references[0]];
  }else{
    // Change the last hit for LRU or the first future use for OPT.
    const index=swap+(problem.algorithm==="LRU"?-1:1);
    change=`把第 ${index+1} 次访问从页 ${references[index]} 改为页 ${firstAnswer}`;
    references[index]=Number(firstAnswer);
  }
  return {problem:{...problem,references},field:"首次换出的页号",
    question:`${change}。仍用 ${problem.algorithm} 和 ${problem.frame_count} 个空页框，首次换出哪一页？\n${references.join("  ")}`};
}

export function probeFeedback(result:StudyToolResult){
  const p=result.input;
  if(result.status!=="computed"||result.kind!==p.kind)throw Error();
  if(p.kind==="banker"){
    const rows=result.steps[0]?.rows;
    if(result.outcome!=="safe"||rows?.length!==p.processes.length||
      rows.some(r=>r.need.length!==p.available.length||!r.need.every(Number.isSafeInteger)))throw Error();
    const eligible=rows.filter(r=>r.need.every((n,i)=>n<=p.available[i])).map(r=>r.process);
    return {answer:String(eligible.length),reason:`用最大需求减去已分配量。剩余需求每一项都不超过 (${p.available}) 的进程是 ${eligible.join("、")}。`};
  }
  if(p.kind==="paging"){
    const {frame,page_size_bytes,offset}=result.facts;
    if(![frame,page_size_bytes].every(Number.isSafeInteger))throw Error();
    const answer=expected(result)[1];
    return {answer,reason:`页内偏移仍是 ${offset} B。新地址是 ${frame} × ${page_size_bytes} + ${offset} = ${answer} B。`};
  }
  const answer=expected(result)[0];
  const when=result.steps.findIndex(s=>s.values?.evicted!=null)+1;
  const why={FIFO:"最早装入，命中不改变顺序",LRU:"上次被访问的时间最早",OPT:"在余下的序列中不再出现"};
  return {answer,reason:`第 ${when} 次访问时，页 ${answer} ${why[p.algorithm]}，所以先换出它。`};
}

export function transferDraft(skill:ClassicSkill,changed:boolean,correct:boolean,retried:boolean){
  const topic={paging:"页框号和页内偏移如何组成物理地址",banker:"怎样逐项比较剩余需求与可用资源",
    FIFO:"FIFO 怎样判断装入顺序",LRU:"LRU 怎样更新最近访问时间",OPT:"OPT 怎样根据后续访问选择换出页"};
  const evidence=changed?(correct?"条件变化题也答对了。":"换个条件后我判断错了。"):"我在新题里遇到了困难。";
  return (retried?"我已经重练过一次。":"")+evidence+topic[skill]+"？请换个小例子，先让我预测一步，等我回答再讲。";
}
