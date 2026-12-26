import { describe, expect, it } from "vitest";
import { mountWithRouter } from "../test/mountWithRouter";
import SchoolFinalEssential from "./SchoolFinalEssential.vue";
import { schoolFinal } from "../schoolFinal";

const lesson = (id: string, hash = "") => `/learn/final/essentials/${id}?courseId=${schoolFinal.course_id}${hash}`;
describe("lesson practice handoff and deadlock sample", () => {
  it("starts the sample with its interactive judgement, keeping the answer prose folded", async () => {
    const w = await mountWithRouter(SchoolFinalEssential, lesson("deadlock-handling"));
    expect(w.find('[data-guided-deadlock] iframe').exists()).toBe(true);
    expect(w.find('#reading-brief').exists()).toBe(false);
    const link = w.get('[data-topic-practice]');
    expect(link.attributes('href')).toContain('topic=deadlock-handling');
    expect(link.attributes('href')).toContain('mode=scope');
    const disclosure = w.get('[data-deadlock-reading]');
    (disclosure.element as HTMLDetailsElement).open = true;
    await disclosure.trigger('toggle');
    expect(w.find('#reading-brief').exists()).toBe(true);
    expect(w.findAll('iframe')).toHaveLength(1);
    w.unmount();
  });
  it("opens the exact recovery paragraph when returning from an incorrect independent answer", async () => {
    const w = await mountWithRouter(SchoolFinalEssential, lesson("deadlock-handling", '#teaching-block-SCHOOL-deadlock-handling-detail-5'));
    expect(w.get('[data-deadlock-reading]').attributes('open')).toBeDefined();
    expect(w.get('#reading-detail-tab').attributes('aria-selected')).toBe('true');
    expect(w.get('#teaching-block-SCHOOL-deadlock-handling-detail-5').text()).toContain('回收');
    w.unmount();
  });
  it("exits focused reading when its disclosure closes, keeping the judgement reachable", async () => {
    const w = await mountWithRouter(SchoolFinalEssential, lesson('deadlock-handling', '#teaching-block-SCHOOL-deadlock-handling-detail-5'));
    const tools = w.findComponent({ name: 'Exam408ReadingTools' });
    tools.vm.$emit('change', 22, true);await w.vm.$nextTick();
    expect(w.classes()).toContain('exam408-focused');
    const disclosure = w.get('[data-deadlock-reading]');
    (disclosure.element as HTMLDetailsElement).open = false;await disclosure.trigger('toggle');
    expect(w.classes()).not.toContain('exam408-focused');
    expect(w.find('[data-guided-deadlock] iframe').exists()).toBe(true);
    w.unmount();
  });
  it("links existing matching questions and newly paired teacher-scope originals", async () => {
    const mapped = await mountWithRouter(SchoolFinalEssential, lesson('system-call-basics'));
    expect(mapped.get('[data-topic-practice]').attributes('href')).toContain('topic=system-call-basics');
    mapped.unmount();
    const newlyPaired = await mountWithRouter(SchoolFinalEssential, lesson('mailbox-types'));
    expect(newlyPaired.get('[data-topic-practice]').attributes('href')).toContain('topic=mailbox-types');
    expect(newlyPaired.get('[data-topic-practice]').attributes('href')).toContain('mode=scope');
    expect(newlyPaired.text()).not.toContain('暂未收录');
    expect(newlyPaired.find('[data-guided-topic] iframe').exists()).toBe(true);
    newlyPaired.unmount();
  });
});
