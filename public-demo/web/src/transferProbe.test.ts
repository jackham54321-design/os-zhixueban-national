import { computed } from "vue";
import { flushPromises, mount } from "@vue/test-utils";
import { beforeEach, expect, it, vi } from "vitest";
import { agentSolveProblem } from "./courseAgentApi";
import WorkTransfer from "./components/WorkTransfer.vue";
import type { StudyProblem, StudyToolResult } from "./studyTools";
import { probeFeedback, transferProbe } from "./transferProbe";
import { workAccount } from "./workAccount";
import { expected, practiceSeed, reviews, saveReview, scopeFor, variant } from "./workLesson";

vi.mock("./courseAgentApi",()=>({agentSolveProblem:vi.fn()}));
const solve=vi.mocked(agentSolveProblem);
const page={course_id:"a",path_type:"beginner" as const,course_path_binding_id:"b",content_version_id:"c"};
const props={page,owner:"u",token:"synthetic",skill:"paging" as const,canAsk:true};
const scope=scopeFor(props.owner,page);
beforeEach(()=>{localStorage.clear();vi.resetAllMocks()});

it("changes the first victim without introducing an OPT tie or changing the original",()=>{
  for(const skill of ["FIFO","LRU","OPT"] as const)for(const delayed of [false,true])for(let seed=0;seed<84;seed++){
    const p=variant(skill,seed,delayed).problem;
    if(p.kind!=="replacement")throw Error();
    const refs=p.references.slice(),base=refs.slice(0,p.frame_count);
    const index=refs.findIndex(x=>!base.includes(x));
    const victim=(seq:number[])=>skill==="FIFO"?seq[0]:skill==="LRU"?
      base.find(x=>!seq.slice(p.frame_count,index).includes(x)):base.find(x=>!seq.slice(index+1).includes(x));
    const changed=transferProbe(p,String(victim(refs))).problem;
    if(changed.kind!=="replacement")throw Error();
    expect(p.references).toEqual(refs);
    expect(victim(changed.references)).not.toBe(victim(refs));
    if(skill==="OPT")expect(base.filter(x=>!changed.references.slice(index+1).includes(x))).toHaveLength(1);
  }
});

it("counts every eligible process from the solver's Need table, independent of its chosen order",()=>{
  const p=variant("banker",0).problem;
  const input=transferProbe(p,"ABC").problem;
  if(input.kind!=="banker")throw Error();
  const rows=input.processes.map(p=>({process:p.name,need:p.maximum.map((v,i)=>v-p.allocation[i])}));
  const run={input,kind:"banker",outcome:"safe",status:"computed",steps:[{rows}]} as StudyToolResult;
  expect(probeFeedback(run).answer).toBe("3");
  expect(()=>probeFeedback({...run,steps:[]})).toThrow();
});

function paging(input:StudyProblem):StudyToolResult{
  if(input.kind!=="paging")throw Error();
  const page_size_bytes=input.page_size!*1024;
  const page=Math.floor(input.address/page_size_bytes), offset=input.address%page_size_bytes;
  const frame=input.page_table.find(x=>x.page===page)!.frame!;
  return {input,kind:"paging",status:"computed",outcome:"translated",steps:[],assumptions:[],
    version:"1",input_fingerprint:"test",summary:"trace",facts:{frame,page_size_bytes,offset,physical_address:frame*page_size_bytes+offset}};
}

function lesson(account=false){
  const review={skill:props.skill,due:Date.now()-100,stage:0,key:account?"ticket":undefined};
  if(!account)saveReview(scope,props.skill,review.due);
  const change=vi.fn(async()=>{});
  const wrapper=mount(WorkTransfer,{props:{...props,review},global:{stubs:{StudyToolTrace:true},
    provide:{[workAccount]:{plan:computed(()=>null),change}}}});
  solve.mockImplementation(async(_token,_page,p)=>paging(p));
  async function first(retry=false){
    const original=variant("paging",practiceSeed(review)+(retry?5:0),true).problem;
    const answers=expected(paging(original));
    for(const [i,input] of wrapper.findAll("input").entries())await input.setValue(answers[i]);
    await wrapper.get("form").trigger("submit");await flushPromises();
    const probe=transferProbe(original,answers[0]);
    return {problem:probe.problem,answer:expected(paging(probe.problem))[1]};
  }
  async function second(value:string){
    await wrapper.get(".feedback input").setValue(value);
    await wrapper.get(".feedback form").trigger("submit");await flushPromises();
  }
  return {wrapper,review,change,first,second};
}

it("withholds explanations and local completion through invalid input and a solver outage",async()=>{
  const {wrapper,review,first,second}=lesson();
  expect(wrapper.text()).not.toContain("条件一变");
  const {problem,answer}=await first();
  expect(wrapper.find(".change").exists()).toBe(true);
  expect(wrapper.find("details, .choice").exists()).toBe(false);
  expect(wrapper.text()).not.toContain("请助教");
  await second("-1");
  expect(solve).toHaveBeenCalledTimes(1);
  solve.mockRejectedValueOnce(new Error());
  await second(answer);
  expect(wrapper.text()).toContain("作答还在");
  expect(wrapper.get<HTMLInputElement>(".feedback input").element.value).toBe(answer);
  expect(reviews(scope,Date.now())[0].due).toBe(review.due);
  await second(answer.replace(/\d/g,d=>String.fromCharCode(d.charCodeAt(0)+65248)));
  expect(solve.mock.calls[2][2]).toEqual(problem);
  expect(wrapper.text()).toContain("这一步也对了");
  expect(wrapper.findAll("details")).toHaveLength(2);
  expect(reviews(scope,Date.now())).toEqual([]);
  wrapper.unmount();
});

it("aborts a pending follow-up without consuming the due reminder",async()=>{
  const {wrapper,first,second,review}=lesson();
  const {answer,problem}=await first();
  let resolve!:(r:StudyToolResult)=>void;
  solve.mockReturnValueOnce(new Promise(r=>{resolve=r}));
  await second(answer);
  await wrapper.get(".transfer > button").trigger("click");
  expect(wrapper.emitted("back")).toHaveLength(1);
  expect(solve.mock.calls[1][3]?.aborted).toBe(true);
  resolve(paging(problem));await flushPromises();
  expect(reviews(scope,Date.now())[0].due).toBe(review.due);
  wrapper.unmount();
});

it.each(["independent","wrong","retry"])("requires explicit account sync and classifies %s",async(mode)=>{
  const {wrapper,change,first,second}=lesson(true);
  const {answer}=await first();
  expect(wrapper.find(".choice").exists()).toBe(false);
  await second(mode==="independent"?answer:"999999");
  if(mode==="retry"){
    await wrapper.findAll("button").find(b=>b.text().includes("再试一次"))!.trigger("click");
    await second((await first(true)).answer);
    expect(wrapper.text()).toContain("这次是重练");
  }
  expect(change).not.toHaveBeenCalled();
  await wrapper.findAll("button").find(b=>b.text().includes("请助教"))!.trigger("click");
  expect(wrapper.emitted("ask")![0][0]).not.toMatch(/\d|ticket/);
  await wrapper.get(".choice button").trigger("click");
  expect(change).toHaveBeenCalledWith("paging","ticket",mode==="independent"?"pass":"again");
  wrapper.unmount();
});
