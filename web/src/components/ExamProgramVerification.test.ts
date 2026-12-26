import { mount } from "@vue/test-utils";
import { describe, expect, it } from "vitest";
import type { ExamProgramQuestionVerification } from "../api";
import document from "../content/examVerificationReview.generated.json";
import ExamProgramVerification from "./ExamProgramVerification.vue";

describe("ExamProgramVerification", () => {
  it.each(document.cases)("renders bounded program facts for $label", ({ verification }) => {
    const wrapper = mount(ExamProgramVerification, { props: { verification: verification as ExamProgramQuestionVerification } });
    expect(wrapper.text()).toContain("不产生正式分数或掌握度");
    expect(wrapper.text()).toContain("不证明整题正确");
    for (const part of verification.parts) for (const fact of part.facts) expect(wrapper.text()).toContain(fact);
    if (verification.parts.some(part => part.counterexample.length)) expect(wrapper.find("details").exists()).toBe(true);
    wrapper.unmount();
  });
  it("uses escaped text rather than running learner-supplied HTML", () => {
    const verification = structuredClone(document.cases[0]!.verification) as ExamProgramQuestionVerification;
    verification.parts[0]!.facts = ['<img src="invalid" onerror="alert(1)">'];
    const wrapper = mount(ExamProgramVerification, { props: { verification } });
    expect(wrapper.find("img").exists()).toBe(false);
    expect(wrapper.text()).toContain("<img");
    wrapper.unmount();
  });
});
