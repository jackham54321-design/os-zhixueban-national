import { describe, expect, it } from "vitest";
import { processUnit } from "./a2ProcessUnit";
import { A2_KP_IDS, buildMisconceptionPrompt, resolveBoardExpected, validateZeroTypingCheck,
  type Board, type HelpRequestPayload, type ZeroTypingCheckConfig } from "./a2Schema";

const { lessons } = processUnit;
function resolve(expected: Board["expected"]) {
  return resolveBoardExpected({ cells: [], instruction: "", expected });
}

describe("board adapters", () => {
  it.each([
    ["running", "slice_end", false, ["state_ready"]],
    ["running", "wait_io", false, ["state_blocked", "waiting_event"]],
    ["blocked", "io_complete", true, ["state_ready"]],
    ["ready", "dispatch", false, ["state_ready"]],
    ["ready", "dispatch", true, ["state_running", "cpu_occupied"]]
  ] as const)("%s + %s (free %s)", (initial, event, cpuFree, expected) => {
    expect(resolve({ engine: "process-states", input: { initial, event, cpuFree } })).toEqual(expected);
  });
  it.each([["Q1", "run"], ["Q1", "stack"], ["Q2", "run"], ["Q2", "stack"]])(
    "rejects untracked private steps for %s + %s", (thread, action) => {
      const steps = [{ thread, action: "write" }, { thread, action }];
      expect(() => resolve({ engine: "process-thread", input: { steps } }))
        .toThrow("Unsupported Q thread private board step");
    });
  it("starts each run at zero and reports only changed tracked counters once", () => {
    const run = (input: unknown) => resolve({ engine: "process-thread", input });
    const step = { thread: "P2", action: "run" };
    expect(run({ steps: [step, { thread: "Q1", action: "write" }, { thread: "P1", action: "stack" },
      step, { thread: "P2", action: "write" }] })).toEqual(["P.shared", "P1.stack", "P2.pc", "Q.shared"]);
    expect(run(step)).toEqual(["P2.pc"]);
    expect(resolve(["disk", "P"])).toEqual(["disk", "P"]);
  });
});

describe("authored checks", () => {
  it("covers the four distinct beginner points", () => {
    expect(lessons.map(l => l.kp)).toEqual([...A2_KP_IDS]);
  });
  it.each(lessons)("$kp has valid primary and transfer checks", lesson => {
    const check = lesson.zero_typing_check;
    expect(check.kp).toBe(lesson.kp);
    expect(check.lessonTitle).toBe(lesson.title);
    expect(check.scenarios.length).toBeGreaterThanOrEqual(2);
    validateZeroTypingCheck(check);
    if (lesson.guided_predictions.length) expect(lesson.sections.some(s => s.id === "lab")).toBe(true);
    for (const { options, demo, feedback_by_option } of lesson.guided_predictions) {
      for (const o of options) expect(feedback_by_option[o.id]?.trim()).toBeTruthy();
      const ids = options.map(o => o.id);
      if (demo.engine !== "process-states") expect(ids).toContain(demo.correct_option_id);
      else expect(ids).toContain(resolve(demo)[0].replace("state_", ""));
    }
  });
  const corruptions: Record<string, (c: ZeroTypingCheckConfig) => void> = {
    cell: c => c.scenarios[0].board!.expected = ["absent"],
    short: c => c.scenarios[0].verdicts.length = 2,
    long: c => c.scenarios[0].verdicts.length = 5,
    true: c => c.scenarios[0].verdicts.forEach(v => v.holds = true),
    false: c => c.scenarios[0].verdicts.forEach(v => v.holds = false),
    few: c => c.scenarios[0].cause.options.length = 2,
    many: c => c.scenarios[0].cause.options.length = 5,
    multiple: c => c.scenarios[0].cause.options.forEach(o => o.causal = true),
    none: c => c.scenarios[0].cause.options.forEach(o => { o.causal = false; o.whyNot = "x"; }),
    reason: c => c.scenarios[0].cause.options.find(o => !o.causal)!.whyNot = " ",
    boardKey: c => c.scenarios[0].board!.cellMisconception = { Q: "absent" },
    verdictKey: c => c.scenarios[1].verdicts[0].misconception = "absent",
    causeKey: c => c.scenarios[0].cause.options[0].misconception = "absent",
    belief: c => c.misconceptions.extra = { belief: " " }
  };
  it.each(Object.entries(corruptions))("rejects %s", (_, corrupt) => {
    const check = structuredClone(lessons[0].zero_typing_check);
    corrupt(check);
    expect(() => validateZeroTypingCheck(check)).toThrow();
  });
});

it("allows only the five displayed fields in a student prefill", () => {
  const payload: HelpRequestPayload = { lessonTitle: "线程", prompt: "P1 推进一步", pickedLabels: ["甲", "乙"], actualLabels: ["甲"], belief: "我以为进度同步。" };
  // @ts-expect-error Check internals cannot be passed as part of the prefill contract.
  const forbidden: HelpRequestPayload = { ...payload, holds: true };
  expect(buildMisconceptionPrompt(payload)).toBe([
    "我在「线程」的情景“P1 推进一步”里判断错了。",
    "我的预测：甲、乙；模拟结果：甲。",
    "我原来的想法是：我以为进度同步。",
    "请先用一个生活类比指出这个想法卡在哪一步，再问我一个小问题让我自己改正，先不要直接给结论。"
  ].join("\n"));
  const untrusted = { ...forbidden, causal: true, why: "secret", whyNot: "secret", variant: "secret", checkpoint: "secret" };
  expect(buildMisconceptionPrompt(untrusted)).toBe(buildMisconceptionPrompt(payload));
});
