import { flushPromises, mount } from "@vue/test-utils";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  askLearningRecordCourseQuestion,
  type KnowledgePointQaResponse
} from "../api";
import LearningRecordCourseQaCard from "./LearningRecordCourseQaCard.vue";

vi.mock("../api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../api")>();
  return {
    ...actual,
    askLearningRecordCourseQuestion: vi.fn()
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
    request_id: "record-course-qa:00000000-0000-4000-8000-000000000801",
    result,
    answer: result === "answered" ? "进程状态描述进程当前处于什么运行情形。" : null,
    boundary_message:
      result === "blocked" ? "当前课程资料没有匹配到相关知识点。" : null,
    clarification_prompt: null,
    redirect_target: null,
    citations:
      result === "answered"
        ? [
            {
              evidence_id: "E01",
              label: "进程状态: 通俗讲解",
              source_reference: "已批准课程讲解",
              content_version_label: "v1.9"
            }
          ]
        : [],
    content_version_id: "content-version-1",
    ...overrides
  };
}

describe("LearningRecordCourseQaCard", () => {
  beforeEach(() => {
    vi.mocked(askLearningRecordCourseQuestion).mockReset();
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("submits a single-turn course-knowledge question with the record-course-qa prefix", async () => {
    vi.mocked(askLearningRecordCourseQuestion).mockResolvedValue(
      qaResponse("answered")
    );
    const wrapper = mount(LearningRecordCourseQaCard, { props });

    await wrapper.get("textarea").setValue("什么是进程状态?");
    await wrapper.get("form").trigger("submit");
    await flushPromises();

    const call = vi.mocked(askLearningRecordCourseQuestion).mock.calls[0];
    expect(call?.[0]).toBe("student-token");
    expect(String(call?.[1])).toMatch(
      /^record-course-qa:[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i
    );
    expect(call?.[2]).toEqual({
      course_id: "course-1",
      question: "什么是进程状态?"
    });
    expect(wrapper.text()).toContain("进程状态描述进程当前处于什么运行情形。");
    expect(wrapper.text()).toContain("操作系统知识");
    expect(wrapper.text()).not.toContain("只解释你的学习情况");
  });

  it("shows a no-hit boundary without starting a conversation", async () => {
    vi.mocked(askLearningRecordCourseQuestion).mockResolvedValue(
      qaResponse("blocked")
    );
    const wrapper = mount(LearningRecordCourseQaCard, { props });

    await wrapper.get("textarea").setValue("斐波那契数列的第10项是多少?");
    await wrapper.get("form").trigger("submit");
    await flushPromises();

    expect(wrapper.text()).toContain("当前课程资料没有匹配到相关知识点。");
    expect(vi.mocked(askLearningRecordCourseQuestion).mock.calls).toHaveLength(
      1
    );
  });
});
