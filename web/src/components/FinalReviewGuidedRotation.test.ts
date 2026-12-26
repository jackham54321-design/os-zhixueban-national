vi.mock('../useSchoolFinalProgress',()=>import('../test/mockSchoolFinalProgress'));
import { afterEach, describe, expect, it, vi } from "vitest";
import { flushPromises } from "@vue/test-utils";
import { mountWithRouter } from "../test/mountWithRouter";
import FinalReviewProblem from "./FinalReviewProblem.vue";
import { finalProblemPages, guidedFinalProblem, teacherFinalProblems } from "../finalReviewProblems";

const url = (mode = "") => `/learn/final/problems/disk-rotation?courseId=308cfdbc-785b-426a-bd04-e14fb70bface${mode}`;
describe("disk rotation transfers the eight-record demonstration to the original ten-record school homework", () => {
  afterEach(() => vi.unstubAllGlobals());
  it("shows the complete distinct homework before checking, preserving its ten-row table and both questions", async () => {
    const source = finalProblemPages.find(p => p.slug === "disk-rotation")!;
    const g = guidedFinalProblem("disk-rotation")!;
    expect(g.independent.question.text).not.toBe(source.question.text);
    expect(g.independent.question.tables[0]!.rows).toHaveLength(10);
    const w = await mountWithRouter(FinalReviewProblem, url("&mode=independent"));
    expect(w.findAll("iframe")).toHaveLength(0);
    expect(w.text()).toContain(g.independent.question.text);
    expect(w.text()).not.toContain(source.question.text);
    expect(w.get("#final-problem-title").text()).toBe(g.copy.independent_label);
    for (const part of g.independent.question.parts) expect(w.text()).toContain(part);
    expect(w.findAll(".final-problem-question tbody tr")).toHaveLength(10);
    expect(w.find("[data-written-reference]").exists()).toBe(false);
    expect(w.text()).not.toContain(g.independent.answer);
    w.unmount();
  });
  it("reveals a neutral reference only after an explicit nonblank draft, and clears it on edit", async () => {
    const fetch = vi.fn(); vi.stubGlobal("fetch", fetch);
    const g = guidedFinalProblem("disk-rotation")!;
    const w = await mountWithRouter(FinalReviewProblem, url("&mode=independent"));
    await w.get("textarea").setValue(" \n ");
    expect(w.get("[data-original-written] button").attributes("disabled")).toBeDefined();
    await w.get("textarea").setValue("按10条记录逐条列出等待、读入与处理过程");
    expect(w.find("[data-written-reference]").exists()).toBe(false);
    await w.get("[data-original-written] button").trigger("click");
    expect(w.get("[data-written-reference]").text()).toBe(g.independent.answer);
    expect(w.get("[data-original-written] [role=status]>strong").text()).toBe("对照参考解，自查过程");
    for (const s of g.independent.sources) expect(w.text()).toContain(s.locator);
    await w.get("textarea").setValue("修改我的计算");
    expect(w.find("[data-written-reference]").exists()).toBe(false);
    expect(fetch).not.toHaveBeenCalled();
    w.unmount();
  });
  it("returns to the existing precise explanation, retains the original eight-record question, and clears a different route draft", async () => {
    const g = guidedFinalProblem("disk-rotation")!;
    const source = finalProblemPages.find(p => p.slug === "disk-rotation")!;
    const w = await mountWithRouter(FinalReviewProblem, url() + g.review_hash);
    expect(w.get("[data-problem-reading]").attributes("open")).toBeDefined();
    expect(w.get(g.review_hash).text().length).toBeGreaterThan(20);
    expect(w.text()).toContain(source.question.text);
    expect(w.findAll(".final-problem-question tbody tr")).toHaveLength(8);
    expect(w.get("#final-problem-title").text()).toBe(source.title);
    await w.vm.$router.push(url("&mode=independent")); await flushPromises();
    await w.get("textarea").setValue("本题草稿");
    await w.vm.$router.push("/learn/final/problems/disk-seek?mode=independent"); await flushPromises();
    expect((w.get("textarea").element as HTMLTextAreaElement).value).toBe("");
    expect(w.text()).toContain(finalProblemPages.find(p => p.slug === "disk-seek")!.question.text);
    w.unmount();
  });
  it("retains the required curriculum and original source identities while distinguishing every judgement option", () => {
    expect(teacherFinalProblems).toHaveLength(12);
    expect(teacherFinalProblems.every(p => Boolean(guidedFinalProblem(p.slug)))).toBe(true);
    const g = guidedFinalProblem("disk-rotation")!;
    expect(g.cases).toHaveLength(3);
    for (const c of g.cases) {
      expect(c.options.map(o => o.id)).toEqual(["A", "B", "C", "D"]);
      expect(new Set(Object.values(c.feedback)).size).toBe(4);
      expect(c.steps).toHaveLength(3);
      for (const e of c.emphasis) expect(c.stem).toContain(e);
    }
    expect(g.independent.sources[0]!.source).toBe("操作系统作业及答案.docx");
    expect(g.independent.sources[0]!.path).toContain("/习题/操作系统作业/");
    expect(g.independent.sources.every(s => !s.source.endsWith(".md") && s.path.startsWith("local-source/"))).toBe(true);
    expect(guidedFinalProblem("index-capacity")).toBeUndefined();
    expect(guidedFinalProblem("address")).toBeUndefined();
  });
});
