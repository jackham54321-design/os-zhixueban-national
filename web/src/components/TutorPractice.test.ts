import {mount, flushPromises} from "@vue/test-utils";
import {expect, it, vi} from "vitest";
import TutorPractice from "./TutorPractice.vue";
import {practiceAnswer} from "../courseAgentApi";

vi.mock("../courseAgentApi",()=>({practiceAnswer:vi.fn()}));
const plan={phase:"diagnose" as const,step:0,concept:"置换依据",key:"one",question:"FIFO 命中更新顺序？",choices:["成立","不成立"]};
const props={plan,token:"synthetic",page:{course_id:"test",path_type:"beginner" as const}};

it("saves only on explicit choice, supports uncertainty and prevents duplicate submits",async()=>{
  const wrapper=mount(TutorPractice,{props});
  await wrapper.get(".top").trigger("click");
  expect(practiceAnswer).not.toHaveBeenCalled();
  const next={...plan,key:"two",phase:"transfer" as const,step:1,question:"哪页换出？"};
  vi.mocked(practiceAnswer).mockResolvedValueOnce({matched:false,why:"按进入顺序",answer:"不成立",trace:[],contrast:["装入时间不变","最近访问会更新"],next});
  const unsure=wrapper.findAll(".choices button")[2];
  await Promise.all([unsure.trigger("click"),unsure.trigger("click")]);
  await flushPromises();
  expect(practiceAnswer).toHaveBeenCalledTimes(1);
  expect(practiceAnswer).toHaveBeenCalledWith(props.token,props.page,"one",null);
  expect(wrapper.emitted("advance")).toEqual([[next]]);
  await wrapper.setProps({plan:next});
  expect(wrapper.text()).toContain("按进入顺序");
  expect(wrapper.text()).toContain("上一题 · FIFO 命中更新顺序？");
  expect(wrapper.findAll(".pair p").map(p=>p.text())).toEqual(["装入时间不变","最近访问会更新"]);
  await wrapper.setProps({plan:{...plan,key:"rotated"}});
  expect(wrapper.text()).not.toContain("按进入顺序");
});

it("does not resend on uncertain result or show an early delayed probe",async()=>{
  vi.mocked(practiceAnswer).mockClear().mockRejectedValueOnce(new Error());
  const wrapper=mount(TutorPractice,{props});
  await wrapper.get(".top").trigger("click");
  await wrapper.get(".choices button").trigger("click");
  await flushPromises();
  expect(wrapper.get("[role=alert]").text()).toContain("重新打开");
  expect(wrapper.emitted("advance")).toBeUndefined();
  expect(practiceAnswer).toHaveBeenCalledTimes(1);
  await wrapper.setProps({plan:{step:2,concept:plan.concept,phase:"waiting",due:2000000000}});
  expect(wrapper.find(".choices").exists()).toBe(false);
  expect(wrapper.text()).not.toContain(plan.question);
});
