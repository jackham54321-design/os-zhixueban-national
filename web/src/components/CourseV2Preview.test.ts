import { flushPromises, mount } from "@vue/test-utils";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import CourseV2Preview from "./CourseV2Preview.vue";
import SchedulingTrace from "./SchedulingTrace.vue";
import { courseV2 } from "../content/courseV2";

describe("isolated course v2 preview", () => {
  beforeEach(() => {
    localStorage.clear();
    sessionStorage.clear();
    window.history.replaceState(null, "", "/course-v2.html?theme=folio&lesson=OS408-SC-L02");
    vi.spyOn(window, "scrollTo").mockImplementation(() => undefined);
  });
  afterEach(() => { vi.restoreAllMocks(); });

  it("switches full layouts without losing the current question, restores reading location and handles the no-exam state", async () => {
    const wrapper = mount(CourseV2Preview);
    expect(wrapper.get("h1").text()).toContain("SRTF");
    expect(wrapper.findAll(".module-group")).toHaveLength(8);
    await wrapper.get('.formative-checkpoint input[value="B"]').setValue();
    await wrapper.get(".formative-checkpoint").trigger("submit");
    expect(wrapper.text()).toContain("判断正确");
    await wrapper.get('.proposal-bar a[href*="theme=fusion"]').trigger("click");
    expect(wrapper.attributes("data-theme")).toBe("fusion");
    expect(wrapper.text()).toContain("判断正确");
    await wrapper.get('.practice-switch button:last-child').trigger("click");
    expect(wrapper.text()).toContain("这课还没有绑定已核验真题");
    await wrapper.get('.module-group a[href*="OS408-MM-L06"]').trigger("click");
    await flushPromises();
    expect(wrapper.get("h1").text()).toBe("页面置换、工作集与颠簸");
    expect(wrapper.find(".checkpoint-feedback").exists()).toBe(false);
    await wrapper.get(".mark-read").trigger("click");
    wrapper.unmount();
    const restored = mount(CourseV2Preview);
    expect(restored.get("h1").text()).toBe("页面置换、工作集与颠簸");
    expect(restored.get(".reading-count").text()).toContain("1");
    expect(restored.attributes("data-theme")).toBe("fusion");
    restored.unmount();
  });

  it("falls back from malformed saved state and broken images without showing a broken image", async () => {
    localStorage.setItem("os408-v2-preview-reading-v1", "not-json");
    const wrapper = mount(CourseV2Preview);
    expect(wrapper.text()).toContain("本机书签不可用");
    await wrapper.get(".course-diagram img").trigger("error");
    expect(wrapper.find(".course-diagram img").exists()).toBe(false);
    expect(wrapper.text()).toContain("插图暂时没有载入");
    await wrapper.get(".diagram-error button").trigger("click");
    expect(wrapper.find(".course-diagram img").exists()).toBe(true);
    wrapper.unmount();
  });
  it("renders the reviewed method deepening and links the full separate exam bank", async () => {
    window.history.replaceState(null, "", "/course-v2.html?theme=fusion&lesson=OS408-SD-L01");
    const wrapper = mount(CourseV2Preview);
    expect(wrapper.text()).toContain("先逐项验性质，再判断算法");
    expect(wrapper.text()).toContain("空闲让进");
    expect(wrapper.find('a[href="./exam-review.html"]').exists()).toBe(true);
    expect(courseV2.lessons.filter(lesson => lesson.method_sections?.length)).toHaveLength(12);
    wrapper.unmount();
  });

  it("retains distinct canonical lessons, complete choice options and source-backed true questions", () => {
    expect(new Set(courseV2.lessons.map((item) => item.id)).size).toBe(42);
    const trueIds = new Set<string>();
    for (const lesson of courseV2.lessons) {
      expect(lesson.practice).toHaveLength(7);
      for (const question of [...lesson.practice, ...lesson.true_exams]) {
        expect(Object.keys(question.options).sort()).toEqual(["A", "B", "C", "D"]);
        expect(question.options[question.standard_answer]).toBeTruthy();
      }
      for (const question of lesson.true_exams) {
        trueIds.add(question.source_id);
        expect(question.verification_sources?.length).toBeGreaterThanOrEqual(2);
      }
    }
    expect(trueIds.size).toBe(44);
  });

  it("steps a scheduling explanation and resets its index when switching algorithms", async () => {
    const wrapper = mount(SchedulingTrace);
    await wrapper.get(".trace-controls button:last-of-type").trigger("click");
    expect(wrapper.get(".trace-reason").text()).toContain("抢占 A");
    await wrapper.get(".trace-modes button:first-child").trigger("click");
    expect(wrapper.findAll(".trace-lane .trace-segment")).toHaveLength(3);
    expect(wrapper.get(".trace-reason").text()).toContain("0 时仅 A");
    expect(wrapper.get(".trace-controls button:first-child").attributes("disabled")).toBeDefined();
  });

  it("defaults to fusion, excludes B, searches titles and offers controllable reading and derivation", async () => {
    window.history.replaceState(null, "", "/course-v2.html?theme=studio&lesson=OS408-SC-L02");
    // Visibility assertions need document-backed computed styles in jsdom.
    const wrapper = mount(CourseV2Preview, { attachTo: document.body });
    expect(wrapper.attributes("data-theme")).toBe("fusion");
    expect(wrapper.text()).not.toContain("B · 工作台");
    await wrapper.get('.catalog-search input').setValue("银行家");
    expect(wrapper.findAll('.module-group a')).toHaveLength(1);
    expect(wrapper.get('.module-group a').text()).toContain("安全序列");
    await wrapper.get('.catalog-search input').setValue("不存在的一课");
    expect(wrapper.get('.catalog-empty').text()).toContain("没有匹配");
    await wrapper.get('.catalog-empty button').trigger('click');
    expect(wrapper.findAll('.module-group')).toHaveLength(8);
    await wrapper.get('button[aria-label="增大正文字号"]').trigger('click');
    expect(wrapper.attributes('style')).toContain('--lesson-size: 20px');
    await wrapper.get('#reading-settings-toggle').trigger('click');
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
    await flushPromises();
    expect(wrapper.get('#reading-settings-toggle').attributes('aria-expanded')).toBe('false');
    expect(document.activeElement?.id).toBe('reading-settings-toggle');
    await wrapper.get('.focus-toggle').trigger('click');
    expect(wrapper.classes()).toContain('focus-reading');
    const firstWorked = wrapper.findAll('.worked-problem')[0]!;
    const extraWorked = wrapper.findAll('.worked-problem')[1]!;
    expect(firstWorked.findAll('.worked-steps li').filter((li) => li.isVisible())).toHaveLength(1);
    await firstWorked.get('.worked-progress button').trigger('click');
    expect(firstWorked.findAll('.worked-steps li').every((li) => li.isVisible())).toBe(true);
    expect(extraWorked.findAll('.worked-steps li').filter((li) => li.isVisible())).toHaveLength(1);
    wrapper.unmount();
  });

  it("restores formative answers across questions and reload while rejecting stale question content", async () => {
    const wrapper = mount(CourseV2Preview);
    await wrapper.get('.formative-checkpoint input[value="B"]').setValue();
    await wrapper.get('.formative-checkpoint').trigger('submit');
    await wrapper.get('.question-pagination button:last-child').trigger('click');
    expect(wrapper.find('.checkpoint-feedback').exists()).toBe(false);
    await wrapper.get('.question-pagination button:first-child').trigger('click');
    expect(wrapper.get('.checkpoint-feedback').text()).toContain('判断正确');
    wrapper.unmount();
    const restored = mount(CourseV2Preview);
    expect(restored.get('.checkpoint-feedback').text()).toContain('你的选择：B');
    restored.unmount();
    const saved = JSON.parse(sessionStorage.getItem('os408-v2-formative-session-v1')!);
    for (const item of Object.values(saved) as Array<{ fingerprint: string }>) item.fingerprint = 'stale';
    sessionStorage.setItem('os408-v2-formative-session-v1', JSON.stringify(saved));
    const stale = mount(CourseV2Preview);
    expect(stale.find('.checkpoint-feedback').exists()).toBe(false);
    stale.unmount();
  });

  it("resumes the exact question and an unsubmitted choice without revealing its answer", async () => {
    const wrapper = mount(CourseV2Preview);
    await wrapper.get('.question-pagination button:last-child').trigger('click');
    await wrapper.get('.formative-checkpoint input[value="A"]').setValue();
    const prompt = wrapper.get('.formative-checkpoint legend').text();
    wrapper.unmount();
    const restored = mount(CourseV2Preview);
    expect(restored.get('.formative-checkpoint legend').text()).toBe(prompt);
    expect(restored.get('.question-pagination > span').text()).toBe('2 / 7');
    expect((restored.get('.formative-checkpoint input[value="A"]').element as HTMLInputElement).checked).toBe(true);
    expect(restored.find('.checkpoint-feedback').exists()).toBe(false);
    restored.unmount();
  });
});
