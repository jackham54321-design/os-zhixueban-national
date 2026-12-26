import { mount } from "@vue/test-utils";
import { describe, expect, it } from "vitest";
import { processUnit } from "./a2ProcessUnit";
import { A2_KP_IDS, validateUnitLesson, validateZeroTypingCheck, type UnitLesson, type UnitVisualSpec } from "./a2Schema";
import { lintLessonProse } from "./glossaryLint";
import {
  ESSENTIAL_TO_CANONICAL_KP, OS408_TO_CANONICAL_KP, getSyncUnitLesson, hasUnifiedCatalogEntry, loadUnitLesson
} from "./unitRegistry";
import { schoolFinal } from "../schoolFinal";
import glossary from "../data/osGlossary.json";
import visualSource from "../components/UnitConceptVisual.vue?raw";
import UnitConceptVisual from "../components/UnitConceptVisual.vue";
import ProcessUnitLesson from "../components/ProcessUnitLesson.vue";
import ZeroTypingCheck from "../components/ZeroTypingCheck.vue";

const before = [
  { title: "任务甲", value: "运行", active: true },
  { title: "任务乙", value: "等待", active: false }
];
const after = [
  { title: "任务甲", value: "就绪", active: false },
  { title: "任务乙", value: "运行", active: true }
];
const stepper: UnitVisualSpec = {
  kind: "stepper", caption: "观察调度", section_id: "story",
  steps: [
    { label: "开始", status: "甲先到达", boxes: before },
    { label: "切换", status: "乙用时更短，抢占处理机", boxes: after }
  ]
};
const compare: UnitVisualSpec = {
  kind: "compare", caption: "比较调度", section_id: "story",
  actions: [
    { label: "非抢占", status: "甲继续运行", items: before },
    { label: "抢占", status: "乙先运行", items: after }
  ]
};
function sample(kp = "KP-03-007"): UnitLesson {
  const base = structuredClone(processUnit.lessons[0]);
  const title = "处理机调度";
  return {
    ...base, kp, title, visual: structuredClone(stepper),
    zero_typing_check: { ...base.zero_typing_check, kp, lessonTitle: title },
    guided_predictions: [{
      id: "choice", prompt: "采用抢占策略时，谁先运行？",
      options: [{ id: "a", label: "甲" }, { id: "b", label: "乙" }],
      feedback_by_option: { a: "甲会被抢占。", b: "乙的剩余时间更短。" },
      demo: { engine: "predict-choice", correct_option_id: "b" }
    }],
    comparison_rows: [{ dimension: "能否中断", left_label: "抢占", right_label: "非抢占",
      process: "能", thread: "不能", basis: "observed" }]
  };
}

