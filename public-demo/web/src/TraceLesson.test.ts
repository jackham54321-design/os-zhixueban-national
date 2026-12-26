import { mount } from "@vue/test-utils";
import { expect,it } from "vitest";
import TraceLesson from "./components/TraceLesson.vue";
import { samples,simulate } from "./workTraces";
import { verifyTransfer } from "./traceCoach";

const page={course_id:"a",path_type:"beginner" as const,course_path_binding_id:"b",content_version_id:"c"};
const props={page,owner:"demo",canAsk:true,sheet:{kind:"cpu" as const,fields:samples.cpu}};

it.each(["A","B"])("changes the exercise after prediction %s and withholds the chart until verification",async answer=>{
  const wrapper=mount(TraceLesson,{props});
  const button=(label:string)=>wrapper.findAll("button").find(b=>b.text().includes(label))!;
  const board=wrapper.element as HTMLElement;
  board.scrollIntoView=()=>{};
  await wrapper.get("form").trigger("submit");
  expect(wrapper.text()).toContain("时刻 7");
  expect(wrapper.findAll(".race-meter")).toHaveLength(2);
  expect(wrapper.find(".race-line").exists()).toBe(false);
  await wrapper.get(".stage input").setValue(answer);
  await wrapper.get(".stage form").trigger("submit");
  expect(wrapper.findAll(".race-line")).toHaveLength(2);
  await button("同样长").trigger("click");
  expect(wrapper.text()).toContain("相同，不抢占");
  await button("请助教").trigger("click");
  const draft=String(wrapper.emitted("ask")![0][0]);
  expect(draft).toContain("SJF");
  expect(draft).not.toContain(samples.cpu.jobs);
  expect(draft).not.toContain(samples.cpu.work);
  await button("合上提示").trigger("click");
  const jobs=wrapper.findAll("label strong")[1].text();
  expect(jobs.split(";")).toHaveLength(answer==="A"?2:3);
  const work=wrapper.get("textarea");
  expect((work.element as HTMLTextAreaElement).value).toBe("");
  const run=simulate("cpu",{algorithm:"SRTF",jobs});
  await work.setValue(run.steps.map(s=>s.answer).join(" "));
  await wrapper.get("form").trigger("submit");
  expect(wrapper.text()).toContain("条件一变");
  expect(wrapper.find(".choice").exists()).toBe(false);
  expect(wrapper.find(".race").exists()).toBe(false);
  const probe=verifyTransfer(run)!;
  await wrapper.findAll(".stage button").find(b=>(b.text()===probe.expected)===(answer==="B"))!.trigger("click");
  expect(wrapper.text()).toContain(answer==="B"?"这一步也对了":"这次应选");
  expect(wrapper.find(".choice").exists()).toBe(true);
  await button("请助教").trigger("click");
  expect(String(wrapper.emitted("ask")![1][0])).toContain(answer==="B"?"通过了条件变化题":"又判断错了");
  wrapper.unmount();
});

it("retains the due reminder until the follow-up is answered",async()=>{
  const {scopeFor,reviews,saveReview}=await import("./workLesson");
  const scope=scopeFor(props.owner,page);
  const review={skill:"SRTF" as const,due:Date.now()-100};
  expect(saveReview(scope,review.skill,review.due)).toBe(true);
  const wrapper=mount(TraceLesson,{props:{page,owner:props.owner,review}});
  (wrapper.element as HTMLElement).scrollIntoView=()=>{};
  const jobs=wrapper.findAll("label strong")[1].text();
  const run=simulate("cpu",{algorithm:"SRTF",jobs});
  await wrapper.get("textarea").setValue(run.steps.map(s=>s.answer).join(" "));
  await wrapper.get("form").trigger("submit");
  expect(reviews(scope,Date.now())).toContainEqual(review);
  await wrapper.get(".stage button").trigger("click");
  expect(reviews(scope,Date.now())).not.toContainEqual(review);
  wrapper.unmount();
});

it("lets the learner hand off a misconception without their numeric attempt",async()=>{
  const wrapper=mount(TraceLesson,{props});
  (wrapper.element as HTMLElement).scrollIntoView=()=>{};
  await wrapper.get("form").trigger("submit");
  await wrapper.get(".stage input").setValue("B");
  await wrapper.get(".stage form").trigger("submit");
  await wrapper.get(".race-answer input").setValue("83");
  await wrapper.get(".race-answer button").trigger("click");
  await wrapper.findAll("button").find(b=>b.text().includes("请助教"))!.trigger("click");
  const draft=String(wrapper.emitted("ask")![0][0]);
  expect(draft).toContain("原来的总时长");
  expect(draft).not.toContain("83");
  wrapper.unmount();
});
