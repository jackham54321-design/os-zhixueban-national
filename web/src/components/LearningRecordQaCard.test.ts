import { flushPromises, mount } from "@vue/test-utils";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { askLearningRecordQuestion, type KnowledgePointQaResponse } from "../api";
import LearningRecordQaCard from "./LearningRecordQaCard.vue";

vi.mock("../api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../api")>();
  return {
    ...actual,
    askLearningRecordQuestion: vi.fn()
  };
});

const props = {
  accessToken: "student-token",
  courseId: "course-1"
};

function qaResponse(
  result: KnowledgePointQaResponse["result"],
  overrides: Partial<KnowledgePointQaResponse> = {}
): KnowledgePointQaResponse {
  return {
    request_id: "record-qa:00000000-0000-4000-8000-000000000701",
    result,
    answer: result === "answered" ? "下一步继续未完成的阶段。" : null,
    boundary_message: result === "blocked" ? "请到知识点页使用答疑卡。" : null,
    clarification_prompt: null,
    redirect_target: null,
    citations:
      result === "answered"
        ? [
            {
              evidence_id: "E01",
              label: "学习档案摘要",
              source_reference: "学习档案当前版本",
              content_version_label: "v1.9"
            }
          ]
        : [],
    content_version_id: "content-version-1",
    ...overrides
  };
}

describe("LearningRecordQaCard", () => {
  beforeEach(() => {
    vi.mocked(askLearningRecordQuestion).mockReset();
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("submits a single-turn record question with the record-qa prefix", async () => {
    vi.mocked(askLearningRecordQuestion).mockResolvedValue(qaResponse("answered"));
    const wrapper = mount(LearningRecordQaCard, { props });

    await wrapper.get("textarea").setValue("下一步该做什么？");
    await wrapper.get("form").trigger("submit");
    await flushPromises();

    const call = vi.mocked(askLearningRecordQuestion).mock.calls[0];
    expect(call?.[0]).toBe("student-token");
    expect(String(call?.[1])).toMatch(
      /^record-qa:[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i
    );
    expect(call?.[2]).toEqual({
      course_id: "course-1",
      question: "下一步该做什么？"
    });
    expect(wrapper.text()).toContain("下一步继续未完成的阶段。");
    expect(wrapper.text()).toContain("只解释你的学习情况");
  });

  it("shows a blocked course-knowledge boundary without starting a conversation", async () => {
    vi.mocked(askLearningRecordQuestion).mockResolvedValue(qaResponse("blocked"));
    const wrapper = mount(LearningRecordQaCard, { props });

    await wrapper.get("textarea").setValue("什么是进程控制块？");
    await wrapper.get("form").trigger("submit");
    await flushPromises();

    expect(wrapper.text()).toContain("这个请求不能在档案页直接回答");
    expect(wrapper.text()).toContain("请到知识点页使用答疑卡。");
    expect(vi.mocked(askLearningRecordQuestion).mock.calls).toHaveLength(1);
  });
});