describe("unit visuals", () => {
  it("keeps both grids shrinkable and collapses the selectors and cards on narrow screens", () => {
    const css = visualSource.split("<style scoped>")[1].replace(/\s/g, "");
    expect(css).toContain("grid-template-columns:repeat(2,minmax(0,1fr))");
    expect(css).toContain("@media(max-width:540px){.pair{grid-template-columns:minmax(0,1fr)}");
    expect(css).toMatch(/\.conceptbutton\{[^}]*min-width:0;[^}]*min-height:44px;[^}]*overflow-wrap:anywhere/);
    expect(css).toMatch(/\.concept\{[^}]*max-width:100%;[^}]*overflow-wrap:anywhere/);
  });

  it("selects, advances and resets the live stepper", async () => {
    const w = mount(UnitConceptVisual, { props: { visual: stepper } });
    const [start, switchStep, next, reset] = w.findAll("button");
    expect(start.attributes("aria-current")).toBe("step");
    expect(w.get(".highlight").text()).toContain("任务甲");
    await next.trigger("click");
    expect(w.get('[aria-live="polite"]').text()).toBe(stepper.steps[1].status);
    expect(w.get(".highlight").text()).toContain("任务乙");
    expect(next.attributes("disabled")).toBeDefined();
    await reset.trigger("click");
    expect(w.get("[role=status]").text()).toBe(stepper.steps[0].status);
    await switchStep.trigger("click");
    expect(switchStep.attributes("aria-current")).toBe("step");
    w.unmount();
  });

  it("switches comparisons and resets when the visual changes", async () => {
    const w = mount(UnitConceptVisual, { props: { visual: compare } });
    const buttons = w.findAll("button");
    expect(buttons).toHaveLength(2);
    expect(buttons[0].attributes("aria-pressed")).toBe("true");
    await buttons[1].trigger("click");
    expect(buttons[0].attributes("aria-pressed")).toBe("false");
    expect(w.get('[aria-live="polite"]').text()).toBe(compare.actions[1].status);
    expect(w.get(".highlight").text()).toContain("任务乙");
    await w.setProps({ visual: stepper });
    expect(w.get("[role=status]").text()).toBe(stepper.steps[0].status);
    w.unmount();
  });

  it.each([
    ["exam_408", "408 深化视图 · 下方含配套真题", true],
    ["final_review", "期末速通视图", false]
  ] as const)("predicts before reveal on %s", async (pathLens, pill, lab) => {
    const lessonData = sample();
    if (lab) lessonData.sections[1].id = "lab";
    const w = mount(ProcessUnitLesson, { props: { lessonId: lessonData.kp, pathLens, lessonData } });
    expect(w.get(".path-lens").text()).toBe(pill);
    expect(w.get("#a2-story").findComponent(UnitConceptVisual).exists()).toBe(true);
    expect(w.findAll(".prediction")).toHaveLength(1);
    expect(w.get("#a2-lab").classes().includes("chapter")).toBe(lab);
    if (!lab) expect(w.get("#a2-lab").element.previousElementSibling?.id).toBe("a2-caution");
    expect(w.findAll(".row b").map(b => b.text())).toEqual(["抢占", "非抢占"]);
    expect(w.get(".prediction .go").attributes("disabled")).toBeDefined();
    await w.findAll(".prediction [aria-pressed]")[lab ? 1 : 0].trigger("click");
    expect(w.find(".prediction [role=status]").exists()).toBe(false);
    await w.get(".prediction .go").trigger("click");
    expect(w.get(".prediction [role=status]").text()).toContain(lab ? "判断正确。乙的剩余时间更短。" : "甲会被抢占。");
    expect(w.getComponent(ZeroTypingCheck).props("check").kp).toBe(lessonData.kp);
    w.unmount();
  });
});

describe("curriculum registry", () => {
  it("matches the 42 exam anchors, including the three exam-only lessons", () => {
    const anchors = {
      OV: ["01-029", "01-036", "04-005", null, null],
      PT: ["02-039", "02-040", "02-041", "02-010", "02-026", "02-043"],
      SC: ["03-003", "03-007", "03-011", null],
      SD: ["02-016", "02-019", "02-021", "02-023", "02-046", "03-045", "03-050"],
      MM: ["04-008", "04-038", "04-023", "04-027", "05-024", "05-015"],
      FS: ["07-026", "07-031", "07-029", "07-018", "07-032", "08-020"],
      IO: ["06-005", "06-016", "06-035", "06-025", "06-024"],
      ST: ["08-025", "08-014", "06-003"]
    };
    expect(Object.keys(OS408_TO_CANONICAL_KP)).toHaveLength(42);
    for (const [group, values] of Object.entries(anchors)) values.forEach((anchor, i) => {
      const id = `OS408-${group}-KP-0${i + 1}`;
      expect(OS408_TO_CANONICAL_KP[id]).toBe(anchor ? "KP-" + anchor : id);
    });
  });

  it("maps exactly the 25 published essential topics", () => {
    const ids = Object.keys(ESSENTIAL_TO_CANONICAL_KP);
    expect(ids).toHaveLength(25);
    expect(ids.sort()).toEqual(schoolFinal.topics.map(t => t.id).sort());
    expect(Object.values(ESSENTIAL_TO_CANONICAL_KP).every(id => /^KP-0[1-8]-\d{3}$/.test(id))).toBe(true);
    expect(["process-program", "pcb-basics", "process-states", "process-thread"].map(id =>
      ESSENTIAL_TO_CANONICAL_KP[id])).toEqual([...A2_KP_IDS]);
  });

  it.each(processUnit.lessons)("keeps $kp synchronous and strictly linted, including its exam alias", async lesson => {
    const alias = Object.keys(OS408_TO_CANONICAL_KP).find(id => OS408_TO_CANONICAL_KP[id] === lesson.kp)!;
    expect(getSyncUnitLesson(lesson.kp)).toBe(lesson);
    expect(getSyncUnitLesson(alias)).toBe(lesson);
    expect(await loadUnitLesson(alias)).toBe(lesson);
    expect(hasUnifiedCatalogEntry(alias)).toBe(true);
    validateUnitLesson(lesson);
    lintLessonProse(lesson);
  });

  const chapters = import.meta.glob<{ schema: number; chapter: number; lessons: UnitLesson[] }>(
    "../data/units/*.json", { eager: true, import: "default" });
  it("validates every bundled lesson and caches siblings without shadowing A2", async () => {
    expect(Object.keys(chapters)).toHaveLength(9);
    const seen = new Set(A2_KP_IDS);
    for (const n of [1, 2, 3, 4, 5, 6, 7, 8, 408]) {
      const name = n === 408 ? "os408Extra" : `ch0${n}`;
      const chapter = chapters[`../data/units/${name}.json`];
      expect(chapter).toMatchObject({ schema: 1, chapter: n });
      const first = chapter.lessons[0];
      const id = first?.kp ?? (n === 408 ? "OS408-OV-KP-04" : `KP-0${n}-999`);
      expect(await loadUnitLesson(id)).toEqual(first);
      expect(hasUnifiedCatalogEntry(id)).toBe(!!first);
      for (const lesson of chapter.lessons) {
        expect(seen.has(lesson.kp)).toBe(false);
        seen.add(lesson.kp);
        if (n === 408) expect(OS408_TO_CANONICAL_KP[lesson.kp]).toBe(lesson.kp);
        else expect(lesson.kp.startsWith(`KP-0${n}-`)).toBe(true);
        validateUnitLesson(lesson);
        lintLessonProse(lesson);
        expect(getSyncUnitLesson(lesson.kp)).toEqual(lesson);
      }
    }
    expect(seen.size).toBe(67);
    expect(await loadUnitLesson("KP-99-009")).toBeUndefined();
    expect(await loadUnitLesson("OS408-XX-KP-99")).toBeUndefined();
  });
});

