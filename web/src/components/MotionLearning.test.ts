import { describe, expect, it, vi } from "vitest";
import { mount, flushPromises } from "@vue/test-utils";
import { ref } from "vue";
import * as api from "../api";
import { freshLayoutKey, motionEnabledKey } from "../uiPreferences";
import FormativeCheckpoint from "./FormativeCheckpoint.vue";
import TeacherFinalProgress from "./TeacherFinalProgress.vue";
import AssistantChip from "./AssistantChip.vue";

vi.mock("../motionStudio",async original=>({
  ...await original<typeof import("../motionStudio")>(), studioEnabled:true
}));
vi.mock("../api",async original=>({
  ...await original<typeof import("../api")>(),loadTeacherFinalProgress:vi.fn()
}));

const example = {
  id:"sample", prompt:"选择", answer:"B",
  options:[{key:"A",text:"甲"},{key:"B",text:"乙"}]
};

describe("presentation-only learning effects",()=>{
  it("does not signal an answer until submit, or change the submission on mode switch",async()=>{
    const enabled=ref(true);
    const wrapper=mount(FormativeCheckpoint,{props:example,global:{provide:{[motionEnabledKey as symbol]:enabled}}});
    await wrapper.get("input[value=A]").setValue();
    expect(wrapper.find(".verdict-mark").exists()).toBe(false);
    await wrapper.get("form").trigger("submit");
    expect(wrapper.find(".answer-review.new-verdict").exists()).toBe(true);
    expect(wrapper.find(".answer-ok").exists()).toBe(false);
    enabled.value=false;
    await flushPromises();
    expect(wrapper.find(".new-verdict").exists()).toBe(false);
    expect(wrapper.find(".answer-review").exists()).toBe(true);
    expect(wrapper.emitted("submit")).toHaveLength(1);
    expect(wrapper.emitted("submit")![0][0]).toMatchObject({selected:"A",submitted:true});
    wrapper.unmount();
  });
  it("does not celebrate a restored answer or an unsuccessful save",async()=>{
    const wrapper=mount(FormativeCheckpoint,{props:{...example,
      response:{selected:"B",reflection:"",submitted:true,hintsUsed:0,explanationViewed:false}
    }});
    expect(wrapper.find(".answer-ok").exists()).toBe(true);
    expect(wrapper.find(".new-verdict").exists()).toBe(false);
    await wrapper.setProps({saveError:"未保存"});
    expect(wrapper.find(".verdict-mark").exists()).toBe(false);
    expect(wrapper.get("[role=alert]").text()).toContain("未保存");
    wrapper.unmount();
  });
  it("shows no scored badge for a reflection with no key",async()=>{
    const wrapper=mount(FormativeCheckpoint,{props:{...example,options:[],answer:"示例说明"}});
    await wrapper.get("textarea").setValue("自己的判断");
    await wrapper.get("form").trigger("submit");
    expect(wrapper.find(".verdict-mark").exists()).toBe(false);
    wrapper.unmount();
  });
  it("stops animation without losing the working state",async()=>{
    const enabled=ref(true);
    const wrapper=mount(AssistantChip,{props:{working:true},global:{provide:{[motionEnabledKey as symbol]:enabled}}});
    expect(wrapper.classes()).toContain("animated");
    enabled.value=false;await flushPromises();
    expect(wrapper.classes()).not.toContain("animated");
    expect(wrapper.classes()).toContain("working");
    wrapper.unmount();
  });
  it("counts visible self-marks once, filters locally, and clears data on denied cohort change",async()=>{
    const summary = {
      completed_topic_ids:["1","1","9"],topic_total:9,answered_questions:0,checked_questions:0,
      has_topic_records:true,has_saved_practice:false,has_older_bank_records:false,
      has_unreadable_records:false,last_activity_at:null
    };
    const student={student_reference:"a",student_number:null,full_name:"甲",beginner:null,summary};
    vi.mocked(api.loadTeacherFinalProgress).mockResolvedValueOnce({
      course_id:"one",cohort_code:"A",cohorts:["A","B"],visible_total:23,registered_total:28,
      offset:0,limit:20,topic_total:9,question_total:9,
      topics:Array.from({length:9},(_,i)=>({id:String(i+1),title:"专题"+(i+1)})),
      students:[student,{...student,student_reference:"b",full_name:"乙",summary:{...summary,completed_topic_ids:[]}},
        {...student,student_reference:"c",full_name:"隐藏",summary:null}]
    }).mockRejectedValueOnce(new Error("denied"));
    const wrapper=mount(TeacherFinalProgress,{props:{accessToken:"fixture",courseId:"one"},
      global:{provide:{[freshLayoutKey as symbol]:true}}});
    await flushPromises();
    expect(wrapper.text()).not.toContain("隐藏");
    expect(wrapper.get(".chart-title").text()).toContain("本页 2 人");
    expect(wrapper.findAll(".topic-series button")).toHaveLength(8);
    expect(wrapper.get(".topic-series strong").text()).toBe("1 人");
    await wrapper.get(".more-topics").trigger("click");
    await wrapper.findAll(".topic-series button")[8].trigger("click");
    expect(wrapper.findAll(".student-card")).toHaveLength(1);
    await wrapper.get(".more-topics").trigger("click");
    expect(wrapper.findAll(".student-card")).toHaveLength(2);
    await wrapper.get(".student-search input").setValue("乙");
    expect(wrapper.get(".topic-series strong").text()).toBe("0 人");
    expect(api.loadTeacherFinalProgress).toHaveBeenCalledTimes(1);
    await wrapper.get("select").setValue("B");
    await flushPromises();
    expect(wrapper.find(".topic-chart").exists()).toBe(false);
    expect(wrapper.find(".student-card").exists()).toBe(false);
    expect(wrapper.find("[role=alert]").exists()).toBe(true);
    wrapper.unmount();
  });
});
