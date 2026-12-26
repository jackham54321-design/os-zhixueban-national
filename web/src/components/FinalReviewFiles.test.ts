vi.mock('../useSchoolFinalProgress',()=>import('../test/mockSchoolFinalProgress'));
import { afterEach, describe, expect, it, vi } from "vitest";
import { flushPromises } from "@vue/test-utils";
import { mountWithRouter } from "../test/mountWithRouter";
import FinalReviewProblem from "./FinalReviewProblem.vue";
import FinalReviewSample from "./FinalReviewSample.vue";
import SchoolFinalEssential from "./SchoolFinalEssential.vue";
import { finalProblemPages, guidedFinalProblem, finalProblemVariant, teacherFinalProblems } from "../finalReviewProblems";

const course = "308cfdbc-785b-426a-bd04-e14fb70bface";
const slugs = ["pipeline", "file-directory", "file-linked", "file-bitmap"];
const url = (slug: string, mode = "") => `${slug === "pipeline" ? "/learn/final/sample" : `/learn/final/problems/${slug}`}?courseId=${course}${mode ? `&mode=${mode}` : ""}`;
describe("school pipeline and file homework stay distinct from optional adapted practice", () => {
  afterEach(() => vi.unstubAllGlobals());
  for (const slug of slugs) {
    it(`${slug} keeps complete original questions and an exact explanation without early answers`, async () => {
      const fetch = vi.fn(); vi.stubGlobal("fetch", fetch);
      const guide = guidedFinalProblem(slug)!;
      const component = slug === "pipeline" ? FinalReviewSample : FinalReviewProblem;
      const w = await mountWithRouter(component, url(slug, "independent"));
      expect(w.text()).toContain(guide.independent.question.text);
      for (const part of guide.independent.question.parts) expect(w.text()).toContain(part);
      expect(w.find("iframe").exists()).toBe(false);
      expect(w.find("[data-written-reference]").exists()).toBe(false);
      expect(w.find("[data-problem-variant]").exists()).toBe(false);
      await w.get("textarea").setValue(" \n ");
      expect(w.get("[data-original-written] button").attributes("disabled")).toBeDefined();
      await w.get("textarea").setValue("先列条件，再写独立推导过程");
      await w.get("[data-original-written] button").trigger("click");
      expect(w.get("[data-written-reference]").text()).toBe(guide.independent.answer);
      expect(w.get("[data-problem-variant]").attributes("href")).toBe(url(slug, "variant"));
      expect(w.get("[data-problem-review]").attributes("href")).toBe(url(slug) + guide.review_hash);
      await w.get("textarea").setValue("修改计算");
      expect(w.find("[data-written-reference]").exists()).toBe(false);
      expect(fetch).not.toHaveBeenCalled();
      w.unmount();
    });
    it(`${slug} marks the optional variant as adapted, clears old work, and keeps its own reference`, async () => {
      const v = finalProblemVariant(slug)!;
      const component = slug === "pipeline" ? FinalReviewSample : FinalReviewProblem;
      const w = await mountWithRouter(component, url(slug, "independent"));
      await w.get("textarea").setValue("原题草稿");
      await w.vm.$router.push(url(slug, "variant")); await flushPromises();
      expect(w.text()).toContain("本校题型变式（改编） · 选做");
      expect(w.text()).toContain(v.question.text);
      expect((w.get("textarea").element as HTMLTextAreaElement).value).toBe("");
      expect(w.find("[data-written-reference]").exists()).toBe(false);
      await w.get("textarea").setValue("重新按变式条件推导");
      await w.get("[data-original-written] button").trigger("click");
      expect(w.get("[data-written-reference]").text()).toBe(v.answer);
      expect(w.get("[data-problem-original]").attributes("href")).toBe(url(slug, "independent"));
      await w.vm.$router.push(url(slug, "variant").replace(course, "another-course")); await flushPromises();
      expect((w.get("textarea").element as HTMLTextAreaElement).value).toBe("");
      expect(w.find("[data-written-reference]").exists()).toBe(false);
      w.unmount();
    });
    it(`${slug} has an actual exact review target and preserves the dedicated interactive model`, async () => {
      const g = guidedFinalProblem(slug)!;
      const component = slug === "pipeline" ? FinalReviewSample : FinalReviewProblem;
      const w = await mountWithRouter(component, url(slug) + g.review_hash);
      expect(w.get("[data-problem-reading]").attributes("open")).toBeDefined();
      expect(w.get(g.review_hash).text().length).toBeGreaterThan(20);
      expect(w.find("iframe").exists()).toBe(true);
      w.unmount();
    });
  }
  it("adds only three file homework stops, keeping the original sample URL as the single pipeline entry", () => {
    expect(teacherFinalProblems).toHaveLength(12);
    expect(teacherFinalProblems.some(p => p.slug === "pipeline")).toBe(false);
    expect(finalProblemPages.filter(p => p.slug === "pipeline")).toHaveLength(1);
    expect(finalProblemVariant("index-capacity")).toBeUndefined();
    expect(finalProblemVariant("unknown")).toBeUndefined();
    for (const slug of slugs) {
      const g = guidedFinalProblem(slug)!;
      expect(g.cases).toHaveLength(3);
      for (const c of g.cases) {
        expect(c.options.map(o => o.id)).toEqual(["A", "B", "C", "D"]);
        expect(new Set(Object.values(c.feedback)).size).toBe(4);
        expect(c.steps).toHaveLength(3);
      }
      expect(g.independent.sources[0]!.path.startsWith("local-source/")).toBe(true);
      expect(finalProblemVariant(slug)!.steps).toHaveLength(3);
    }
  });
  it("connects the existing file foundation to the three exact homework pages without replacing its original fill-in practice", async () => {
    const w = await mountWithRouter(SchoolFinalEssential, `/learn/final/essentials/file-basics?courseId=${course}`);
    const links = w.get("[data-file-homework-links]");
    expect(links.findAll("a")).toHaveLength(3);
    for (const slug of slugs.slice(1)) expect(links.find(`a[href="${url(slug)}"]`).exists()).toBe(true);
    expect(w.get("[data-topic-practice]").attributes("href")).toContain("topic=file-basics&mode=independent");
    await w.vm.$router.push(`/learn/final/essentials/process-thread?courseId=${course}`); await flushPromises();
    expect(w.find("[data-file-homework-links]").exists()).toBe(false);
    w.unmount();
  });
});
