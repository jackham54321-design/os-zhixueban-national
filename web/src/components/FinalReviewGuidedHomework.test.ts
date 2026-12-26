vi.mock('../useSchoolFinalProgress',()=>import('../test/mockSchoolFinalProgress'));
import { afterEach, describe, expect, it, vi } from "vitest";
import { flushPromises } from "@vue/test-utils";
import { mountWithRouter } from "../test/mountWithRouter";
import FinalReviewProblem from "./FinalReviewProblem.vue";
import { finalProblemPages, guidedFinalProblem } from "../finalReviewProblems";

const ids = ["cpu-io-timeline", "partition-homework"];
const course = "308cfdbc-785b-426a-bd04-e14fb70bface";
const url = (id: string, suffix = "") => `/learn/final/problems/${id}?courseId=${course}${suffix}`;
describe("teacher homework guided and independent handoff", () => {
  afterEach(() => vi.unstubAllGlobals());
  it.each(ids)("%s starts at judgement and keeps original prose optional", async id => {
    const w = await mountWithRouter(FinalReviewProblem, url(id));
    expect(w.findAll("[data-guided-problem] iframe")).toHaveLength(1);
    expect(w.find("#reading-brief").exists()).toBe(false);
    expect(w.get("[data-problem-practice]").attributes("href")).toBe(url(id, "&mode=independent"));
    const details = w.get("[data-problem-reading]");
    (details.element as HTMLDetailsElement).open = true;
    await details.trigger("toggle");
    expect(w.find("#reading-brief").exists()).toBe(true);
    expect(w.findAll("iframe")).toHaveLength(1);
    w.unmount();
  });
  it.each(ids)("%s preserves the full original question and all its subquestions", async id => {
    const source = finalProblemPages.find(p => p.slug === id)!;
    const q = guidedFinalProblem(id)!.independent;
    expect(q.question).toEqual(source.question);
    const w = await mountWithRouter(FinalReviewProblem, url(id, "&mode=independent"));
    expect(w.text()).toContain(source.question.text);
    for (const part of source.question.parts) expect(w.text()).toContain(part);
    for (const table of source.question.tables)
      for (const row of table.rows) for (const cell of row) expect(w.text()).toContain(cell);
    expect(w.findAll("iframe")).toHaveLength(0);
    expect(w.find("#reading-brief").exists()).toBe(false);
    expect(w.findAll("[data-original-written] textarea")).toHaveLength(1);
    w.unmount();
  });
  it.each(ids)("%s requires a draft and explicit check, never auto-grades", async id => {
    const fetch = vi.fn(); vi.stubGlobal("fetch", fetch);
    const q = guidedFinalProblem(id)!.independent;
    const w = await mountWithRouter(FinalReviewProblem, url(id, "&mode=independent"));
    expect(w.get("[data-original-written] button").attributes("disabled")).toBeDefined();
    expect(w.find("[data-written-reference]").exists()).toBe(false);
    expect(w.text()).not.toContain(q.answer);
    expect(w.text()).not.toContain(q.sources[1]!.locator);
    await w.get("textarea").setValue(" \n ");
    expect(w.get("[data-original-written] button").attributes("disabled")).toBeDefined();
    const draft = "我先自己列出过程，还需要检查。";
    await w.get("textarea").setValue(draft);
    expect(w.find("[data-written-reference]").exists()).toBe(false);
    await w.get("[data-original-written] button").trigger("click");
    expect(w.get("[data-written-reference]").text()).toBe(q.answer);
    expect(w.get("[data-original-written] [role=status]").findAll("ol li")).toHaveLength(3);
    expect(w.get("[data-original-written] [role=status]").text()).not.toContain("答对了");
    expect((w.get("textarea").element as HTMLTextAreaElement).value).toBe(draft);
    expect(w.text()).toContain(q.sources[1]!.locator);
    expect(w.get("[data-problem-review]").attributes("href")).toBe(url(id) + guidedFinalProblem(id)!.review_hash);
    await w.get("textarea").setValue(q.answer);
    expect(w.find("[data-written-reference]").exists()).toBe(false);
    expect(w.text()).not.toContain(q.sources[1]!.locator);
    await w.get("[data-original-written] button").trigger("click");
    expect(w.get("[data-original-written] [role=status]").text()).not.toContain("答对了");
    expect(fetch).not.toHaveBeenCalled();
    w.unmount();
  });
  it.each(ids)("%s returns to the precise original explanation", async id => {
    const guided = guidedFinalProblem(id)!;
    const w = await mountWithRouter(FinalReviewProblem, url(id) + guided.review_hash);
    expect(w.get("[data-problem-reading]").attributes("open")).toBeDefined();
    expect(w.get("#reading-detail-tab").attributes("aria-selected")).toBe("true");
    expect(w.get(guided.review_hash).text().length).toBeGreaterThan(20);
    w.unmount();
  });
  it("clears old draft, reference and focus when the route changes", async () => {
    const w = await mountWithRouter(FinalReviewProblem, url(ids[0]!, "&mode=independent"));
    await w.get("textarea").setValue("上一题的草稿");
    await w.get("[data-original-written] button").trigger("click");
    await w.vm.$router.push(url(ids[1]!, "&mode=independent"));
    await flushPromises();
    expect((w.get("textarea").element as HTMLTextAreaElement).value).toBe("");
    expect(w.find("[data-written-reference]").exists()).toBe(false);
    await w.vm.$router.push(url("unknown", "&mode=independent"));
    await flushPromises();
    expect(w.text()).toContain("未找到这道题");
    expect(w.find("textarea").exists()).toBe(false);
    w.unmount();
  });
  it("does not enable the new flow on the excluded network pages", () => {
    expect(guidedFinalProblem("index-capacity")).toBeUndefined();
    expect(guidedFinalProblem("unknown")).toBeUndefined();
  });
});

