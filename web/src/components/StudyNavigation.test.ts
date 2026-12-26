import { mount, flushPromises } from "@vue/test-utils";
import { describe, expect, it, vi } from "vitest";
import { createRouter, createMemoryHistory } from "vue-router";
import { ref } from "vue";
import type { LearningRecord, WrongBookItem } from "../api";
import { motionEnabledKey } from "../uiPreferences";
import { matchesCourse, findSections, suggestedTopics } from "../courseSearch";
import ChapterPulse from "./ChapterPulse.vue";
import RecallDeck from "./RecallDeck.vue";

async function scopedRouter() {
  const router=createRouter({history:createMemoryHistory(),routes:[{path:"/:any(.*)*",component:{template:"<div/>"}}]});
  await router.push("/learn");
  return router;
}
describe("local course search",()=>{
  it("normalizes width, case and I/O while requiring all search terms",()=>{
    expect(matchesCourse("ＣＰＵ 调度",["CPU调度与上下文切换"])).toBe(true);
    expect(matchesCourse("I / O 中断",["I/O 设备","中断"])).toBe(true);
    expect(matchesCourse("分页 调度",["调度"])).toBe(false);
    expect(matchesCourse(".*",["进程"])).toBe(false);
    expect(suggestedTopics(["操作系统","分页","I/O"])).toEqual(["分页","I/O"]);
  });
  it("ranks direct matches first without changing the syllabus order",()=>{
    const sections=[
      {chapter:"分页",topics:["编译"]},
      {chapter:"内存",topics:["分页地址"]},
      {chapter:"虚存",topics:["请求分页"]}
    ];
    expect(findSections(sections,"分页")).toEqual([sections[1],sections[2],sections[0]]);
    expect(sections[0].topics[0]).toBe("编译");
    expect(findSections(sections,"  ")).toHaveLength(0);
  });
});
const chapter={chapter_order:1,chapter:"分页",knowledge_point_count:6,evidenced_knowledge_point_count:2,
  average_mastery:null,attempt_count:1,latest_score:null,weak_point_count:0};
const record:LearningRecord={
  course_id:"os & i/o", course_title:"系统",content_version_id:"course",content_version_label:"试用",
  summary:{stage_count:3,passed_stage_count:1,attempt_count:2,final_diagnosis_attempt_count:0,
    chapter_practice_attempt_count:0,evidenced_knowledge_point_count:2,open_wrong_question_count:2},
  chapters:[chapter,{...chapter,chapter_order:2,chapter:"磁盘",latest_score:0,knowledge_point_count:0,evidenced_knowledge_point_count:0}],
  stages:[2,1].map(stage_order=>({stage_order,chapter:"分页",source_id:"s-"+stage_order,objective:"分页",attempts_used:0,
    latest_score:null, latest_passed:null,status:"not_started",completed_at:null})),
  weak_points:[],next_tasks:[],algorithm_version:"learning-record-v3"
};
it("distinguishes missing data, zero and coverage; the selected chapter survives changes",async()=>{
  const enabled=ref(true);
  const wrapper=mount(ChapterPulse,{props:{record},global:{plugins:[await scopedRouter()],provide:{[motionEnabledKey as symbol]:enabled}}});
  const labels=()=>wrapper.findAll(".bars strong").map(el=>el.text());
  expect(labels()).toEqual(["33%","—"]);
  expect(wrapper.get(".chapter-info a").attributes("href")).toContain("s-1?courseId=os+%26+i/o");
  await wrapper.findAll(".bars button")[1].trigger("click");
  await wrapper.findAll(".metrics button")[1].trigger("click");
  enabled.value=false;
  await flushPromises();
  expect(labels()).toEqual(["—","0%"]);
  expect(wrapper.get(".chapter-info").text()).toContain("磁盘");
  expect(wrapper.find(".chapter-info a").exists()).toBe(false);
  expect(wrapper.classes()).not.toContain("vivid");
  await wrapper.setProps({record:{...record,chapters:[]}});
  expect(wrapper.find(".pulse").exists()).toBe(false);
  wrapper.unmount();
});
const item:WrongBookItem={
  entry_id:"a",question_source_id:"qa",path_type:"beginner",chapter:"调度",question_type:"单选题",
  knowledge_point_source_ids:[],knowledge_point_names:[],prompt:"选择",options:{A:"甲",B:"乙"},response:"B",
  standard_answer:"A",explanation:"核对依据",error_count:2,status:"open",last_error_reason:null,
  content_version_label:"当前",content_version_is_current:true,target_url:"/learn"
};
it("hides answers before self-check; switching questions preserves drafts only for the current set",async()=>{
  const enabled=ref(true);
  const items=[item,{...item,entry_id:"b",options:null,standard_answer:null,question_type:"简答题",content_version_is_current:false}];
  const copy=JSON.stringify(items);
  const persist=vi.spyOn(Storage.prototype,"setItem");
  const wrapper=mount(RecallDeck,{props:{items},global:{plugins:[await scopedRouter()],provide:{[motionEnabledKey as symbol]:enabled}}});
  expect(wrapper.text()).not.toContain("核对依据");
  await wrapper.get("input[value=A]").setValue();
  await wrapper.get(".check").trigger("click");
  expect(wrapper.get(".answer-pair").text()).toContain("A · 甲");
  expect(wrapper.get(".answer-pair").text()).toContain("B · 乙");
  await wrapper.get("footer button:last-child").trigger("click");
  expect(wrapper.find(".compare").exists()).toBe(false);
  await wrapper.get("textarea").setValue("自查草稿");
  await wrapper.get(".check").trigger("click");
  expect(wrapper.find(".compare a").exists()).toBe(false);
  expect(wrapper.text()).toContain("暂无");
  await wrapper.get("footer button:first-child").trigger("click");
  enabled.value=false;await flushPromises();
  expect((wrapper.get("input[value=A]").element as HTMLInputElement).checked).toBe(true);
  expect(wrapper.find(".compare").exists()).toBe(false);
  await wrapper.setProps({items:[{...item,prompt:"新课"}]});
  expect((wrapper.get("input[value=A]").element as HTMLInputElement).checked).toBe(false);
  expect(persist).not.toHaveBeenCalled();
  expect(JSON.stringify(items)).toBe(copy);
  wrapper.unmount();
});
