vi.mock('../useSchoolFinalProgress',()=>import('../test/mockSchoolFinalProgress'));
import { afterEach, describe, expect, it, vi } from "vitest";
import { flushPromises } from "@vue/test-utils";
import { mountWithRouter } from "../test/mountWithRouter";
import FinalReviewProblem from "./FinalReviewProblem.vue";
import { finalProblemPages, guidedFinalProblem } from "../finalReviewProblems";

const ids = ["banker", "replacement"];
const url = (id: string, mode = "") => `/learn/final/problems/${id}?courseId=308cfdbc-785b-426a-bd04-e14fb70bface${mode}`;
describe("school banker and replacement problems hand off complete originals", () => {
  afterEach(() => vi.unstubAllGlobals());
  it.each(ids)("%s keeps all original subquestions and tables in independent mode", async id => {
    const source = finalProblemPages.find(p => p.slug === id)!;
    const guided = guidedFinalProblem(id)!;
    expect(guided.independent.question).toEqual(source.question);
    const w = await mountWithRouter(FinalReviewProblem, url(id, "&mode=independent"));
    expect(w.findAll("iframe")).toHaveLength(0);
    expect(w.text()).toContain(source.question.text);
    for (const part of source.question.parts) expect(w.text()).toContain(part);
    for (const t of source.question.tables) for (const r of t.rows) for (const c of r) expect(w.text()).toContain(c);
    expect(w.find("[data-written-reference]").exists()).toBe(false);
    w.unmount();
  });
  it.each(ids)("%s reveals neutral source-backed checking only after an explicit draft submission", async id => {
    const fetch = vi.fn(); vi.stubGlobal("fetch", fetch);
    const guided = guidedFinalProblem(id)!;
    const w = await mountWithRouter(FinalReviewProblem, url(id, "&mode=independent"));
    await w.get("textarea").setValue(" \n ");
    expect(w.get("[data-original-written] button").attributes("disabled")).toBeDefined();
    await w.get("textarea").setValue("先列我的计算过程");
    expect(w.find("[data-written-reference]").exists()).toBe(false);
    await w.get("[data-original-written] button").trigger("click");
    expect(w.get("[data-written-reference]").text()).toBe(guided.independent.answer);
    expect(w.get("[data-original-written] [role=status] > strong").text()).toBe("对照参考解，自查过程");
    for (const s of guided.independent.sources) expect(w.text()).toContain(s.locator);
    await w.get("textarea").setValue("修改我的过程");
    expect(w.find("[data-written-reference]").exists()).toBe(false);
    expect(fetch).not.toHaveBeenCalled();
    w.unmount();
  });
  it.each(ids)("%s returns to an existing precise explanation without mixing another draft", async id => {
    const g = guidedFinalProblem(id)!;
    const w = await mountWithRouter(FinalReviewProblem, url(id) + g.review_hash);
    expect(w.get("[data-problem-reading]").attributes("open")).toBeDefined();
    expect(w.get(g.review_hash).text().length).toBeGreaterThan(20);
    await w.vm.$router.push(url(id, "&mode=independent")); await flushPromises();
    await w.get("textarea").setValue("本题草稿");
    await w.vm.$router.push(url(id === ids[0] ? ids[1]! : ids[0]!, "&mode=independent")); await flushPromises();
    expect((w.get("textarea").element as HTMLTextAreaElement).value).toBe("");
    w.unmount();
  });
  it("uses original school files and distinguishes all four choices in each judgement", () => {
    for (const id of ids) {
      const g = guidedFinalProblem(id)!;
      expect(g.cases).toHaveLength(3);
      for (const c of g.cases) {
        expect(c.options.map(o => o.id)).toEqual(["A", "B", "C", "D"]);
        expect(new Set(Object.values(c.feedback)).size).toBe(4);
        expect(c.steps).toHaveLength(3);
        for (const e of c.emphasis) expect(c.stem).toContain(e);
      }
      expect(g.independent.sources.every(s => !s.source.endsWith(".md") && s.path.startsWith("local-source/"))).toBe(true);
    }
    expect(guidedFinalProblem("index-capacity")).toBeUndefined();
    expect(guidedFinalProblem("unknown")).toBeUndefined();
  });
});
