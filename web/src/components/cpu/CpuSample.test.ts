import { flushPromises, mount } from "@vue/test-utils";
import { afterEach, describe, expect, it, vi } from "vitest";
import { nextTick, ref } from "vue";
import { createMemoryHistory, createRouter } from "vue-router";
import { schedule, schedulingCases } from "../../learningDemos";
import { atTick, decisionTicks, explainTick } from "../../scheduleLens";
import { motionEnabledKey } from "../../uiPreferences";
import PublicLearningDemo from "../PublicLearningDemo.vue";
import PublicLearningHome from "../PublicLearningHome.vue";
import SchedulingTrace from "../SchedulingTrace.vue";
import CpuExperiment from "./CpuExperiment.vue";
import CpuPrediction from "./CpuPrediction.vue";
import DispatchFigure from "./DispatchFigure.vue";
import diagrams from "../../../../scripts/beginner_full_path/data/diagram-specs/ch03.json";

const first = schedulingCases[0]!;
const runPilot = (motion = ref(true)) => mount(CpuExperiment, {
  props: { jobs: first.jobs, probe:first.probe, allowTrial:true },
  global: { provide:{ [motionEnabledKey as symbol]:motion } }
});
afterEach(() => { vi.useRealTimers(); vi.restoreAllMocks(); });

describe("public scheduling lab", () => {
  it("resolves the same instant under both rules and preserves the original workload", async () => {
    const original = JSON.stringify(schedulingCases);
    const wrapper = runPilot();
    expect(wrapper.get(".cpu-board").attributes("data-running")).toBe("A");
    await wrapper.get(".cpu-rule button:last-child").trigger("click");
    expect(wrapper.get(".cpu-board").attributes("data-running")).toBe("B");
    expect(wrapper.get(".cpu-reason").text()).toContain("抢占 A");
    const buttons = wrapper.findAll(".trial-options button");
    await buttons[2].trigger("click");
    expect(wrapper.get(".cpu-board").attributes("data-running")).toBe("A");
    expect(wrapper.get(".cpu-reason").text()).toContain("剩余时间相同");
    expect(wrapper.get(".cpu-trial").text()).toContain("SRTF 8");
    await buttons[3].trigger("click");
    expect(wrapper.get(".cpu-reason").text()).toContain("更长");
    await wrapper.get(".cpu-reset").trigger("click");
    expect(wrapper.get(".cpu-rule button").attributes("aria-pressed")).toBe("true");
    expect(wrapper.get(".cpu-bank[data-job=B]").text()).toContain("需 4");
    expect(JSON.stringify(schedulingCases)).toBe(original);
    wrapper.unmount();
  });
  it("shares the time cursor; stops in place for reduced motion and unmount", async () => {
    vi.useFakeTimers();
    const motion = ref(true);
    const wrapper = runPilot(motion);
    const idle = vi.getTimerCount();
    await wrapper.get(".clock-play").trigger("click");
    vi.advanceTimersByTime(2200); await nextTick();
    expect(wrapper.get<HTMLInputElement>("input[type=range]").element.value).toBe("4");
    motion.value = false;
    await nextTick();
    expect(wrapper.find(".clock-play").exists()).toBe(false);
    vi.advanceTimersByTime(11000); await nextTick();
    expect(wrapper.get<HTMLInputElement>("input[type=range]").element.value).toBe("4");
    await wrapper.get('button[aria-label="下一个关键时刻"]').trigger("click");
    expect(wrapper.get<HTMLInputElement>("input[type=range]").element.value).toBe("5");
    motion.value = true; await nextTick();
    await wrapper.get(".clock-play").trigger("click");
    expect(vi.getTimerCount()).toBe(idle+1);
    wrapper.unmount();
    expect(vi.getTimerCount()).toBe(idle);
  });
  it("allows keyboard seeking, replay at the end and no inaccessible moving cursor", async () => {
    vi.useFakeTimers();
    const wrapper = runPilot();
    await wrapper.get("input[type=range]").setValue("12");
    expect(wrapper.get(".cpu-reason").text()).toContain("均已完成");
    expect(wrapper.get(".clock-play").attributes("aria-label")).toBe("从头播放");
    await wrapper.get(".clock-play").trigger("click");
    expect(wrapper.get(".time-tag").text()).toContain("00");
    vi.advanceTimersByTime(14500); await nextTick();
    expect(wrapper.find(".live").exists()).toBe(false);
    expect(wrapper.get(".cpu-board").attributes("data-running")).toBeUndefined();
    await wrapper.get('button[aria-label="上一个关键时刻"]').trigger("click");
    expect(wrapper.get<HTMLInputElement>("input[type=range]").element.value).toBe("8");
    wrapper.unmount();
  });
  it.each([[0, false, "A"], [0, true, "B"], [1, false, "A"], [1, true, "B"], [2, false, "B"], [2, true, "B"]] as const)(
    "retains case %i, preemption %s and prediction %s without leaking the result",
    async (index, preemptive, expected) => {
      const wrapper = mount(CpuPrediction);
      await wrapper.get("select").setValue(index);
      if (preemptive) await wrapper.get('input[name="schedule-mode"][value="SRTF"]').setValue();
      expect(wrapper.find("[role=img]").exists()).toBe(false);
      expect(wrapper.find(".prediction-result").exists()).toBe(false);
      expect(wrapper.get(".verify").attributes()).toHaveProperty("disabled");
      await wrapper.get('input[name="prediction"][value="'+expected+'"]').setValue();
      await wrapper.get("form").trigger("submit");
      expect(wrapper.get(".prediction-result").text()).toContain("预测正确");
      expect(wrapper.findAll(".cpu-track g")).toHaveLength(1);
      await wrapper.get(".partial-run .verify").trigger("click");
      expect(wrapper.findAll(".cpu-track g")).toHaveLength(2);
      await wrapper.get(".partial-run .retry").trigger("click");
      expect(wrapper.get(".cpu-board").attributes("data-running")).toBe(expected);
      await wrapper.get("select").setValue((index+1)%3);
      expect(wrapper.find(".cpu-board").exists()).toBe(false);
      expect(wrapper.find(".prediction-result").exists()).toBe(false);
      wrapper.unmount();
    }
  );
  it("explains a not-yet-arrived task and keeps independent work after a scenario change", async () => {
    const router = createRouter({history:createMemoryHistory(),routes:[
      {path:"/try/:slug",component:PublicLearningDemo},
      {path:"/",component:PublicLearningHome}, {path:"/learn", component:PublicLearningHome}
    ]});
    await router.push("/try/cpu-scheduling"); await router.isReady();
    const wrapper = mount(PublicLearningDemo,{global:{plugins:[router]}});
    expect(wrapper.text()).not.toContain("F执行3–4");
    await wrapper.get('input[name="prediction"][value="C"]').setValue();
    await wrapper.get(".predict-form").trigger("submit");
    expect(wrapper.text()).toContain("还没到达");
    await wrapper.get('input[name="independent"][value="F"]').setValue();
    await wrapper.get("#independent-question form").trigger("submit");
    expect(wrapper.text()).toContain("这道新题做对了");
    await wrapper.get("select").setValue("2");
    await flushPromises();
    expect(wrapper.find(".prediction-result").exists()).toBe(false);
    expect(wrapper.text()).toContain("F执行3–4");
    expect(wrapper.get(".continue-panel a").attributes("href")).toBe("/learn?demo=cpu-scheduling");
    await router.push("/try/paging-address");
    expect(wrapper.text()).not.toContain("F执行3–4");
    expect(wrapper.find(".cpu-job-data").exists()).toBe(false);
    wrapper.unmount();
  });
});

