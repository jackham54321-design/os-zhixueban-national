import { flushPromises, mount } from "@vue/test-utils";
import { expect, it, vi } from "vitest";
import CourseLibrary from "./CourseLibrary.vue";

const request = vi.hoisted(() => vi.fn());
vi.mock("../api", () => ({ libraryRequest: request }));

it.each(["partial", "timeout", "patched"])("keeps the baseline reachable after %s",async outcome=>{
  const stages=["diagnose","foundation","stretch","recall"];
  const original=Object.fromEntries(stages.map(k=>[k,[k,"one","two","why"]]));
  const base={title:"test",course:"demo",quote:"test",terms:[],requires:[],...original};
  const cards=[{unit:{...base,diagnose:["","","",""]},slides:[],exercises:{}}];
  request.mockReset().mockImplementation(async(_t,_s,action,body)=>{
    if(action==="file")return {sha:"fixture"};
    if(action==="draft")return {cards,generate:true,verify:true,guarded:true,files:[],revision:"test"};
    if(action==="standard-draft")return {unit:structuredClone(base),ticket:"once"};
    if(action==="check-standard"){
      expect(body.ticket).toBe("once");
      if(outcome==="timeout")throw Error("test");
      return {original,unit:outcome==="partial"?base:{...base,diagnose:["candidate","a","b","because"]},
        guarded:true,changed:outcome==="partial"?[]:["diagnose"],status:outcome==="partial"?"partial":"complete",
        checks:Object.fromEntries(stages.map(k=>[k,{priority:true,agree:false,note:"check"}]))};
    }
    throw Error("unexpected request")
  });
  const w=mount(CourseLibrary,{props:{scope:"test",token:"test",teacher:true}});
  const click=(text:string)=>w.findAll("button").find(b=>b.text().includes(text))!.trigger("click");
  const input=(text:string)=>w.findAll("label").find(l=>l.text().includes(text))!.find("input");
  await w.find(".open").trigger("click");
  await input("课程名").setValue("demo");
  const file=w.find("[data-kind=book]");
  Object.defineProperty(file.element,"files",{value:[new File(["x"],"x.txt")]});
  await file.trigger("change");
  await input("标准稿增强核验").setValue(true);
  await input("我有权将").setValue(true);
  await click("生成课程草稿");
  await flushPromises();
  expect(request.mock.calls.map(c=>c[2])).toEqual(["file","draft","standard-draft","check-standard"]);
  if(outcome==="patched"){
    expect(w.find(".cards textarea").element).toHaveProperty("value","candidate");
    await input("本节已核对").setValue(true);
    await click("还原此题");
    expect(input("本节已核对").element).toHaveProperty("checked",false);
  }else expect(w.text()).toContain("未完成全部核验");
  expect(w.find(".cards textarea").element).toHaveProperty("value","diagnose");
  w.unmount();
});

it("keeps the first chapter and requires renewed consent for standard fallback", async () => {
  const stages = ["diagnose", "foundation", "stretch", "recall"];
  const unit = (title: string, text: string) => ({
    title, course: "demo", source: "text", quote: "quote", terms: [], requires: [],
    ...Object.fromEntries(stages.map(k => [k, [text, "one", "two", "reason"]]))
  });
  const cards = [1,2].map(i => ({unit: unit(String(i), ""),slides: [],exercises:{}}));
  request.mockImplementation(async (_token, _scope, method, body) => {
    if (method === "file") return {sha: "source"};
    if (method === "draft") return {cards, generate:true, verify:true, files:[], revision:"test"};
    if (method === "verify" && body.index===0) return {
      unit: unit("1", "keep"), evidence_first:true, distinct_sources:1, outline:["goal"],
      checks:Object.fromEntries(stages.map(k => [k,{agree:true,goal:"check",calculation:"2+2 = 4"}]))
    };
    if (method === "generate") return unit("2","filled");
    throw {status:422};
  });
  const wrapper=mount(CourseLibrary,{props:{scope:"demo",token:"fixture",teacher:true}});
  const button=(label:string)=>wrapper.findAll("button").find(b=>b.text().includes(label))!;
  const check=(label:string)=>wrapper.findAll("label").find(l=>l.text().includes(label))!.find("input");
  await wrapper.find(".open").trigger("click");
  await check("课程名").setValue("Test");
  const file=wrapper.find("[data-kind=book]");
  Object.defineProperty(file.element,"files",{value:[new File(["lecture"],"lecture.txt")]});
  await file.trigger("change");
  await check("按学习目标出题").setValue(true);
  await check("我有权将").setValue(true);
  await button("生成课程草稿").trigger("click");
  await flushPromises();
  expect(request.mock.calls.filter(c=>c[2]==="verify"&&c[3].planned)).toHaveLength(2);
  expect(wrapper.text()).toContain("2+2 = 4");
  expect(button("改用标准").attributes("disabled")).toBeDefined();
  await check("确认向百炼").setValue(true);
  await button("改用标准").trigger("click");
  await flushPromises();
  expect(request.mock.calls.filter(c=>c[2]==="generate").map(c=>c[3].index)).toEqual([1]);
  expect(wrapper.find(".cards textarea").element).toHaveProperty("value","keep");
  wrapper.unmount();
});