describe("authoring checks", () => {
  it("accepts exam-only comparisons without widening the A2-only check validator", () => {
    const lesson = sample("OS408-OV-KP-04");
    lesson.visual = compare;
    validateUnitLesson(lesson);
    // @ts-expect-error The original A2 validator also rejects non-A2 IDs at compile time.
    expect(() => validateZeroTypingCheck(lesson.zero_typing_check)).toThrow();
  });
  const corruptions: Record<string, (lesson: UnitLesson) => void> = {
    identity: l => l.kp = l.zero_typing_check.kp = "invalid",
    sections: l => l.sections.pop(),
    duplicate: l => l.sections[1].id = l.sections[0].id,
    visual: l => l.visual = undefined,
    location: l => l.visual!.section_id = "missing",
    frames: l => l.visual = { ...compare, actions: [] },
    option: l => l.guided_predictions[0].demo = { engine: "predict-choice", correct_option_id: "missing" },
    feedback: l => l.guided_predictions[0].feedback_by_option.a = " ",
    quickCard: l => l.quick_card_bullets = [],
    binding: l => l.zero_typing_check.kp = "KP-03-002",
    verdicts: l => l.zero_typing_check.scenarios[0].verdicts.length = 2,
    misconception: l => l.zero_typing_check.scenarios[0].cause.options[0].misconception = "missing"
  };
  it.each(Object.entries(corruptions))("rejects invalid %s", (_, corrupt) => {
    const lesson = sample();
    validateUnitLesson(lesson);
    corrupt(lesson);
    expect(() => validateUnitLesson(lesson)).toThrow();
  });
  it("checks every V3 expansion and enforces the six-acronym limit", () => {
    const lesson = sample();
    const expansions = glossary.entries.map(e => {
      expect(e.firstExpansion).toBe(`${e.acronym}（${e.english}，${e.chinese}）`);
      return e.firstExpansion;
    });
    lesson.sections.forEach(s => { s.paragraphs = ["观察"]; delete s.takeaway; });
    lesson.quick_card_bullets = expansions.slice(8, 14);
    lintLessonProse(lesson);
    expect(() => lintLessonProse(lesson, 3)).toThrow();
    lesson.quick_card_bullets.push(expansions[14]);
    expect(() => lintLessonProse(lesson)).toThrow();
    for (const text of ["UNKNOWN", "SJF", "SJF（Shortest job first，短作业优先）", "SJF " + expansions[9]]) {
      lesson.quick_card_bullets = [text];
      expect(() => lintLessonProse(lesson)).toThrow();
    }
  });
});
