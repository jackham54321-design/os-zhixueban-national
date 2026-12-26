import { flushPromises, mount } from "@vue/test-utils";
import { nextTick, shallowRef } from "vue";
import { createMemoryHistory } from "vue-router";
import { afterEach, expect, it, vi } from "vitest";
import { processUnit } from "../a2/a2ProcessUnit";
import { motionEnabledKey } from "../uiPreferences";
import { courseAgentContextKey, type AgentPageSlot } from "../courseAgentContext";
import { COURSE_ASSET_CONTROL, COURSE_ASSET_STATE } from "../courseAssetBridge";
import { createInitialProcessThreadState, stepExecution } from "../visuals/processThreadEngine";
import { createAppRouter } from "../router";
import { schoolFinal } from "../schoolFinal";
import SchoolFinalEssential from "./SchoolFinalEssential.vue";
import ProcessUnitLesson from "./ProcessUnitLesson.vue";
import ProcessConceptVisual from "./ProcessConceptVisual.vue";
import ZeroTypingCheck from "./ZeroTypingCheck.vue";

const stubs = { CourseAsset3D: { name: "Scene", props: ["state"], template: "<div />" } };
const open = (lessonId: string) => mount(ProcessUnitLesson, { props: { lessonId }, global: { stubs } });
afterEach(() => vi.unstubAllGlobals());

it.each(processUnit.lessons)("renders $kp in order with a transient cheat sheet", async lesson => {
  const w = open(lesson.kp);
  expect(w.get("h3").text()).toBe(lesson.title);
  const steps = [...lesson.sections, { label: "自测练习", heading: lesson.zero_typing_check.scenarios[0].title }];
  const numbers = steps.map((_, i) => String(i + 1).padStart(2, "0"));
  expect(w.findAll("nav .step-number").map(n => n.text())).toEqual(numbers);
  expect(w.findAll("h4 .step-number").map(n => n.text())).toEqual(numbers);
  expect(w.findAll("nav a").map(a => a.text())).toEqual(steps.map((s, i) => numbers[i] + " " + s.label));
  expect(w.findAll("h4").map(h => h.text())).toEqual(steps.map((s, i) => numbers[i] + " " + s.heading));
  expect(w.get("#a2-check").attributes("tabindex")).toBe("-1");
  expect(w.findAll("nav a").every(a => w.find(a.attributes("href")!).exists())).toBe(true);
  expect(w.get("details[data-ui-transient]").attributes("open")).toBeUndefined();
  expect(w.findAll(".row")).toHaveLength(lesson.kp === "KP-02-043" ? 5 : 0);
  expect(w.find("[data-pt-2d-board]").exists()).toBe(lesson.kp === "KP-02-043");
  await w.setProps({ canRequestHelp: true, helpNotice: "notice", helpBusy: true, revealExplanationKey: 3 });
  expect(w.get("#a2-check").classes()).not.toContain("check");
  expect(w.get(".zt-check .zt-prompt").text()).toBe(lesson.zero_typing_check.scenarios[0].prompt);
  const child = w.getComponent(ZeroTypingCheck);
  expect(child.props()).toMatchObject({ canRequestHelp: true, helpNotice: "notice", helpBusy: true, revealExplanationKey: 3 });
  const payload = { lessonTitle: lesson.title, prompt: "prompt", pickedLabels: [], actualLabels: [], belief: "belief" };
  child.vm.$emit("request-help", payload);
  expect(w.emitted("request-help")).toEqual([[payload]]);
  const result = { kp: lesson.kp, scenarioId: lesson.zero_typing_check.scenarios[0].id, correct: true, confident: false };
  child.vm.$emit("result", result);
  expect(w.emitted("result")).toEqual([[result]]);
  w.unmount();
});

it.each([
  [true, false, "smooth"], [false, false, "auto"], [true, true, "auto"]
] as const)("focuses milestones locally with motion %s and reduced motion %s", (enabled, reduced, behavior) => {
  vi.stubGlobal("matchMedia", () => ({ matches: reduced }));
  const w = mount(ProcessUnitLesson, { attachTo: document.body, props: { lessonId: "KP-02-039" },
    global: { stubs, provide: { [motionEnabledKey as symbol]: shallowRef(enabled) } } });
  for (const link of w.findAll("nav a")) {
    const target = w.get<HTMLElement>(link.attributes("href")!).element;
    target.scrollIntoView = vi.fn();
    const event = new MouseEvent("click", { bubbles: true, cancelable: true });
    link.element.dispatchEvent(event);
    expect(event.defaultPrevented).toBe(true);
    expect(document.activeElement).toBe(target);
    expect(target.scrollIntoView).toHaveBeenCalledExactlyOnceWith({ behavior, block: "start" });
  }
  w.unmount();
});

