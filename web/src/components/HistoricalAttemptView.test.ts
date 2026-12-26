import { flushPromises } from "@vue/test-utils";
import { afterEach, describe, expect, it, vi } from "vitest";

import { okJson } from "../test/fixtures";
import { mountWithRouter } from "../test/mountWithRouter";
import HistoricalAttemptView from "./HistoricalAttemptView.vue";

const attemptFixture = {
  stage_attempt_id: "attempt-1",
  stage_source_id: "STG-01-1",
  content_version_id: "version-1",
  content_version_label: "v1.9",
  content_version_is_current: false,
  blueprint_source_id: "FINAL-REVIEW-V3",
  attempt_number: 1,
  question_count: 1,
  questions: [
    {
      source_id: "Q-0001",
      question_type: "single_choice",
      difficulty: "基础",
      prompt: "旧版题目正文",
      options: ["A. 正确", "B. 错误"],
      response: "A",
      review_status: "not_required",
      score: 1,
      correct: true,
      assets: []
    }
  ],
  score: 1,
  core_score: 1,
  passed: true,
  weak_knowledge_point_source_ids: [],
  weak_chapters: ["进程管理"],
  completed_at: "2026-08-16T09:00:00Z"
};

describe("HistoricalAttemptView", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("keeps chapter titles with internal commas intact on separate lines", async () => {
    const chapters=["进程、线程与同步互斥","存储器管理与分页"];
    vi.stubGlobal("fetch",vi.fn<typeof fetch>().mockResolvedValue(okJson({...attemptFixture,weak_chapters:chapters})));
    const wrapper=await mountWithRouter(HistoricalAttemptView,
      "/learn/history/attempt?courseId=course-1&sessionId=session-1&attemptId=attempt-1");
    await flushPromises();
    expect(wrapper.findAll('[aria-label="薄弱章节"] li').map(node=>node.text())).toEqual(chapters);
    expect(wrapper.text()).toContain("得分 100%");
    wrapper.unmount();
  });

  it("replays the owned old attempt as read-only content", async () => {
    const fetchMock = vi
      .fn<typeof fetch>()
      .mockResolvedValue(okJson(attemptFixture));
    vi.stubGlobal("fetch", fetchMock);

    const wrapper = await mountWithRouter(
      HistoricalAttemptView,
      "/learn/history/attempt?courseId=course-1&sessionId=session-1&attemptId=attempt-1"
    );
    await flushPromises();

    expect(fetchMock.mock.calls[0]?.[0]).toBe(
      "/api/v1/learning/sessions/session-1/stage-attempts/attempt-1"
    );
    expect(wrapper.text()).toContain("历史版本 v1.9");
    expect(wrapper.text()).toContain("1 题 · 得分 100% · 薄弱章节：进程管理");
    expect(wrapper.text()).toContain("旧版题目正文");
    expect(wrapper.text()).toContain("你的答案：A");
    expect(wrapper.text()).toContain("已答对");
    expect(wrapper.text()).not.toContain("session-1");
    expect(wrapper.text()).not.toContain("提交本题");
    expect(wrapper.text()).not.toContain("形成阶段诊断");
    expect(wrapper.text()).not.toContain("开始薄弱点重测");
  });

  it("keeps the current route's response when an older request resolves late", async () => {
    let resolveOld!: (response: Response) => void;
    vi.stubGlobal(
      "fetch",
      vi.fn<typeof fetch>((input) =>
        String(input).endsWith("attempt-old")
          ? new Promise<Response>((resolve) => { resolveOld = resolve; })
          : Promise.resolve(okJson({
              ...attemptFixture,
              stage_attempt_id: "attempt-new",
              questions: [{ ...attemptFixture.questions[0], prompt: "新作答题目" }]
            }))
      )
    );

    const wrapper = await mountWithRouter(
      HistoricalAttemptView,
      "/learn/history/attempt?courseId=course-1&sessionId=session-1&attemptId=attempt-old"
    );
    await flushPromises();
    await wrapper.vm.$router.replace(
      "/learn/history/attempt?courseId=course-1&sessionId=session-1&attemptId=attempt-new"
    );
    await flushPromises();
    resolveOld(okJson(attemptFixture));
    await flushPromises();

    expect(wrapper.text()).toContain("新作答题目");
    expect(wrapper.text()).not.toContain("旧版题目正文");
  });

  it("keeps unfinished old-version answers read-only on replay and refresh", async () => {
    const unfinished = { ...attemptFixture, score: null, core_score: null, passed: null, completed_at: null };
    const fetchMock = vi.fn<typeof fetch>().mockImplementation(() => Promise.resolve(okJson(unfinished)));
    vi.stubGlobal("fetch", fetchMock);
    const wrapper = await mountWithRouter(
      HistoricalAttemptView,
      "/learn/history/attempt?courseId=course-1&sessionId=session-old&attemptId=attempt-old"
    );
    await flushPromises();
    expect(wrapper.text()).toContain("你的答案：A");
    expect(wrapper.text()).toContain("尚未完成");
    expect(wrapper.findAll("input, textarea, select, [contenteditable=true]")).toHaveLength(0);
    await wrapper.findAll("button").find(button => button.text() === "刷新回放")!.trigger("click");
    await flushPromises();
    expect(wrapper.text()).toContain("你的答案：A");
    expect(wrapper.findAll("input, textarea, select, [contenteditable=true]")).toHaveLength(0);
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(fetchMock.mock.calls.every(([, init]) => !init?.method || init.method === "GET")).toBe(true);
    wrapper.unmount();
  });

  it("renders object, text-form, and empty options in a historical answer sheet", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn<typeof fetch>().mockResolvedValue(okJson({
        ...attemptFixture,
        questions: [
          { ...attemptFixture.questions[0], options: { A: "共享地址空间", B: "共享程序计数器" } },
          { ...attemptFixture.questions[0], source_id: "Q-0002", prompt: "文本选项", options: "A. 可见文本 B. 另一选项" },
          { ...attemptFixture.questions[0], source_id: "Q-0003", prompt: "无选项", options: null }
        ]
      }))
    );
    const wrapper = await mountWithRouter(
      HistoricalAttemptView,
      "/learn/history/attempt?courseId=course-1&sessionId=session-1&attemptId=attempt-1"
    );
    await flushPromises();

    expect(wrapper.text()).toContain("A. 共享地址空间");
    expect(wrapper.text()).toContain("B. 共享程序计数器");
    expect(wrapper.text()).toContain("A. 可见文本");
    expect(wrapper.text()).toContain("B. 另一选项");
    expect(wrapper.findAll(".question-options")).toHaveLength(2);
  });
});
