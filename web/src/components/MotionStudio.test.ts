import { describe, expect, it, vi } from "vitest";
import { mount, flushPromises } from "@vue/test-utils";
import { createMemoryHistory, createRouter } from "vue-router";
import { ref } from "vue";
import { courseFixture, okJson } from "../test/fixtures";
import { freshLayoutKey, motionEnabledKey } from "../uiPreferences";
import { useMotionMode } from "../motionStudio";
import CourseAtlas from "./CourseAtlas.vue";
import ChipPal from "./ChipPal.vue";
import DiskLens from "./DiskLens.vue";
import ChapterTerrain from "./ChapterTerrain.vue";
import LearningHome from "./LearningHome.vue";

vi.mock("../motionStudio", async original => ({
  ...await original<typeof import("../motionStudio")>(), studioEnabled:true
}));

const chapters = ["操作系统引论","进程与线程","处理机调度","存储器管理","虚拟存储器","设备管理","文件管理","磁盘"].map((chapter,i)=>({
  chapter_order:i+1, chapter, knowledge_point_count:1, stage_source_ids:["lesson-"+i],
}));
const course = { ...courseFixture, course_id:"subject & topic", chapters,
  stages: chapters.map((c,i)=>({...courseFixture.stages[0],source_id:c.stage_source_ids[0],latest_passed:i===0})) };

async function testRouter(){
  const router=createRouter({history:createMemoryHistory(), routes:[
    {path:"/:pathMatch(.*)*",component:{template:"<div/>"}}
  ]});
  await router.push("/learn");
  return router;
}