it("highlights only the unchanged state after a no-op transition", () => {
  const w = mount(ProcessConceptVisual, { props: { mode: "KP-02-041", transition: { from: "ready", to: "ready" } } });
  expect(w.get(".reading").text()).toBe("就绪态 · 状态不变");
  expect(w.findAll("[data-state].active").map(node => node.attributes("data-state"))).toEqual(["ready"]);
  expect(w.find("[data-edge].active").exists()).toBe(false);
  w.unmount();
});

it("resets demos, predictions and self-check choices when switching lessons and returning", async () => {
  const w = open("KP-02-039");
  const visit = (lessonId: string) => w.setProps({ lessonId });
  await w.get(".concept .primary").trigger("click");
  await w.get("[data-cell]").trigger("click");
  expect(w.get('[data-process="P"]').text()).toContain("当前数值：1");
  expect(w.get("[data-cell]").attributes("aria-pressed")).toBe("true");
  await visit("KP-02-040");
  await w.get(".concept .primary").trigger("click");
  expect(w.get("[data-cpu]").text()).toContain("内核保存现场");
  await visit("KP-02-041");
  await w.get(".prediction button").trigger("click");
  await w.get(".prediction .go").trigger("click");
  expect(w.get("[data-edge].active").attributes("data-edge")).toBe("running-ready");
  await visit("KP-02-043");
  expect(w.find(".prediction [role=status]").exists()).toBe(false);
  await w.get('[data-action="write"]').trigger("click");
  expect(w.get("[data-pt-2d-board]").attributes("data-step")).toBe("1");
  await visit("KP-02-039");
  expect(w.get('[data-process="P"]').text()).toContain("当前数值：0");
  expect(w.find('[data-cell][aria-pressed="true"]').exists()).toBe(false);
  await visit("KP-02-040");
  expect(w.get("[data-cpu]").text()).toContain("进程 A · PC = 128");
  await visit("KP-02-041");
  expect(w.find("[data-edge].active").exists()).toBe(false);
  expect(w.get(".prediction .go").attributes("disabled")).toBeDefined();
  await visit("KP-02-043");
  expect(w.get("[data-pt-2d-board]").attributes("data-step")).toBe("0");
  w.unmount();
});

it("isolates P's memory and exit from Q and the disk file", async () => {
  const w = open("KP-02-039");
  const visual = w.get("#a2-isolation [data-concept]");
  const p = visual.get('[data-process="P"]');
  const q = visual.get('[data-process="Q"]');
  const disk = visual.get("[data-disk]");
  const [increment, close, reset] = visual.findAll("button");
  const unchanged = () => {
    expect(q.text()).toContain("当前数值：0");
    expect(q.text()).toContain("运行中");
    expect(disk.text()).toBe("磁盘 · 静态程序文件（只读）");
  };
  await increment.trigger("click");
  await increment.trigger("click");
  expect(p.text()).toContain("当前数值：2");
  expect(visual.get("[aria-live]").text()).toContain("只有 P");
  unchanged();
  await close.trigger("click");
  expect(p.text()).toContain("已退出");
  expect(increment.attributes("disabled")).toBeDefined();
  unchanged();
  await reset.trigger("click");
  expect(p.text()).toContain("当前数值：0");
  expect(increment.attributes("disabled")).toBeUndefined();
  w.unmount();
});

it("saves A before selecting and restoring B, with direct step access and reset", async () => {
  const w = open("KP-02-040");
  const visual = w.get("#a2-dossier [data-concept]");
  const cpu = visual.get("[data-cpu]");
  const a = visual.get('.kernel [data-pcb="A"]');
  const b = visual.get('.kernel [data-pcb="B"]');
  const [next, reset] = visual.findAll(".controls button");
  expect(cpu.text()).toContain("进程 A · PC = 128");
  expect(b.text()).toContain("PC = 256");
  await next.trigger("click");
  expect(a.classes()).toContain("highlight");
  expect(a.text()).toContain("PC = 128");
  expect(a.text()).toContain("就绪");
  await next.trigger("click");
  expect(b.text()).toContain("就绪 · 已选中");
  expect(cpu.text()).toContain("待装入");
  await next.trigger("click");
  expect(cpu.text()).toContain("进程 B · PC = 256");
  expect(b.text()).toContain("运行中");
  expect(a.text()).toContain("PC = 128");
  expect(next.attributes("disabled")).toBeDefined();
  await visual.findAll(".steps button")[1].trigger("click");
  expect(visual.get('[aria-current="step"]').text()).toContain("暂停 A");
  await reset.trigger("click");
  expect(cpu.text()).toContain("进程 A · PC = 128");
  expect(a.text()).toContain("运行中");
  w.unmount();
});

