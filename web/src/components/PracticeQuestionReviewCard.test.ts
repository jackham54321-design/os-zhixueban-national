import { mount } from "@vue/test-utils";
import { describe, expect, it } from "vitest";

import type { PracticeReviewQuestion } from "../api";
import PracticeQuestionReviewCard from "./PracticeQuestionReviewCard.vue";

const question: PracticeReviewQuestion = {
  source_id: "OS408-PT-Q-ORIG-L03-01",
  difficulty: "基础",
  prompt: "运行进程的时间片用完后，通常首先转为（ ）。",
  options: { A: "阻塞态", B: "就绪态", C: "终止态", D: "创建态" },
  standard_answer: "B",
  misconception_tags: ["时间片误判阻塞"],
  original_explanation: {
    answer_logic: "它只是失去CPU，其他运行条件仍具备。",
    option_analysis: {
      A: "没有等待非CPU条件。",
      B: "正确。",
      C: "进程并未结束。",
      D: "进程早已创建。"
    }
  }
};

describe("PracticeQuestionReviewCard", () => {
  it("keeps the answer folded until the reviewer asks", async () => {
    const wrapper = mount(PracticeQuestionReviewCard, { props: { question, reviewMode: true } });

    expect(wrapper.text()).toContain("运行进程的时间片用完");
    expect(wrapper.text()).toContain("A. 阻塞态");
    expect(wrapper.text()).toContain("时间片误判阻塞");
    expect(wrapper.text()).not.toContain("标准答案：B");

    const reveal = wrapper.get("[data-action='reveal-practice-review-answer']");
    expect(reveal.attributes("aria-expanded")).toBe("false");
    await reveal.trigger("click");

    expect(reveal.attributes("aria-expanded")).toBe("true");
    expect(wrapper.text()).toContain("标准答案：B");
    expect(wrapper.text()).toContain("它只是失去CPU");
    expect(wrapper.text()).toContain("A · 没有等待非CPU条件。");
    expect(wrapper.text()).toContain("D · 进程早已创建。");
  });

  it("lets a student choose before revealing the original practice explanation", async () => {
    const wrapper = mount(PracticeQuestionReviewCard, { props: { question } });
    const reveal = wrapper.get("[data-action='reveal-practice-review-answer']");
    expect(reveal.attributes("disabled")).toBeDefined();
    expect(wrapper.text()).not.toContain("标准答案：B");
    await wrapper.get('input[value="A"]').setValue();
    await reveal.trigger("click");
    expect(wrapper.text()).toContain("你的选择：A");
    expect(wrapper.text()).toContain("标准答案：B");
  });
});
