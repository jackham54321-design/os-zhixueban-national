import { describe, expect, it, vi, afterEach } from "vitest";
import { mount, flushPromises } from "@vue/test-utils";
import { computed, defineComponent, ref } from "vue";
import { createRouter, createMemoryHistory } from "vue-router";
import { motionEnabledKey } from "../uiPreferences";
import { usePanelViewport } from "../panelViewport";
import { displayCourseTime } from "../courseTime";
import QuestionNavigator from "./QuestionNavigator.vue";
import FusionLearnerNavigation from "./FusionLearnerNavigation.vue";

vi.mock("../motionStudio",async original=>({
  ...await original<typeof import("../motionStudio")>(),studioEnabled:true
}));
afterEach(()=>{vi.unstubAllGlobals();vi.restoreAllMocks()});

describe("question navigation",()=>{
  it("moves only on demand, uses submitted responses and never edits a response",async()=>{
    const submitted=[true,false,false];
    const motion=ref(true);
    const wrapper=mount(QuestionNavigator,{props:{submitted},global:{provide:{[motionEnabledKey as symbol]:motion}}});
    expect(wrapper.get("summary").text()).toContain("已提交 1 / 3");
    expect(wrapper.emitted("jump")).toBeUndefined();
    await wrapper.get(".first-open").trigger("click");
    expect(wrapper.emitted("jump")).toEqual([[1]]);
    (wrapper.get("details").element as HTMLDetailsElement).open=true;
    await wrapper.findAll(".numbers button")[2].trigger("click");
    expect(wrapper.emitted("jump")).toEqual([[1],[2]]);
    expect((wrapper.get("details").element as HTMLDetailsElement).open).toBe(false);
    expect(submitted).toEqual([true,false,false]);
    motion.value=false;
    await wrapper.setProps({submitted:[true,true,true]});
    expect(wrapper.find(".first-open").exists()).toBe(false);
    expect(wrapper.classes()).not.toContain("moving");
    wrapper.unmount();
  });
  it("returns keyboard focus to the summary on Escape",async()=>{
    const wrapper=mount(QuestionNavigator,{props:{submitted:[false,false]},attachTo:document.body});
    (wrapper.get("details").element as HTMLDetailsElement).open=true;
    await wrapper.get(".numbers button").trigger("keydown",{key:"Escape"});
    expect(document.activeElement).toBe(wrapper.get("summary").element);
    wrapper.unmount();
  });
});

it("reacts to keyboard resizing only for the active sheet and respects native pinch zoom",async()=>{
  const viewport=Object.assign(new EventTarget(),{offsetTop:0,height:810,scale:1});
  vi.stubGlobal("visualViewport",viewport);
  const visible=ref(false);
  const wrapper=mount(defineComponent({
    setup(){return usePanelViewport(computed(()=>visible.value))},
    template:'<div :style="style" :class="{short}"></div>'
  }));
  expect(wrapper.attributes("style")).toBeUndefined();
  visible.value=true;await flushPromises();
  viewport.height=380;viewport.offsetTop=20;viewport.dispatchEvent(new Event("resize"));await flushPromises();
  expect(wrapper.classes()).toContain("short");
  expect(wrapper.attributes("style")).toContain("--panel-top: 20px");
  expect(wrapper.attributes("style")).toContain("--panel-height: 380px");
  viewport.scale=2;viewport.dispatchEvent(new Event("scroll"));await flushPromises();
  expect(wrapper.classes()).not.toContain("short");
  visible.value=false;await flushPromises();
  viewport.scale=1;viewport.dispatchEvent(new Event("resize"));await flushPromises();
  expect(wrapper.classes()).not.toContain("short");
  wrapper.unmount();
});

it("uses the inline catalog if a native modal is not available",async()=>{
  const router=createRouter({history:createMemoryHistory(),routes:[{path:"/:all(.*)*",component:{template:"<div/>"}}]});
  await router.push("/learn/record?courseId=course-1");
  vi.stubGlobal("HTMLDialogElement",undefined);
  const wrapper=mount(FusionLearnerNavigation,{props:{accessToken:"fixture"},global:{plugins:[router]}});
  await wrapper.get(".fusion-mobile-catalog").trigger("click");
  expect(wrapper.get(".fusion-navigation-body").classes()).toContain("is-open");
  expect(wrapper.find("dialog").exists()).toBe(false);
  await router.push("/learn/history?courseId=course-1");await flushPromises();
  expect(wrapper.get(".fusion-mobile-catalog").attributes("aria-expanded")).toBe("false");
  wrapper.unmount();
});

it("displays local calendar time consistently and preserves unknown historical values",()=>{
  expect(displayCourseTime(new Date(2026,10,4,8,5).toISOString())).toBe("2026年11月4日 08:05");
  expect(displayCourseTime("旧记录")).toBe("旧记录");
});