it("lights only the actual transition after each guided prediction is locked", async () => {
  const w = open("KP-02-041");
  const diagram = w.get("#a2-lab [data-concept] svg");
  expect(diagram.findAll("[data-edge]").map(edge => edge.attributes("data-edge")).sort())
    .toEqual(["blocked-ready", "ready-running", "running-blocked", "running-ready"]);
  const active = () => diagram.get("[data-state].active").attributes("data-state");
  for (const [from, to, expected] of [
    ["running", "ready", "运行 → 就绪"],
    ["running", "blocked", "运行 → 阻塞"],
    ["blocked", "ready", "阻塞 → 就绪"]
  ]) {
    expect(active()).toBe(from);
    await w.get(".prediction button").trigger("click");
    expect(diagram.find("[data-edge].active").exists()).toBe(false);
    await w.get(".prediction .go").trigger("click");
    expect(w.get(".prediction [role=status]").text()).toContain(expected);
    expect(active()).toBe(to);
    expect(diagram.findAll("[data-edge].active")).toHaveLength(1);
    expect(diagram.get("[data-edge].active").attributes("data-edge")).toBe(from + "-" + to);
    await w.findAll(".prediction button").at(-1)!.trigger("click");
  }
  expect(active()).toBe("running");
  expect(diagram.find("[data-edge].active").exists()).toBe(false);
  w.unmount();
});

it("renders a reset frame before guided playback and keeps the board usable after WebGL failure", async () => {
  const w = open("KP-02-043");
  let frame!: FrameRequestCallback;
  vi.stubGlobal("requestAnimationFrame", (cb: FrameRequestCallback) => { frame = cb; return 1; });
  const scene = w.getComponent({ name: "Scene" });
  scene.vm.$emit("lesson-action", "Q2");
  await nextTick();
  await w.get('[data-action="write"]').trigger("click");
  expect(scene.props("state").processes.Q.shared).toBe(1);
  await w.get(".prediction button").trigger("click");
  await w.get(".prediction .go").trigger("click");
  await nextTick();
  expect(scene.props("state")).toMatchObject({ step: 0, selected: "P1" });
  frame(16);
  await flushPromises();
  expect(scene.props("state")).toMatchObject({ step: 1, processes: { P: { shared: 1 }, Q: { shared: 0 } } });
  scene.vm.$emit("unavailable");
  await nextTick();
  expect(w.text()).toContain("当前设备暂时显示不了立体图");
  await w.get('[data-thread="P2"]').trigger("click");
  await w.get('[data-action="stack"]').trigger("click");
  expect(w.get('[data-thread="P2"]').text()).toContain("栈 1");
  w.unmount();
});

it("shares the workbench and local self-check with the school final and preserves the guided HTML and agent context", async () => {
  const router = createAppRouter(createMemoryHistory());
  await router.push("/learn/final/essentials/process-thread?courseId=" + schoolFinal.course_id);
  const slot = shallowRef<AgentPageSlot>(null);
  const w = mount(SchoolFinalEssential, { attachTo: document.body, props: { accessToken: "test" }, global: {
    plugins: [router], stubs, provide: { [courseAgentContextKey as symbol]: slot }
  } });
  expect(w.findAll("[data-guided-topic] iframe")).toHaveLength(1);
  await flushPromises();
  const source = (w.get("iframe").element as HTMLIFrameElement).contentWindow!;
  const send = vi.spyOn(source, "postMessage");
  const initial = createInitialProcessThreadState();
  const snapshot = async (state: typeof initial) => {
    window.dispatchEvent(new MessageEvent("message", { source, data: { ...state, type: COURSE_ASSET_STATE } }));
    await flushPromises();
  };
  await snapshot(initial);
  await w.get('[data-guided-topic] [data-action="run"]').trigger("click");
  expect(send).toHaveBeenCalledWith({ type: COURSE_ASSET_CONTROL, topic: "process-thread", action: "run" }, "*");
  expect(w.get("[data-pt-2d-board]").attributes("data-step")).toBe("0");
  await snapshot(stepExecution(initial));
  expect(w.get("[data-pt-2d-board]").attributes("data-step")).toBe("1");
  expect(w.getComponent({ name: "Scene" }).props("state").step).toBe(1);
  expect(w.getComponent(ZeroTypingCheck).props("check").kp).toBe("KP-02-043");
  expect(w.getComponent(ZeroTypingCheck).props("canRequestHelp")).toBe(false);
  expect(w.get("#school-answer").element.previousElementSibling?.textContent).toContain("本节免打字因果自测");
  expect(slot.value?.page).toEqual({ path_type: "final_review", school_topic: "essential:process-thread", course_id: schoolFinal.course_id });
  w.unmount();
});
