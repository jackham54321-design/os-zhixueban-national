import { beforeEach, expect, it, vi } from "vitest";
import { flushPromises, mount } from "@vue/test-utils";
import { agentSolveProblem } from "./courseAgentApi";
import { parseAnswers, reviews, saveReview, scopeFor, variant } from "./workLesson";
import WorkTransfer from "./components/WorkTransfer.vue";
import type { StudyToolResult } from "./studyTools";

vi.mock("./courseAgentApi",()=>({agentSolveProblem:vi.fn()}));
const page={course_id:"a",path_type:"beginner" as const,course_path_binding_id:"b",content_version_id:"c"};
const props={page,owner:"u",token:"synthetic",skill:"paging" as const};
beforeEach(()=>{localStorage.clear();vi.resetAllMocks()});

it("offers exactly one valid order and no OPT tie on first eviction",()=>{
  for(const delayed of [false,true])for(let seed=0;seed<84;seed++){
    const banker=variant("banker",seed,delayed).problem;
    if(banker.kind!=="banker")throw Error();
    const free=banker.available.slice();
    const waiting=new Set(banker.processes);
    while(waiting.size){
      const ok=[...waiting].filter(p=>p.maximum.every((m,i)=>m-p.allocation[i]<=free[i]));
      expect(ok).toHaveLength(1);
      ok[0].allocation.forEach((x,i)=>free[i]+=x);
      waiting.delete(ok[0]);
    }
    const opt=variant("OPT",seed,delayed).problem;
    if(opt.kind!=="replacement")throw Error();
    const base=opt.references.slice(0,opt.frame_count);
    const swap=opt.references.findIndex(x=>!base.includes(x));
    expect(base.filter(n=>!opt.references.slice(swap+1).includes(n))).toHaveLength(1);
  }
});
it("keeps the local appointment private to one owner, path, binding and version",()=>{
  const scope=scopeFor("u",page),due=Date.now()+86400000;
  expect(saveReview(scope,"FIFO",due)).toBe(true);
  expect(reviews(scope,due)).toEqual([{skill:"FIFO",due}]);
  expect(reviews(scopeFor("x",page),due)).toEqual([]);
  expect(reviews(scope,due+86400000*8)).toEqual([]);
  for(const patch of [{course_id:"z"},{path_type:"exam_408" as const},{content_version_id:"d"},
    {course_path_binding_id:"d"},{formal_assessment:true},{school_question_id:"q"}])
    expect(reviews(scopeFor("u",{...page,...patch}),due)).toEqual([]);
  expect(saveReview(scope,"FIFO",0)).toBe(true);
  expect(reviews(scope,due)).toEqual([]);
});
it("rejects blanks and repeated names, accepts full width answers",()=>{
  expect(parseAnswers("FIFO",["","3"])).toBeNull();
  expect(parseAnswers("paging",["０３","５"])).toEqual(["3","5"]);
  expect(parseAnswers("banker",["aac"])).toBeNull();
  expect(parseAnswers("banker",["a → c → b"])).toEqual(["ACB"]);
});
it("checks only on submit, recovers from an outage and caps retries",async()=>{
  const solve=vi.mocked(agentSolveProblem);
  solve.mockRejectedValueOnce(new Error()).mockResolvedValue({
    status:"computed",kind:"paging",input:{kind:"paging",address:5123},facts:{offset:3,physical_address:3},
    steps:[],assumptions:[]
  } as unknown as StudyToolResult);
  const wrapper=mount(WorkTransfer,{props,global:{stubs:{StudyToolTrace:true}}});
  const submit=async()=>{
    for(const input of wrapper.findAll("input"))await input.setValue("55");
    await wrapper.get("form").trigger("submit");await flushPromises();
  };
  expect(solve).not.toHaveBeenCalled();
  await submit();expect(wrapper.text()).toContain("作答还在");
  await submit();
  const before=wrapper.get(".question").text();
  await wrapper.get(".feedback button").trigger("click");
  expect(wrapper.find(".feedback").exists()).toBe(false);
  expect(wrapper.get(".question").text()).not.toBe(before);
  await submit();expect(wrapper.text()).toContain("不再加题");
  expect(localStorage.length).toBe(0);
  expect(solve).toHaveBeenCalledTimes(3);
  wrapper.unmount();
});
