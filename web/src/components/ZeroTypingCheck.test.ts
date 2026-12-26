import { mount } from "@vue/test-utils";
import { nextTick } from "vue";
import { describe, expect, it } from "vitest";
import { processUnit } from "../a2/a2ProcessUnit";
import { resolveBoardExpected, type HelpRequestPayload } from "../a2/a2Schema";
import ZeroTypingCheck from "./ZeroTypingCheck.vue";

const check = processUnit.lessons[0].zero_typing_check;
const first = check.scenarios[0];
const board = first.board!;
function open(canRequestHelp = true) {
  return mount(ZeroTypingCheck, { props: { check, canRequestHelp } });
}
type Wrapper = ReturnType<typeof open>;
const click = (w: Wrapper, label: string) => w.findAll("button").find(b => b.text() === label)!.trigger("click");

async function attempt(w: Wrapper, error: "none" | "board" | "verdict" | "cause", confident: boolean, scenario = first) {
  if (error !== "board") {
    for (const id of resolveBoardExpected(scenario.board!)) await w.get(`[data-cell="${id}"]`).trigger("click");
  }
  await click(w, "锁定预测");
  await click(w, "我想好了，逐条判断");
  for (const [i, item] of scenario.verdicts.entries()) {
    const pick = i === 0 && error === "verdict" ? !item.holds : item.holds;
    await click(w, pick ? "成立" : "不成立");
  }
  const cause = scenario.cause.options.findIndex(o => o.causal === (error !== "cause"));
  await w.get(`[data-option="${cause}"]`).trigger("click");
  await click(w, confident ? "确定" : "不太确定");
  await click(w, "提交自测");
}