describe("course scheduling diagrams", () => {
  it("matches every time interval of the original four-job figure", async () => {
    const source = diagrams.diagram_specs.find(d=>d.diagram_spec_id==="DIA-BEGIN-FULL-016")!.semantics.segments!;
    const wrapper = mount(DispatchFigure);
    const actual = wrapper.findAll(".cpu-track").flatMap(row => row.findAll("g").map(seg => {
      const rect = seg.get("rect");
      const start = Math.round(parseFloat(rect.attributes("x")!)*.15);
      return {lane:row.attributes("aria-label")!.split("，")[0], label:seg.attributes("data-job"),
        start, end:start + Math.round(parseFloat(rect.attributes("width")!)*.15)};
    }));
    expect(actual).toHaveLength(12);
    expect(actual).toEqual(source);
    const waits = () => wrapper.findAll("dd strong").map(e=>Number(e.text()));
    expect(waits()).toEqual([10,0,6]);
    await wrapper.get("button[data-job=B]").trigger("click");
    expect(waits()).toEqual([2,8,2]);
    await wrapper.get("button[data-job=C]").trigger("click");
    expect(waits()).toEqual([7,3,9]);
    await wrapper.get("button[data-job=A]").trigger("click");
    expect(waits()).toEqual([0,0,0]);
    wrapper.unmount();
  });
  it("preserves 408 step explanations and the original trace choices", async () => {
    const wrapper = mount(SchedulingTrace, {props:{lesson:true}});
    expect(wrapper.findAll(".cpu-step-pick button[aria-pressed]")).toHaveLength(5);
    await wrapper.get('button[aria-label="下一步"]').trigger("click");
    expect(wrapper.get(".cpu-reason").text()).toContain("抢占 A");
    await wrapper.get(".cpu-rule button").trigger("click");
    expect(wrapper.findAll(".cpu-step-pick button[aria-pressed]")).toHaveLength(3);
    expect(wrapper.get(".cpu-reason").text()).toContain("不抢占");
    expect(wrapper.get<HTMLInputElement>("input[type=range]").element.value).toBe("2");
    await wrapper.get('button[aria-label^="步骤1"]').trigger("click");
    expect(wrapper.get(".cpu-reason").text()).toContain("0 时仅 A");
    expect(wrapper.get(".cpu-board").attributes("data-running")).toBe("A");
    wrapper.unmount();
  });
  it("sums elapsed work once and never schedules future or completed jobs", () => {
    for (const {jobs} of schedulingCases) {
      const pair = [schedule(jobs,false), schedule(jobs,true)];
      const ticks = decisionTicks(jobs, ...pair);
      expect(ticks[0]).toBe(0);
      for (const t of pair) {
        for (let now=0; now<=ticks.at(-1)!; now++) {
          const state=atTick(jobs,t,now);
          expect(state.reduce((sum,j)=>sum+j.duration-j.left,0)).toBe(now);
          expect(state.filter(j=>j.state==="运行")).toHaveLength(now===ticks.at(-1)?0:1);
          expect(state.every(j=>j.left>=0 && (j.state!=="运行" || (j.arrival<=now && j.left>0)))).toBe(true);
          expect(explainTick(state,t,now,t===pair[0]?"SJF":"SRTF")).not.toContain("undefined");
        }
      }
    }
  });
});