describe("motion studio",()=>{
  it("merges only a single matching current reminder and preserves the teacher requirement",async()=>{
    const url = "/learn/points/KP-01-001?courseId=course-1";
    const next = { ...courseFixture,
      continue_target:{ path_type:"beginner", stage_source_id:"STG-01-1", knowledge_point_source_id:"KP-01-001", url },
      next_action:{ kind:"continue", title:"接着学",reason:"上次读到这里", target_url:url }
    };
    const review = { course_id:next.course_id, content_version_label:next.content_version_label,
      content_version_is_current:true, knowledge_point_source_id:"KP-01-001", target_url:url,
      title:"复习引论", interval_days:3, due_at:"2026-12-22T10:00:00Z" };
    vi.stubGlobal("fetch",vi.fn(async (input) => {
      if (String(input).includes("review-schedules")) return okJson({items:[review]});
      if (String(input).includes("recheck-assignments")) return okJson([{...review,status:"assigned"}]);
      return okJson([next]);
    }));
    try {
      const wrap=mount(LearningHome,{props:{accessToken:"test",refreshKey:0},global:{
        plugins:[await testRouter()],provide:{[freshLayoutKey as symbol]:true}
      }});
      await flushPromises();
      expect(wrap.get(".continue-review").text()).toContain("间隔 3 天");
      expect(wrap.get(".continue-review").text()).toContain("正式作答正确一次后完成");
      expect(wrap.find("[data-home-due-reviews]").exists()).toBe(false);
      review.content_version_label = "other-version";
      await wrap.setProps({refreshKey:1});
      await flushPromises();
      expect(wrap.find(".continue-review").exists()).toBe(false);
      expect(wrap.get("[data-home-due-review]").attributes("href")).toBe(url);
      wrap.unmount();
    } finally {vi.unstubAllGlobals();}
  });
  it("shares the same two modes with every existing motion control",async()=>{
    const enabled=ref(true);
    const wrap=mount({setup:()=>({mode:useMotionMode()}),template:"<span>{{mode}}</span>"},
      {global:{provide:{[motionEnabledKey as symbol]:enabled}}});
    expect(wrap.text()).toBe("immersive");
    enabled.value=false;
    await flushPromises();
    expect(wrap.text()).toBe("focus");
    wrap.unmount();
  });
  it("keeps the ordinary directory for a syllabus without these eight chapters",async()=>{
    const wrap=mount(CourseAtlas,{props:{course:courseFixture,mode:"immersive"},global:{plugins:[await testRouter()]}});
    expect(wrap.find(".map-title").exists()).toBe(false);
    wrap.unmount();
  });
  it("shows one chapter entry per course and keeps the original stage links in the atlas",async()=>{
    const other = { ...course, course_id:"other", chapters:chapters.slice(0,2) };
    vi.stubGlobal("fetch",vi.fn(async (input) => {
      if (String(input).includes("review-schedules")) return okJson({items:[]});
      if (String(input).includes("recheck-assignments")) return okJson([]);
      return okJson([course,other]);
    }));
    try {
      const wrap = mount(LearningHome,{props:{accessToken:"test",refreshKey:0},global:{
        plugins:[await testRouter()],provide:{[freshLayoutKey as symbol]:true}
      }});
      await flushPromises();
      const [mapped, plain] = wrap.findAll("[data-course-id]");
      expect(mapped.find("[data-fold-section='chapter-summary-title']").exists()).toBe(false);
      expect(plain.find(".map-title").exists()).toBe(false);
      expect(plain.findAll("[data-chapter-card]")).toHaveLength(2);
      await mapped.get(".map-title").trigger("click");
      await vi.waitFor(()=>expect(mapped.findAll(".terrain-key")).toHaveLength(8));
      for (const [i,key] of mapped.findAll(".terrain-key").entries()) {
        await key.trigger("click");
        expect(mapped.get(".dest small").text()).toContain("1 个阶段 · 1 个知识点");
        expect(mapped.get(".dest a").attributes("href")).toBe("/learn/stages/lesson-"+i+"?courseId=subject+%26+topic");
      }
      wrap.unmount();
    } finally { vi.unstubAllGlobals(); }
  });
  it("uses the enrolled course's actual stage IDs and never awards progress for selecting an island",async()=>{
    const before=JSON.stringify(course);
    const wrap=mount(CourseAtlas,{props:{course,mode:"immersive"},global:{plugins:[await testRouter()]}});
    await wrap.get(".map-title").trigger("click");
    await vi.waitFor(()=>expect(wrap.findAll(".terrain-key")).toHaveLength(8));
    await wrap.findAll(".terrain-key")[7].trigger("click");
    expect(wrap.get(".dest h3").text()).toBe("磁盘");
    expect(wrap.get(".dest a").attributes("href")).toContain("/learn/stages/lesson-7?courseId=subject+%26+topic");
    expect(wrap.findAll(".is-passed")).toHaveLength(1);
    expect(wrap.getComponent(ChapterTerrain).props("passed")).toEqual([1]);
    expect(JSON.stringify(course)).toBe(before);
    await wrap.setProps({mode:"focus"});
    expect(wrap.getComponent(ChapterTerrain).props("motion")).toBe(false);
    expect(wrap.find(".rail-pulse").exists()).toBe(false);
    expect(wrap.get(".dest h3").text()).toBe("磁盘");
    await wrap.setProps({mode:"immersive"});
    expect(wrap.find(".rail-pulse").exists()).toBe(true);
    expect(wrap.get(".dest h3").text()).toBe("磁盘");
    wrap.unmount();
  });
  it("keeps a keyboard-accessible greeting when decorative motion is disabled",async()=>{
    const wrap=mount(ChipPal,{props:{mode:"focus"}});
    expect(wrap.classes()).not.toContain("animated");
    await wrap.trigger("click");
    expect(wrap.get("[role=status]").text()).toContain("CPU");
    wrap.unmount();
  });
  it("does not require a 3D renderer to calculate track distance or reset",async()=>{
    const wrap=mount(DiskLens,{global:{plugins:[await testRouter()],provide:{[motionEnabledKey as symbol]:ref(false)},stubs:{DiskScene3D:{template:"<button class='fail' @click=\"$emit('unavailable')\">2D</button>"}}}});
    await wrap.get(".fail").trigger("click");await flushPromises();
    expect(wrap.find(".sketch").exists()).toBe(true);
    await wrap.get("input").setValue("99");
    expect(wrap.get(".readout strong").text()).toBe("87");
    await wrap.get(".next").trigger("click");
    expect(wrap.get(".readout strong").text()).toBe("0");
    await wrap.get("aside button:last-child").trigger("click");
    expect(wrap.get(".readout strong").text()).toBe("28");
    wrap.unmount();
  });
});