describe("zero typing check", () => {
  it("keeps the verdict live region mounted and ignores the second click of a double-click", async () => {
    const w = open();
    await click(w, "锁定预测");
    await click(w, "我想好了，逐条判断");
    const region = w.get('[aria-live="polite"]');
    const pressYes = async (detail: number) => {
      region.get("button").element.dispatchEvent(new MouseEvent("click", { detail, bubbles: true }));
      await nextTick();
    };
    await pressYes(1);
    expect(w.get('[aria-live="polite"]').element).toBe(region.element);
    await pressYes(2);
    expect(region.text()).toContain(first.verdicts[1].text);
    await pressYes(1);
    expect(region.text()).toContain(first.verdicts[2].text);
  });

  it.each([
    ["q_mem", "shared_memory"],
    [null, "crash_spreads"]
  ] as const)("does not let an unkeyed omission mask a keyed pick or verdict (pick %s)", async (pick, key) => {
    const w = open();
    if (pick) await w.get(`[data-cell="${pick}"]`).trigger("click");
    await click(w, "锁定预测");
    await click(w, "我想好了，逐条判断");
    for (const item of first.verdicts) {
      const value = item.misconception === "crash_spreads" ? !item.holds : item.holds;
      await click(w, value ? "成立" : "不成立");
    }
    await w.get(`[data-option="${first.cause.options.findIndex(o => o.misconception)}"]`).trigger("click");
    await click(w, "确定");
    await click(w, "提交自测");
    await click(w, "问助教（AI 语境纠偏）");
    const [[payload]] = w.emitted<[HelpRequestPayload]>("request-help")!;
    expect(payload.belief).toBe(check.misconceptions[key].belief);
  });

  it("prioritizes a wrong pick over a keyed omission and falls back to the label if its belief is missing", async () => {
    const variant = check.scenarios[1];
    for (const missing of [false, true]) {
      const misconceptions = missing ? {} : check.misconceptions;
      const w = mount(ZeroTypingCheck, { props: { canRequestHelp: true,
        check: { ...check, misconceptions, scenarios: [variant] } } });
      await w.get('[data-cell="p_mem"]').trigger("click");
      await attempt(w, "board", true, variant);
      await click(w, "问助教（AI 语境纠偏）");
      const [[payload]] = w.emitted<[HelpRequestPayload]>("request-help")!;
      expect(payload.belief).toBe(missing ? "P 的内存空间" : check.misconceptions.one_program_one_process.belief);
      w.unmount();
    }
  });

  it("restarts at the first scenario with focus and cleared choices after the final variant", async () => {
    const w = mount(ZeroTypingCheck, { attachTo: document.body, props: { check } });
    await attempt(w, "none", false);
    expect(w.text()).toContain("这次答对了。可以换一道变式，确认自己真的理解了。");
    await click(w, "换一道变式巩固");
    await attempt(w, "none", false, check.scenarios[1]);
    expect(w.text()).toContain("这次答对了，可以从头再练一次巩固把握度。");
    expect(w.text()).not.toContain("换一道变式");
    await click(w, "从头再练一次");
    expect(w.text()).toContain(first.prompt);
    expect(w.find(".result").exists()).toBe(false);
    expect(w.find('[aria-pressed="true"]').exists()).toBe(false);
    expect(w.get("[data-cell]").attributes("disabled")).toBeUndefined();
    expect(document.activeElement).toBe(w.get(".zt-check").element);
    w.unmount();
  });

  it("locks grouped choices, shows a diff and presents only the current verdict", async () => {
    const w = open();
    expect(w.text()).toContain("本节自测练习 · 不计入正式成绩");
    expect(w.text()).not.toContain("我想好了");
    const cell = w.get("[data-cell]");
    await cell.trigger("click");
    expect(cell.attributes("aria-pressed")).toBe("true");
    await cell.trigger("click");
    expect(cell.attributes("aria-pressed")).toBe("false");
    await click(w, "锁定预测");
    expect(cell.attributes("disabled")).toBeDefined();
    expect(w.findAll(".miss")).toHaveLength(resolveBoardExpected(board).length);
    expect(w.findAll(".match")).toHaveLength(board.cells.length - resolveBoardExpected(board).length);
    expect(w.text()).not.toContain(first.verdicts[0].text);
    await click(w, "我想好了，逐条判断");
    for (const item of first.verdicts) {
      expect(w.text()).toContain(item.text);
      for (const other of first.verdicts.filter(v => v !== item)) expect(w.text()).not.toContain(other.text);
      expect(w.text()).not.toContain(first.cause.stem);
      await click(w, "成立");
    }
    expect(w.get("details[data-ui-transient]").attributes("open")).toBeUndefined();
    expect(w.get("textarea").attributes("required")).toBeUndefined();
    expect(w.get(".primary").attributes("disabled")).toBeDefined();
  });

  it.each([true, false])("passes on a correct attempt with confidence %s and a blank note", async confident => {
    const w = open();
    await attempt(w, "none", confident);
    expect(w.emitted("result")).toEqual([[{ kp: check.kp, scenarioId: first.id, correct: true, confident }]]);
    expect(w.text()).toContain(confident ? "本节自测练习已掌握 · 不计入正式成绩" : "这次答对了");
    expect(w.text()).not.toContain("问助教");
    await click(w, "换一道变式巩固");
    expect(w.text()).toContain(check.scenarios[1].prompt);
    expect(w.text()).not.toContain(first.prompt);
    expect(w.find('[aria-pressed="true"]').exists()).toBe(false);
  });

  it.each(["board", "verdict", "cause"] as const)("defers explanations for confident %s errors", async error => {
    const w = open();
    await attempt(w, error, true);
    expect(w.text()).not.toContain(first.verdicts[0].why);
    expect(w.text()).not.toContain("换一道变式");
    expect(w.emitted("request-help")).toBeUndefined();
    await click(w, "问助教（AI 语境纠偏）");
    const [[payload]] = w.emitted<[HelpRequestPayload]>("request-help")!;
    expect(Object.keys(payload).sort()).toEqual(["actualLabels", "belief", "lessonTitle", "pickedLabels", "prompt"]);
    expect(payload.actualLabels).toEqual(board.cells.filter(c => resolveBoardExpected(board).includes(c.id)).map(c => c.label));
    const serialized = JSON.stringify(payload);
    for (const forbidden of [...first.verdicts.map(v => v.why), ...first.cause.options.map(o => o.whyNot),
      first.cause.options.find(o => o.causal)?.text, check.scenarios[1].prompt]) {
      if (forbidden) expect(serialized).not.toContain(forbidden);
    }
    await w.setProps({ helpBusy: true });
    await click(w, "问助教（AI 语境纠偏）");
    expect(w.emitted("request-help")).toHaveLength(1);
    await w.setProps({ helpBusy: false, helpNotice: "暂不可用", revealExplanationKey: 1 });
    expect(w.get('[role="status"][aria-live="polite"]').text()).toBe("暂不可用");
    expect(w.get("[data-local-explanation]").text()).toContain(first.verdicts[0].why);
    expect(w.text()).toContain("换一道变式");
  });
  it("keeps local review available without a course binding", async () => {
    const w = open(false);
    await attempt(w, "board", true);
    expect(w.text()).not.toContain("问助教");
    await click(w, "看本地解析");
    expect(w.text()).toContain(first.verdicts[0].why);
  });
  it("opens explanations immediately for an uncertain error", async () => {
    const w = open();
    await attempt(w, "cause", false);
    expect(w.text()).toContain(first.cause.options.find(o => !o.causal)!.whyNot);
    expect(w.text()).toContain("问助教");
    expect(w.text()).toContain("换一道变式");
  });
  it("supports checks with no board and never forwards the optional note", async () => {
    const w = mount(ZeroTypingCheck, { props: { canRequestHelp: true,
      check: { ...check, scenarios: [{ ...first, board: undefined }] } } });
    expect(w.find("[data-cell]").exists()).toBe(false);
    await click(w, "我想好了，逐条判断");
    for (const item of first.verdicts) await click(w, item.holds ? "不成立" : "成立");
    await w.get("textarea").setValue("PRIVATE_NOTE");
    await w.get("[data-option]").trigger("click");
    await click(w, "确定");
    await click(w, "提交自测");
    await click(w, "问助教（AI 语境纠偏）");
    expect(JSON.stringify(w.emitted("request-help"))).not.toContain("PRIVATE_NOTE");
  });
});
