import { flushPromises, mount } from "@vue/test-utils";
import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  ApiError,
  assembleStage,
  completeRemediation,
  createLearningSession,
  evaluateStage,
  fenceStageAssembly,
  loadQuestionAsset,
  loadRemediationPlan,
  loadStageAttempt,
  saveLearningPosition,
  submitQuestionAttempt,
  type RemediationPlan,
  type StageAttemptDetail,
  type StageEvaluation
} from "../api";
import { courseFixture, stageFixture } from "../test/fixtures";
import { bindAuthenticatedSession } from "../authSession";
import { pendingAssessments } from "../assessmentIntent";
import {
  clearRemediationRecoveryHint,
  loadRemediationRecoveryHint,
  saveRemediationRecoveryHint,
  type RemediationRecoveryHint
} from "./remediationRecovery";
import StageTestPanel from "./StageTestPanel.vue";
import type { StageTestTarget } from "./stageTest";
import scope from "../data/finalReviewScope.json";

beforeEach(() => {
  localStorage.clear();
  bindAuthenticatedSession("token", "synthetic-student");
  const tails = new Map<string, Promise<unknown>>();
  Object.defineProperty(navigator, "locks", { configurable: true, value: {
    request: <T>(key: string, callback: () => T | Promise<T>) => {
      const result = (tails.get(key) ?? Promise.resolve()).then(callback);
      tails.set(key, result.catch(() => undefined));
      return result;
    }
  } });
});

vi.mock("../api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../api")>();
  return {
    ...actual,
    assembleStage: vi.fn(),
    completeRemediation: vi.fn(),
    createLearningSession: vi.fn(),
    evaluateStage: vi.fn(),
    fenceStageAssembly: vi.fn(),
    loadQuestionAsset: vi.fn(),
    loadRemediationPlan: vi.fn(),
    loadStageAttempt: vi.fn(),
    saveLearningPosition: vi.fn(),
    submitQuestionAttempt: vi.fn()
  };
});

const attemptFixture: StageAttemptDetail = {
  stage_attempt_id: "attempt-1",
  stage_source_id: stageFixture.source_id,
  content_version_id: courseFixture.content_version_id,
  content_version_label: courseFixture.content_version_label,
  content_version_is_current: true,
  attempt_number: 1,
  question_count: 1,
  questions: [
    {
      source_id: "Q-01",
      question_type: "单选题",
      difficulty: "基础",
      prompt: "进程是什么？",
      options: { A: "正在运行的程序" },
      response: null,
      review_status: "unreviewed",
      score: null,
      correct: null,
      assets: []
    }
  ],
  score: null,
  core_score: null,
  passed: null,
  weak_knowledge_point_source_ids: [],
  completed_at: null
};

const failedAttemptFixture: StageAttemptDetail = {
  ...attemptFixture,
  questions: [
    {
      ...attemptFixture.questions[0],
      response: "B",
      review_status: "reviewed",
      score: 0,
      correct: false
    }
  ],
  score: 0,
  core_score: 0,
  passed: false,
  weak_knowledge_point_source_ids: [
    "KP-01-001",
    "KP-01-002",
    "KP-01-003"
  ],
  completed_at: "2026-08-06T08:00:00Z"
};

const failedEvaluationFixture: StageEvaluation = {
  score: 0,
  core_score: 0,
  passed: false,
  weak_knowledge_point_source_ids: [
    "KP-01-001",
    "KP-01-002",
    "KP-01-003"
  ],
  weakness_evidence: [
    {
      knowledge_point_source_id: "KP-01-001",
      weighted_average_score: 0.25,
      evidence_count: 2,
      below_weakness_line_count: 2
    },
    {
      knowledge_point_source_id: "KP-01-002",
      weighted_average_score: 0.4,
      evidence_count: 2,
      below_weakness_line_count: 1
    },
    {
      knowledge_point_source_id: "KP-01-003",
      weighted_average_score: 0.5,
      evidence_count: 1,
      below_weakness_line_count: 1
    }
  ],
  evaluation_version: "stage-eval-v2",
  retests_remaining: 2
};

const passedAttemptFixture: StageAttemptDetail = {
  ...failedAttemptFixture,
  questions: [
    {
      ...failedAttemptFixture.questions[0],
      response: "A",
      score: 1,
      correct: true
    }
  ],
  score: 1,
  core_score: 1,
  passed: true,
  weak_knowledge_point_source_ids: []
};

const passedEvaluationFixture: StageEvaluation = {
  score: 1,
  core_score: 1,
  passed: true,
  weak_knowledge_point_source_ids: [],
  weakness_evidence: [],
  evaluation_version: "stage-eval-v2",
  retests_remaining: 0
};

const remediationFixture: RemediationPlan = {
  stage_attempt_id: failedAttemptFixture.stage_attempt_id,
  stage_source_id: stageFixture.source_id,
  fallback_action: "按薄弱点逐项复习后再重测。",
  weak_knowledge_point_source_ids: [
    "KP-01-001",
    "KP-01-002",
    "KP-01-003"
  ],
  routes: [
    {
      source_id: "REM-01-001",
      knowledge_point_source_id: "KP-01-001",
      knowledge_point_name: "进程的定义",
      weakness_description: "还不能区分程序和进程。",
      steps: "先读 KP-01-001 的零基础讲解，再做一次口头比较。",
      completion_standard: "能用自己的话说出两者差异。",
      retest_strategy: "从薄弱点相关题目重新组卷。",
      evidence: {
        knowledge_point_source_id: "KP-01-001",
        weighted_average_score: 0.25,
        evidence_count: 2,
        below_weakness_line_count: 2
      }
    },
    {
      source_id: "REM-01-002",
      knowledge_point_source_id: "KP-01-002",
      knowledge_point_name: "进程的状态",
      weakness_description: "还不能判断进程何时进入等待状态。",
      steps: "先读 KP-01-002 的状态变化讲解，再画一次状态转换。",
      completion_standard: "能判断三个常见状态转换。",
      retest_strategy: "从状态转换相关题目重新组卷。",
      evidence: {
        knowledge_point_source_id: "KP-01-002",
        weighted_average_score: 0.4,
        evidence_count: 2,
        below_weakness_line_count: 1
      }
    },
    {
      source_id: "REM-01-003",
      knowledge_point_source_id: "KP-01-003",
      knowledge_point_name: "进程控制块",
      weakness_description: "还不能说明系统保存了哪些进程信息。",
      steps: "先读 KP-01-003 的进程控制块讲解，再列出三类信息。",
      completion_standard: "能说出进程控制块保存的三类信息。",
      retest_strategy: "从进程控制块相关题目重新组卷。",
      evidence: {
        knowledge_point_source_id: "KP-01-003",
        weighted_average_score: 0.5,
        evidence_count: 1,
        below_weakness_line_count: 1
      }
    }
  ],
  acknowledged: false
};

const recoveryHint: RemediationRecoveryHint = {
  version: 1,
  course: {
    courseId: courseFixture.course_id,
    courseTitle: courseFixture.course_title,
    contentVersionId: courseFixture.content_version_id
  },
  stage: {
    sourceId: stageFixture.source_id,
    stageOrder: stageFixture.stage_order,
    chapter: stageFixture.chapter,
    objective: stageFixture.objective
  },
  sessionId: "session-1",
  stageAttemptId: failedAttemptFixture.stage_attempt_id
};

function target(requestId = 1) {
  return {
    requestId,
    course: courseFixture,
    stage: stageFixture
  };
}

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((resolvePromise, rejectPromise) => {
    resolve = resolvePromise;
    reject = rejectPromise;
  });
  return { promise, resolve, reject };
}

function finalReviewTarget(requestId = 1) {
  return {
    requestId,
    course: courseFixture,
    stage: {
      ...stageFixture,
      source_id: "FINAL-REVIEW",
      stage_order: 0,
      chapter_order: null,
      chapter: "全课程期末诊断",
      objective: "用 24 道确定性评分题覆盖八章",
      question_count: 24,
      retest_opportunities: 0,
      retests_remaining: 0
    },
    mode: "final_review" as const
  };
}

function chapterPracticeTarget(requestId = 1) {
  return {
    requestId,
    course: courseFixture,
    stage: {
      ...stageFixture,
      source_id: "FINAL-REVIEW-CHAPTER-1",
      chapter: "进程管理章节刷题",
      question_count: 20,
      retest_opportunities: 0,
      retests_remaining: 0
    },
    mode: "chapter_practice" as const,
    chapterOrder: 1,
    questionCount: 20
  };
}

function exam408Target(requestId = 1) {
  return {
    requestId,
    course: {
      ...courseFixture,
      content_version_id: "wangdao-version",
      content_version_label: "wangdao-os-2026-draft-v1"
    },
    stage: {
      ...stageFixture,
      source_id: "WD408-STG-01-02",
      chapter: "计算机系统概述"
    },
    pathType: "exam_408" as const,
    coursePathBindingId: "exam-binding-a1",
    firstPointSourceId: "WD408-KP-01-005"
  };
}

const routerLinkStub = {
  props: {
    to: { type: String, required: true }
  },
  template: '<a :href="to"><slot /></a>'
};

function mountPanel(panelTarget: StageTestTarget | null) {
  return mount(StageTestPanel, {
    props: { accessToken: "token", target: panelTarget },
    global: { stubs: { RouterLink: routerLinkStub } }
  });
}

function findButtonByText(
  wrapper: ReturnType<typeof mount>,
  text: string
) {
  const button = wrapper
    .findAll("button")
    .find((candidate) => candidate.text().includes(text));
  if (!button) throw new Error(`button_not_found:${text}`);
  return button;
}

async function showFailedRemediation() {
  vi.mocked(loadStageAttempt)
    .mockResolvedValueOnce({ ...failedAttemptFixture, completed_at: null, passed: null })
    .mockResolvedValue(failedAttemptFixture);
  const wrapper = mountPanel(target());
  await flushPromises();

  await findButtonByText(wrapper, "形成阶段诊断").trigger("click");
  await flushPromises();
  return wrapper;
}

describe("StageTestPanel", () => {
  it.each(['diagnostic','chapter','stage-marker'])('blocks old school-final %s launches before creating a learning session', async kind => {
    const launch=kind==='chapter'?chapterPracticeTarget():finalReviewTarget();
    const wrapper=mountPanel({...launch,course:{...courseFixture,course_id:scope.course_id,content_version_id:scope.content_version_id},mode:kind==='stage-marker'?'stage':launch.mode});
    await flushPromises();
    expect(wrapper.text()).toContain('已核实的本校讲解与习题');
    expect(createLearningSession).not.toHaveBeenCalled();
    expect(assembleStage).not.toHaveBeenCalled();
    expect(loadStageAttempt).not.toHaveBeenCalled();
    expect(saveLearningPosition).not.toHaveBeenCalled();
    wrapper.unmount();
  });
  it.each([[401, "invalid_access_token", "登录状态已失效"], [400, "unrecognized_gateway_code", "操作暂未完成"]])("shows a Chinese explanation for action status %s", async (status, code, expected) => {
    vi.mocked(submitQuestionAttempt).mockRejectedValue(new ApiError(Number(status), String(code), {}));
    const wrapper = mountPanel(target());
    await flushPromises();
    await wrapper.get('input[name="Q-01"][value="A"]').setValue();
    await findButtonByText(wrapper, "提交本题").trigger("click");
    await flushPromises();
    expect(wrapper.get(".inline-error").text()).toContain(String(expected));
    expect(wrapper.get(".inline-error").text()).not.toContain(String(code));
    wrapper.unmount();
  });

  it("names each written answer with its own question number and prompt", async () => {
    vi.mocked(loadStageAttempt).mockResolvedValue({ ...attemptFixture, question_count: 2,
      questions: ["进程是什么？", "线程是什么？"].map((prompt, index) => ({
        ...attemptFixture.questions[0], source_id: `written-${index}`, question_type: "简答题", options: null, prompt
      }))
    });
    const wrapper = mountPanel(target());
    await flushPromises();
    const fields = wrapper.findAll("textarea");
    expect(fields).toHaveLength(2);
    const names = fields.map(field => {
      expect(field.attributes("id")).toBeTruthy();
      return (field.attributes("aria-labelledby") ?? "").split(/\s+/).filter(Boolean)
        .map(id => wrapper.get(`[id="${id}"]`).text()).join(" ");
    });
    expect(names[0]).toContain("第 1 题");
    expect(names[0]).toContain("进程是什么？");
    expect(names[1]).toContain("第 2 题");
    expect(names[1]).toContain("线程是什么？");
    expect(new Set(fields.map(field => field.attributes("id"))).size).toBe(2);
    wrapper.unmount();
  });

  it.each(["content_generation_changed", "review_qa_authorization_inactive", "exam_408_session_generation_changed"])("stops the loading state after %s invalidates the session", async (code) => {
    vi.mocked(submitQuestionAttempt).mockRejectedValue(new ApiError(409, code, {}));
    const wrapper = mountPanel(target());
    await flushPromises();
    await wrapper.get('input[name="Q-01"][value="A"]').setValue();
    await wrapper.get('.confidence-list input[type="radio"]').setValue();
    await findButtonByText(wrapper, "提交本题").trigger("click");
    await flushPromises();
    expect(wrapper.find(".inline-error").exists()).toBe(true);
    expect(wrapper.find(".attempt-panel").exists()).toBe(false);
    expect(wrapper.find("[data-stage-loading]").exists()).toBe(false);
    expect(createLearningSession).toHaveBeenCalledTimes(1);
    wrapper.unmount();
  });

  it.each(["beginner", "final"])("offers canonical true/false radios in %s tests", async (path) => {
    vi.mocked(submitQuestionAttempt).mockResolvedValue({
      id: "judgment-answer", question_source_id: "Q-01", correct: true,
      score: 1, review_status: "not_required"
    });
    vi.mocked(loadStageAttempt).mockResolvedValue({
      ...attemptFixture,
      questions: [{ ...attemptFixture.questions[0], question_type: "判断题", options: null }]
    });
    const wrapper = mountPanel(path === "final" ? finalReviewTarget() : target());
    await flushPromises();
    expect(wrapper.find("textarea").exists()).toBe(false);
    expect(wrapper.text()).toContain("正确");
    expect(wrapper.text()).toContain("错误");
    await wrapper.get('input[type="radio"][value="F"]').setValue();
    await wrapper.get('.confidence-list input[type="radio"]').setValue();
    await findButtonByText(wrapper, "提交本题").trigger("click");
    await flushPromises();
    expect(vi.mocked(submitQuestionAttempt).mock.calls.at(-1)?.[4]).toBe("F");
    wrapper.unmount();
  });

  beforeEach(() => {
    sessionStorage.clear();
    clearRemediationRecoveryHint();
    vi.mocked(createLearningSession).mockReset().mockResolvedValue({
      id: "session-1",
      course_id: courseFixture.course_id,
      content_version_id: courseFixture.content_version_id,
      stage_source_id: stageFixture.source_id,
      status: "active"
    });
    vi.mocked(assembleStage).mockReset().mockResolvedValue({
      stage_attempt_id: attemptFixture.stage_attempt_id,
      attempt_number: 1,
      blueprint_source_id: "BP-01",
      question_count: 1,
      question_source_ids: ["Q-01"],
      excluded_source_ids: []
    });
    vi.mocked(completeRemediation).mockReset().mockResolvedValue();
    vi.mocked(evaluateStage)
      .mockReset()
      .mockResolvedValue(failedEvaluationFixture);
    vi.mocked(fenceStageAssembly).mockReset().mockResolvedValue({ status: "cancelled" });
    vi.mocked(loadRemediationPlan)
      .mockReset()
      .mockResolvedValue(remediationFixture);
    vi.mocked(loadStageAttempt)
      .mockReset()
      .mockResolvedValue(attemptFixture);
    vi.mocked(saveLearningPosition).mockReset().mockResolvedValue({
      path_id: "path-408",
      event_id: "position-event-408",
      path_type: "exam_408",
      stage_source_id: "WD408-STG-01-02",
      knowledge_point_source_id: "WD408-KP-01-005",
      target_url: "/learn/points/WD408-KP-01-005?pathType=exam_408",
      algorithm_version: "learning-path-v1"
    });
    vi.mocked(submitQuestionAttempt).mockReset();
  });

  it("reuses the same session and request after an uncertain assembly response", async () => {
    vi.mocked(assembleStage).mockRejectedValueOnce(new Error("response lost"));
    const wrapper = mountPanel(target());
    await flushPromises();
    const first = vi.mocked(assembleStage).mock.calls[0];
    expect(first[4]).toEqual(expect.any(String));
    expect(wrapper.text()).toContain("恢复或开始本次测评");
    await findButtonByText(wrapper, "恢复或开始本次测评").trigger("click");
    await flushPromises();
    expect(createLearningSession).toHaveBeenCalledTimes(1);
    expect(vi.mocked(assembleStage).mock.calls[1][1]).toBe(first[1]);
    expect(vi.mocked(assembleStage).mock.calls[1][4]).toBe(first[4]);
    expect(wrapper.text()).toContain("进程是什么？");
    expect(JSON.stringify(localStorage)).not.toContain("进程是什么？");
    wrapper.unmount();
  });

  it("recovers the existing R16 attempt after a lost response without opening a second session", async () => {
    vi.stubEnv("VITE_OS_API_CONTRACT","production-r16");
    try {
      vi.mocked(assembleStage).mockRejectedValueOnce(new Error("response lost"))
        .mockRejectedValueOnce(new ApiError(409,"stage_attempt_in_progress",{stage_attempt_id:"attempt-1"}));
      const wrapper=mountPanel(target());
      await flushPromises();
      expect(pendingAssessments("synthetic-student")).toHaveLength(1);
      await findButtonByText(wrapper,"恢复或开始本次测评").trigger("click");
      await flushPromises();
      expect(createLearningSession).toHaveBeenCalledOnce();
      const [first,second]=vi.mocked(assembleStage).mock.calls;
      expect(second.slice(1,4)).toEqual(first.slice(1,4));
      expect(fenceStageAssembly).not.toHaveBeenCalled();
      expect(wrapper.text()).toContain("进程是什么？");
      wrapper.unmount();
    } finally { vi.unstubAllEnvs(); }
  });

  it("recovers a previously completed failed attempt as remediation", async () => {
    vi.mocked(assembleStage).mockRejectedValueOnce(
      new ApiError(409, "stage_request_already_assembled", { stage_attempt_id: "attempt-1" })
    );
    vi.mocked(loadStageAttempt).mockResolvedValue(failedAttemptFixture);
    const wrapper = mountPanel(target());
    await flushPromises();
    expect(wrapper.text()).toContain("针对性补弱");
    expect(wrapper.text()).toContain("进程的定义");
    expect(loadRemediationPlan).toHaveBeenCalledOnce();
    wrapper.unmount();
  });

  it("does not start a test when browser coordination is unavailable", async () => {
    Object.defineProperty(navigator, "locks", { configurable: true, value: undefined });
    const wrapper = mountPanel(target());
    await flushPromises();
    expect(createLearningSession).not.toHaveBeenCalled();
    expect(assembleStage).not.toHaveBeenCalled();
    expect(wrapper.text()).toContain("浏览器目前无法可靠保存测评恢复信息");
    expect(wrapper.text()).not.toContain("这次测评还未发起");
    expect(wrapper.text()).toContain("恢复或开始本次测评");
    wrapper.unmount();
  });

  it("fences an already-passed error so it cannot hide the student's assistant forever", async () => {
    vi.mocked(assembleStage).mockRejectedValueOnce(new ApiError(409, "stage_already_passed", {}));
    const wrapper = mountPanel(target());
    await flushPromises();
    expect(fenceStageAssembly).toHaveBeenCalledOnce();
    expect(pendingAssessments("synthetic-student")).toEqual([]);
    expect(wrapper.text()).toContain("该阶段已经通过");
    expect(wrapper.text()).not.toContain("恢复或开始本次测评");
    wrapper.unmount();
  });

  it.each(["stage_already_passed","unknown_rejection"])("R16 reconciles only definitive rejections: %s", async code => {
    vi.stubEnv("VITE_OS_API_CONTRACT","production-r16");
    try {
      vi.mocked(assembleStage).mockRejectedValueOnce(new ApiError(409,code,{}));
      const wrapper=mountPanel(target());
      await flushPromises();
      expect(assembleStage).toHaveBeenCalledOnce();
      expect(fenceStageAssembly).not.toHaveBeenCalled();
      expect(pendingAssessments("synthetic-student")).toHaveLength(code==="stage_already_passed" ? 0 : 1);
      wrapper.unmount();
    } finally { vi.unstubAllEnvs(); }
  });

  it("uses the original attempt if assembly wins the fence race", async () => {
    vi.mocked(assembleStage).mockRejectedValueOnce(new ApiError(409, "insufficient_no_repeat_pool", {}));
    vi.mocked(fenceStageAssembly).mockResolvedValueOnce({ status: "assembled", stage_attempt_id: "attempt-1" });
    const wrapper = mountPanel(target());
    await flushPromises();
    expect(wrapper.text()).toContain("进程是什么？");
    expect(pendingAssessments("synthetic-student")).toEqual([]);
    wrapper.unmount();
  });

  it("does not turn an old chapter recovery button into a new round after another tab finishes", async () => {
    vi.mocked(assembleStage).mockRejectedValueOnce(new Error("lost response"));
    const targetWithSnapshot = { ...chapterPracticeTarget(), explicitNewRound: true, startSnapshot: null };
    const oldTab = mountPanel(targetWithSnapshot);
    await flushPromises();
    const originalId = vi.mocked(assembleStage).mock.calls[0][4];
    const chapterDone = { ...failedAttemptFixture, stage_source_id: "FINAL-REVIEW-CHAPTER-1" };
    vi.mocked(loadStageAttempt)
      .mockResolvedValueOnce({ ...chapterDone, completed_at: null, passed: null })
      .mockResolvedValue(chapterDone);
    const otherTab = mountPanel(targetWithSnapshot);
    await flushPromises();
    expect(vi.mocked(assembleStage).mock.calls[1][4]).toBe(originalId);
    await findButtonByText(otherTab, "完成本章刷题").trigger("click");
    await flushPromises();
    await findButtonByText(oldTab, "恢复或开始本次测评").trigger("click");
    await flushPromises();
    expect(assembleStage).toHaveBeenCalledTimes(2);
    expect(oldTab.text()).toContain("本章刷题完成");
    oldTab.unmount(); otherTab.unmount();
  });

  it("shows immediate feedback while a final-review diagnostic is loading", async () => {
    let resolveSession!: (value: Awaited<ReturnType<typeof createLearningSession>>) => void;
    vi.mocked(createLearningSession).mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          resolveSession = resolve;
        })
    );

    const wrapper = mountPanel(finalReviewTarget(99));
    await flushPromises();

    expect(wrapper.get("[data-stage-loading]").text()).toContain(
      "正在生成全课程综合诊断"
    );

    resolveSession({
      id: "session-1",
      course_id: courseFixture.course_id,
      content_version_id: courseFixture.content_version_id,
      stage_source_id: "FINAL-REVIEW",
      status: "active"
    });
    await flushPromises();
  });

  it("moves focus and viewport to the loading panel while diagnostic session creation is pending", async () => {
    const session = deferred<Awaited<ReturnType<typeof createLearningSession>>>();
    vi.mocked(createLearningSession).mockImplementationOnce(() => session.promise);
    const wrapper = mountPanel(finalReviewTarget());
    const panel = wrapper.get<HTMLElement>("[data-stage-test-panel]");
    const scrollIntoView = vi.fn();
    const focus = vi.fn();
    panel.element.scrollIntoView = scrollIntoView;
    panel.element.focus = focus;

    await flushPromises();
    expect(wrapper.get("[data-stage-loading]").text()).toContain(
      "正在生成全课程综合诊断"
    );
    expect(scrollIntoView).toHaveBeenCalledWith({ block: "start" });
    expect(focus).toHaveBeenCalledWith({ preventScroll: true });

    session.resolve({
      id: "session-1",
      course_id: courseFixture.course_id,
      content_version_id: courseFixture.content_version_id,
      stage_source_id: "FINAL-REVIEW",
      status: "active"
    });
    await flushPromises();

    expect(scrollIntoView).toHaveBeenCalledTimes(2);
    expect(focus).toHaveBeenCalledTimes(1);
  });

  it.each(["create", "assemble", "asset"] as const)(
    "keeps the loading panel focused and exposes a %s failure",
    async (failure) => {
      const session = deferred<Awaited<ReturnType<typeof createLearningSession>>>();
      vi.mocked(createLearningSession).mockImplementationOnce(() => session.promise);
      if (failure === "asset") {
        vi.mocked(loadStageAttempt).mockResolvedValueOnce({
          ...attemptFixture,
          questions: [
            {
              ...attemptFixture.questions[0],
              assets: [
                {
                  source_id: "ASSET-1",
                  asset_type: "题面图",
                  variants: ["primary"]
                }
              ]
            }
          ]
        });
        vi.mocked(loadQuestionAsset).mockRejectedValueOnce(new Error("asset_failed"));
      }
      const wrapper = mountPanel(finalReviewTarget());
      const panel = wrapper.get<HTMLElement>("[data-stage-test-panel]");
      const scrollIntoView = vi.fn();
      const focus = vi.fn();
      panel.element.scrollIntoView = scrollIntoView;
      panel.element.focus = focus;
      await flushPromises();

      expect(scrollIntoView).toHaveBeenCalledWith({ block: "start" });
      expect(focus).toHaveBeenCalledWith({ preventScroll: true });
      if (failure === "create") {
        session.reject(new Error("create_failed"));
      } else {
        if (failure === "assemble") {
          vi.mocked(assembleStage).mockRejectedValueOnce(
            new Error("assemble_failed")
          );
        }
        session.resolve({
          id: "session-1",
          course_id: courseFixture.course_id,
          content_version_id: courseFixture.content_version_id,
          stage_source_id: "FINAL-REVIEW",
          status: "active"
        });
      }
      await flushPromises();

      expect(wrapper.find("[data-stage-test-panel]").exists()).toBe(true);
      expect(wrapper.text()).toContain(failure === "asset"
        ? "暂时无法连接服务，请稍后重试当前操作。"
        : "继续本次测评时遇到网络或服务问题");
      expect(scrollIntoView).toHaveBeenCalledTimes(1);
      expect(focus).toHaveBeenCalledTimes(1);
    }
  );

  it("realigns a recovered in-progress diagnostic after its attempt renders without refocusing", async () => {
    const session = deferred<Awaited<ReturnType<typeof createLearningSession>>>();
    vi.mocked(createLearningSession).mockImplementationOnce(() => session.promise);
    vi.mocked(assembleStage).mockRejectedValueOnce(
      new ApiError(409, "stage_attempt_in_progress", {
        stage_attempt_id: "attempt-existing"
      })
    );
    const wrapper = mountPanel(finalReviewTarget());
    const panel = wrapper.get<HTMLElement>("[data-stage-test-panel]");
    const scrollIntoView = vi.fn();
    const focus = vi.fn();
    panel.element.scrollIntoView = scrollIntoView;
    panel.element.focus = focus;
    await flushPromises();

    session.resolve({
      id: "session-1",
      course_id: courseFixture.course_id,
      content_version_id: courseFixture.content_version_id,
      stage_source_id: "FINAL-REVIEW",
      status: "active"
    });
    await flushPromises();

    expect(wrapper.find(".attempt-panel").exists()).toBe(true);
    expect(scrollIntoView).toHaveBeenCalledTimes(2);
    expect(focus).toHaveBeenCalledTimes(1);
  });

  it("keeps a slower prior stage request from overwriting the newer target", async () => {
    const firstSession = deferred<
      Awaited<ReturnType<typeof createLearningSession>>
    >();
    vi.mocked(createLearningSession)
      .mockImplementationOnce(() => firstSession.promise)
      .mockResolvedValueOnce({
        id: "session-b",
        course_id: courseFixture.course_id,
        content_version_id: courseFixture.content_version_id,
        stage_source_id: "STG-B",
        status: "active"
      });
    vi.mocked(assembleStage).mockImplementation(
      async (_token, session) => ({
        stage_attempt_id: `attempt-${session}`,
        attempt_number: 1,
        blueprint_source_id: "BP-01",
        question_count: 1,
        question_source_ids: ["Q-01"],
        excluded_source_ids: []
      })
    );
    vi.mocked(loadStageAttempt).mockImplementation(
      async (_token, session) => ({
        ...attemptFixture,
        stage_attempt_id: `attempt-${session}`,
        stage_source_id: session === "session-b" ? "STG-B" : "STG-A",
        questions: [
          {
            ...attemptFixture.questions[0],
            prompt: session === "session-b" ? "新阶段题目" : "旧阶段题目"
          }
        ]
      })
    );
    const wrapper = mountPanel(target(1));
    await flushPromises();

    await wrapper.setProps({
      target: {
        ...target(2),
        stage: {
          ...stageFixture,
          source_id: "STG-B",
          chapter: "新阶段"
        }
      }
    });
    await flushPromises();
    expect(wrapper.text()).toContain("新阶段题目");

    firstSession.resolve({
      id: "session-a",
      course_id: courseFixture.course_id,
      content_version_id: courseFixture.content_version_id,
      stage_source_id: "STG-A",
      status: "active"
    });
    await flushPromises();

    expect(wrapper.text()).toContain("新阶段题目");
    expect(wrapper.text()).not.toContain("旧阶段题目");
  });

  it("clears stale 408 work and routes back after a binding generation change", async () => {
    vi.mocked(assembleStage).mockRejectedValueOnce(
      new ApiError(409, "exam_408_session_generation_changed", {})
    );

    const wrapper = mountPanel(exam408Target(408));
    await flushPromises();

    expect(wrapper.find(".attempt-panel").exists()).toBe(false);
    expect(wrapper.get(".inline-error").text()).toContain(
      "内容批次已经更新"
    );
    expect(
      wrapper.get(
        `a[href="/learn/408?courseId=${courseFixture.course_id}"]`
      ).text()
    ).toContain("回到当前 408 路径");
  });

  it("ignores a submitted answer that completes after the target changes", async () => {
    const pendingSubmission = deferred<
      Awaited<ReturnType<typeof submitQuestionAttempt>>
    >();
    const pendingSecondSession = deferred<
      Awaited<ReturnType<typeof createLearningSession>>
    >();
    vi.mocked(submitQuestionAttempt).mockImplementationOnce(
      () => pendingSubmission.promise
    );
    vi.mocked(createLearningSession)
      .mockResolvedValueOnce({
        id: "session-a",
        course_id: courseFixture.course_id,
        content_version_id: courseFixture.content_version_id,
        stage_source_id: "STG-A",
        status: "active"
      })
      .mockImplementationOnce(() => pendingSecondSession.promise);

    const wrapper = mountPanel(target(1));
    await flushPromises();
    await wrapper.get('input[name="Q-01"][value="A"]').setValue();
    await wrapper
      .get('input[name="confidence-Q-01"][value="0.8"]')
      .setValue();
    await findButtonByText(wrapper, "提交本题").trigger("click");
    await flushPromises();

    await wrapper.setProps({
      target: {
        ...target(2),
        stage: { ...stageFixture, source_id: "STG-B", chapter: "新阶段" }
      }
    });
    await flushPromises();
    expect(wrapper.find("[data-stage-loading]").exists()).toBe(true);

    pendingSubmission.resolve({
      id: "answer-a",
      question_source_id: "Q-01",
      correct: true,
      score: 1,
      review_status: "not_required"
    });
    await flushPromises();

    expect(wrapper.find("[data-stage-loading]").exists()).toBe(true);
    expect(wrapper.text()).not.toContain("答案已记录");
    expect(wrapper.text()).not.toContain("Cannot read properties");

    pendingSecondSession.resolve({
      id: "session-b",
      course_id: courseFixture.course_id,
      content_version_id: courseFixture.content_version_id,
      stage_source_id: "STG-B",
      status: "active"
    });
    await flushPromises();
    expect(wrapper.text()).toContain("进程是什么？");
    expect(wrapper.text()).not.toContain("答案已记录");
  });

  it("keeps internal stage identifiers out of student-visible copy", async () => {
    const wrapper = mountPanel(target());
    await flushPromises();

    expect(wrapper.text()).toContain("第 1 阶段");
    expect(wrapper.text()).not.toContain(stageFixture.source_id);
  });

  it("labels a replayed old-version attempt without pretending it is current", async () => {
    vi.mocked(loadStageAttempt).mockResolvedValue({
      ...attemptFixture,
      content_version_id: "content-version-v1-9",
      content_version_label: "v1.9",
      content_version_is_current: false
    });

    const wrapper = mountPanel(target());
    await flushPromises();

    expect(wrapper.text()).toContain("课程已更新");
    expect(wrapper.text()).toContain("本次作答仍使用 v1.9");
  });

  it("does not start a test without an explicit target", async () => {
    mountPanel(null);
    await flushPromises();

    expect(createLearningSession).not.toHaveBeenCalled();
    expect(assembleStage).not.toHaveBeenCalled();
    expect(submitQuestionAttempt).not.toHaveBeenCalled();
    expect(evaluateStage).not.toHaveBeenCalled();
    expect(completeRemediation).not.toHaveBeenCalled();
  });

  it("starts one existing test flow for one explicit target", async () => {
    const wrapper = mountPanel(null);

    await wrapper.setProps({ target: target() });
    await flushPromises();

    expect(createLearningSession).toHaveBeenCalledOnce();
    expect(assembleStage).toHaveBeenCalledOnce();
    expect(loadStageAttempt).toHaveBeenCalledOnce();
    expect(wrapper.text()).toContain("进程是什么？");
  });

  it("creates a Wangdao learning path before assembling an exam-408 stage", async () => {
    mountPanel(exam408Target());
    await flushPromises();

    expect(saveLearningPosition).toHaveBeenCalledWith(
      "token",
      expect.objectContaining({
        course_id: courseFixture.course_id,
        content_version_id: "wangdao-version",
        path_type: "exam_408",
        course_path_binding_id: "exam-binding-a1",
        stage_source_id: "WD408-STG-01-02",
        knowledge_point_source_id: "WD408-KP-01-005",
        client_event_id: expect.stringMatching(/^web:exam-408-test:/)
      })
    );
    expect(createLearningSession).toHaveBeenCalledWith(
      "token",
      expect.objectContaining({ content_version_id: "wangdao-version" }),
      expect.objectContaining({ source_id: "WD408-STG-01-02" }),
      "path-408"
    );
    expect(assembleStage).toHaveBeenCalledWith(
      "token",
      "session-1",
      "WD408-STG-01-02",
      undefined,
      expect.any(String)
    );
  });

  it("does not fetch or reveal supplemental answer images before submission", async () => {
    vi.mocked(loadQuestionAsset).mockReset().mockResolvedValue({
      blob: new Blob(["image"], { type: "image/png" }),
      contentType: "image/png"
    });
    vi.mocked(loadStageAttempt).mockResolvedValueOnce({
      ...attemptFixture,
      questions: [
        {
          ...attemptFixture.questions[0],
          assets: [
            {
              source_id: "WD408-ASSET-Q-01-037-01",
              asset_type: "王道题面图表",
              variants: ["primary"]
            },
            {
              source_id: "WD408-ASSET-Q-01-037-02",
              asset_type: "王道解析图表",
              variants: ["primary"]
            }
          ]
        }
      ]
    });

    const wrapper = mountPanel(target());
    await flushPromises();

    expect(loadQuestionAsset).toHaveBeenCalledTimes(1);
    expect(loadQuestionAsset).toHaveBeenCalledWith(
      "token",
      "session-1",
      "attempt-1",
      "Q-01",
      "WD408-ASSET-Q-01-037-01",
      "primary"
    );
    expect(
      vi.mocked(loadQuestionAsset).mock.calls.some(
        (call) => call[4] === "WD408-ASSET-Q-01-037-02"
      )
    ).toBe(false);
    expect(wrapper.findAll(".question-assets figure")).toHaveLength(1);
    const fullSizeLink = wrapper.get("[data-question-asset-link]");
    expect(fullSizeLink.attributes("href")).toMatch(/^blob:/);
    expect(fullSizeLink.attributes("target")).toBe("_blank");
    expect(fullSizeLink.attributes("rel")).toContain("noopener");
    expect(fullSizeLink.get("img").attributes("alt")).toBe(
      "第 1 题的王道题面图表"
    );
  });

  it("submits an answer without a confidence choice", async () => {
    vi.mocked(submitQuestionAttempt).mockResolvedValue({
      id: "attempt-answer-1",
      question_source_id: "Q-01",
      correct: true,
      score: 1,
      review_status: "not_required"
    });
    const wrapper = mountPanel(target());
    await flushPromises();

    await wrapper.get('input[name="Q-01"][value="A"]').setValue();
    await findButtonByText(wrapper, "提交本题").trigger("click");
    await flushPromises();

    expect(submitQuestionAttempt).toHaveBeenCalledWith(
      "token",
      "session-1",
      "attempt-1",
      "Q-01",
      "A",
      expect.stringMatching(/^web:answer:/),
      undefined
    );
  });

  it("reuses a lost-response event key and recovers a committed answer on conflict", async () => {
    vi.mocked(loadStageAttempt)
      .mockResolvedValueOnce(attemptFixture)
      .mockResolvedValueOnce({
        ...attemptFixture,
        questions: [{ ...attemptFixture.questions[0], response: "A" }]
      });
    vi.mocked(submitQuestionAttempt)
      .mockRejectedValueOnce(new Error("response_lost"))
      .mockRejectedValueOnce(new ApiError(409, "question_already_attempted", {}));
    const wrapper = mountPanel(target());
    await flushPromises();
    await wrapper.get('input[name="Q-01"][value="A"]').setValue();

    await findButtonByText(wrapper, "提交本题").trigger("click");
    await flushPromises();
    await findButtonByText(wrapper, "提交本题").trigger("click");
    await flushPromises();

    const calls = vi.mocked(submitQuestionAttempt).mock.calls;
    expect(calls).toHaveLength(2);
    expect(calls[0]?.[5]).toBe(calls[1]?.[5]);
    expect(wrapper.text()).toContain("已恢复先前提交的答案");
  });

  it("restores an unsubmitted draft after reopening the same attempt", async () => {
    const first = mountPanel(target());
    await flushPromises();
    await first.get('input[name="Q-01"][value="A"]').setValue();
    await flushPromises();
    expect(sessionStorage.getItem("os-agent:practice-draft:session-1:attempt-1"))
      .toContain('"Q-01":"A"');
    first.unmount();

    const reopened = mountPanel(target());
    await flushPromises();
    expect((reopened.get('input[name="Q-01"][value="A"]').element as HTMLInputElement).checked)
      .toBe(true);
    expect(submitQuestionAttempt).not.toHaveBeenCalled();
    reopened.unmount();
  });

  it("shows the server-released answer and explanation only for a submitted question", async () => {
    const wrapper = mountPanel(target());
    await flushPromises();
    expect(wrapper.text()).not.toContain("参考答案");

    vi.mocked(loadStageAttempt).mockResolvedValueOnce({
      ...failedAttemptFixture,
      questions: [{
        ...failedAttemptFixture.questions[0],
        standard_answer: "A",
        explanation: "先找出进程正在执行的状态，再排除程序文件本身。"
      }]
    });
    vi.mocked(submitQuestionAttempt).mockResolvedValue({
      id: "answer-1",
      question_source_id: "Q-01",
      correct: false,
      score: 0,
      review_status: "not_required"
    });
    await wrapper.get('input[name="Q-01"][value="A"]').setValue();
    await findButtonByText(wrapper, "提交本题").trigger("click");
    await flushPromises();

    expect(wrapper.text()).toContain("参考答案：A");
    expect(wrapper.text()).toContain("先找出进程正在执行的状态");
  });

  it("finishes a full-course diagnostic without entering stage remediation", async () => {
    vi.mocked(loadStageAttempt)
      .mockResolvedValueOnce({ ...failedAttemptFixture, completed_at: null, passed: null })
      .mockResolvedValue(failedAttemptFixture);
    const wrapper = mountPanel(finalReviewTarget());
    await flushPromises();

    expect(wrapper.text()).toContain("全课程期末诊断");
    await findButtonByText(wrapper, "形成期末诊断").trigger("click");
    await flushPromises();

    expect(loadRemediationPlan).not.toHaveBeenCalled();
    expect(wrapper.text()).toContain("综合诊断完成");
    expect(wrapper.text()).toContain("查看期末复习计划");
  });

  it("uses chapter-practice-specific loading, pending-review, completion, and return copy", async () => {
    const session = deferred<Awaited<ReturnType<typeof createLearningSession>>>();
    vi.mocked(createLearningSession).mockImplementationOnce(() => session.promise);
    vi.mocked(loadStageAttempt).mockResolvedValue({
      ...failedAttemptFixture,
      questions: [
        {
          ...failedAttemptFixture.questions[0],
          review_status: "pending_teacher",
          score: null,
          correct: null
        }
      ],
      score: null,
      core_score: null,
      passed: null,
      completed_at: null
    });
    const wrapper = mountPanel(chapterPracticeTarget());
    await flushPromises();

    expect(wrapper.get("[data-stage-loading]").text()).toContain("正在生成章节刷题");
    session.resolve({
      id: "session-1",
      course_id: courseFixture.course_id,
      content_version_id: courseFixture.content_version_id,
      stage_source_id: "FINAL-REVIEW-CHAPTER-1",
      status: "active"
    });
    await flushPromises();

    expect(wrapper.text()).toContain("章节刷题");
    expect(wrapper.text()).toContain("完成本章刷题");
    expect(wrapper.text()).not.toContain("形成期末诊断");
    expect(wrapper.text()).toContain("本章刷题正在等待教师复核");
    expect(findButtonByText(wrapper, "完成本章刷题").attributes("disabled"))
      .toBeDefined();

    vi.mocked(loadStageAttempt)
      .mockResolvedValueOnce({ ...failedAttemptFixture, completed_at: null, passed: null })
      .mockResolvedValue(failedAttemptFixture);
    await wrapper.setProps({ target: chapterPracticeTarget(2) });
    await flushPromises();

    await findButtonByText(wrapper, "完成本章刷题").trigger("click");
    await flushPromises();

    expect(loadRemediationPlan).not.toHaveBeenCalled();
    expect(wrapper.text()).toContain("本章刷题完成");
    expect(wrapper.text()).toContain("返回期末复习");
    expect(wrapper.text()).toContain("已识别 3 个薄弱知识点");
    expect(wrapper.text()).not.toContain("补弱建议如下");
  });

  it("shows the exact V3 assembly facts returned by the backend", async () => {
    vi.mocked(assembleStage).mockResolvedValueOnce({
      stage_attempt_id: "attempt-1",
      attempt_number: 1,
      blueprint_source_id: "FINAL-REVIEW-CHAPTER-V3",
      question_count: 24,
      question_source_ids: ["Q-01"],
      excluded_source_ids: [],
      type_group_counts: { objective: 16, expression: 5, integrated: 3 },
      standardized_type_counts: { single_choice: 12, short_answer: 12 },
      review_band_counts: { foundation: 8, core: 8, challenge: 8 },
      estimated_minutes: 50,
      composition_digest: "a".repeat(64),
      candidate_pool_identity: {
        content_version_id: courseFixture.content_version_id,
        blueprint_source_id: "FINAL-REVIEW-CHAPTER-V3",
        candidate_pool_sha256: "b".repeat(64)
      }
    });
    vi.mocked(loadStageAttempt).mockResolvedValueOnce({
      ...attemptFixture,
      question_count: 24,
      blueprint_source_id: "FINAL-REVIEW-V3"
    });

    const wrapper = mountPanel(finalReviewTarget());
    await flushPromises();

    const facts = wrapper.get("[data-final-review-assembly]");
    expect(facts.text()).toContain("24 题");
    expect(facts.text()).toContain("约 50 分钟");
    expect(facts.text()).toContain("客观题 16");
    expect(facts.text()).toContain("表达题 5");
    expect(facts.text()).toContain("综合题 3");
    expect(facts.attributes("data-composition-digest")).toBe("a".repeat(64));
    expect(wrapper.text()).not.toContain("基础");
  });

  it("clears stale final-review questions and actions when the composition digest conflicts", async () => {
    vi.mocked(loadStageAttempt)
      .mockResolvedValueOnce({ ...failedAttemptFixture, completed_at: null, passed: null })
      .mockResolvedValue(failedAttemptFixture);
    vi.mocked(evaluateStage).mockRejectedValueOnce(
      new ApiError(409, "final_review_diagnostic_snapshot_invalid", {})
    );
    const wrapper = mountPanel(finalReviewTarget());
    await flushPromises();

    await findButtonByText(wrapper, "形成期末诊断").trigger("click");
    await flushPromises();

    expect(wrapper.text()).toContain("本卷校验已变化");
    expect(wrapper.find(".attempt-panel").exists()).toBe(false);
    expect(wrapper.findAll("button").map((button) => button.text())).not.toContain(
      "形成期末诊断"
    );
    expect(wrapper.emitted("overviewChanged")).toHaveLength(1);
  });

  it("recovers an awaiting-review diagnostic attempt after remount without inventing assembly facts", async () => {
    const pendingAttempt: StageAttemptDetail = {
      ...failedAttemptFixture,
      stage_source_id: "FINAL-REVIEW",
      questions: [
        {
          ...failedAttemptFixture.questions[0],
          response: "已提交的答案",
          review_status: "pending_teacher",
          score: null,
          correct: null
        }
      ],
      score: null,
      core_score: null,
      passed: null,
      completed_at: null
    };
    vi.mocked(assembleStage).mockRejectedValue(
      new ApiError(409, "stage_attempt_in_progress", {
        stage_attempt_id: "attempt-awaiting"
      })
    );
    vi.mocked(loadStageAttempt).mockResolvedValue(pendingAttempt);

    const first = mountPanel(finalReviewTarget());
    await flushPromises();
    expect(first.find(".attempt-panel").exists()).toBe(true);
    expect(first.text()).toContain("已提交的答案");
    expect(first.text()).toContain("等待教师复核");
    expect(first.find("[data-final-review-assembly]").exists()).toBe(false);
    first.unmount();

    const reloaded = mountPanel(finalReviewTarget(2));
    await flushPromises();
    expect(reloaded.find(".attempt-panel").exists()).toBe(true);
    expect(reloaded.text()).toContain("已提交的答案");
    expect(findButtonByText(reloaded, "形成期末诊断").attributes("disabled"))
      .toBeDefined();
  });

  it("treats a teacher-completed diagnostic race as a human-readable landing refresh", async () => {
    const wrapper = mountPanel(target());
    await flushPromises();
    vi.mocked(assembleStage).mockRejectedValueOnce(
      new ApiError(409, "final_review_diagnosis_already_completed", {})
    );

    await wrapper.setProps({ target: finalReviewTarget(2) });
    await flushPromises();

    expect(wrapper.text()).toContain("教师复核已完成");
    expect(wrapper.text()).not.toContain("final_review_diagnosis_already_completed");
    expect(wrapper.find(".attempt-panel").exists()).toBe(false);
    expect(wrapper.emitted("overviewChanged")).toHaveLength(1);
  });

  it.each(["stage_attempt_in_progress", "stage_request_already_assembled"])(
    "loads the existing attempt when assembly reports %s", async (code) => {
    vi.mocked(assembleStage).mockRejectedValueOnce(
      new ApiError(409, code, {
        stage_attempt_id: "attempt-existing"
      })
    );

    const wrapper = mountPanel(target());
    await flushPromises();

    expect(loadStageAttempt).toHaveBeenCalledWith(
      "token",
      "session-1",
      "attempt-existing"
    );
    expect(wrapper.text()).toContain("进程是什么？");
    }
  );

  it("keeps evaluation disabled while a response awaits teacher review", async () => {
    vi.mocked(loadStageAttempt).mockResolvedValueOnce({
      ...attemptFixture,
      questions: [
        {
          ...attemptFixture.questions[0],
          response: "正在运行的程序",
          review_status: "pending_teacher"
        }
      ]
    });

    const wrapper = mountPanel(target());
    await flushPromises();

    expect(wrapper.text()).toContain("有题目等待教师复核");
    expect(findButtonByText(wrapper, "形成阶段诊断").attributes("disabled"))
      .toBeDefined();
  });

  it("shows an actionable weak-point route without opening retest", async () => {
    const wrapper = await showFailedRemediation();

    expect(wrapper.text()).toContain("还可重测 2 次");
    expect(wrapper.findAll(".remediation-route")).toHaveLength(3);
    expect(wrapper.text()).toContain("优先补学 1");
    expect(wrapper.text()).toContain("优先补学 2");
    expect(wrapper.text()).toContain("优先补学 3");
    expect(wrapper.text()).toContain(
      "依据：本次相关题 2 道，其中 2 道需要补强，平均得分 25%。"
    );
    expect(wrapper.text()).toContain("进程的定义");
    expect(wrapper.text()).toContain("还不能区分程序和进程");
    expect(wrapper.text()).toContain("先读“进程的定义”的零基础讲解");
    expect(wrapper.text()).toContain("能用自己的话说出两者差异");
    expect(wrapper.text()).toContain("从薄弱点相关题目重新组卷");
    const remediationLink = wrapper
      .get("[data-action='learn-remediation-point']")
      .attributes("href");
    expect(remediationLink).toContain(
      "/learn/points/KP-01-001?courseId=course-1&stageId=STG-01-1&from=remediation"
    );
    const returnTo = new URL(remediationLink ?? "", "https://example.test").searchParams.get("returnTo");
    expect(returnTo).toContain("/learn/practice/STG-01-1?");
    expect(wrapper.text()).toContain("去补学这个知识点");
    expect(wrapper.text()).not.toContain("KP-01-001");
    expect(wrapper.text()).not.toContain("开始薄弱点重测");
    expect(loadRemediationRecoveryHint()).toEqual(recoveryHint);
    expect(wrapper.find("#remediation-panel").exists()).toBe(true);
    expect(wrapper.text()).not.toContain("形成阶段诊断");
    expect(wrapper.emitted("overviewChanged")).toHaveLength(1);
  });

  it("keeps a legacy remediation route readable without invented evidence", async () => {
    vi.mocked(evaluateStage).mockResolvedValueOnce({
      ...failedEvaluationFixture,
      weak_knowledge_point_source_ids: ["KP-01-001"],
      weakness_evidence: [],
      evaluation_version: "stage-eval-v1"
    });
    vi.mocked(loadRemediationPlan).mockResolvedValueOnce({
      ...remediationFixture,
      weak_knowledge_point_source_ids: ["KP-01-001"],
      routes: [{ ...remediationFixture.routes[0], evidence: null }]
    });

    const wrapper = await showFailedRemediation();

    expect(wrapper.text()).toContain("进程的定义");
    expect(wrapper.text()).toContain("去补学这个知识点");
    expect(wrapper.find(".diagnosis-evidence").exists()).toBe(false);
    expect(wrapper.text()).not.toContain("依据：本次相关题");
  });

  it("keeps the submitted answer but closes actions after the stage passes", async () => {
    vi.mocked(loadStageAttempt)
      .mockResolvedValueOnce({ ...passedAttemptFixture, completed_at: null, passed: null })
      .mockResolvedValue(passedAttemptFixture);
    vi.mocked(evaluateStage).mockResolvedValueOnce(passedEvaluationFixture);
    const wrapper = mountPanel(target());
    await flushPromises();

    await findButtonByText(wrapper, "形成阶段诊断").trigger("click");
    await flushPromises();

    expect(wrapper.text()).toContain("阶段通过");
    expect(wrapper.text()).toContain("我的答案");
    expect(wrapper.text()).toContain("返回学习路线");
    expect(wrapper.text()).not.toContain("形成阶段诊断");
    expect(wrapper.text()).not.toContain("我已完成这些补学");
    expect(loadRemediationPlan).not.toHaveBeenCalled();
  });

  it("keeps learning links but removes confirmation after retries are exhausted", async () => {
    vi.mocked(evaluateStage).mockResolvedValueOnce({
      ...failedEvaluationFixture,
      retests_remaining: 0
    });
    const wrapper = await showFailedRemediation();

    expect(wrapper.text()).toContain("重测机会已用完");
    expect(wrapper.text()).toContain("去补学这个知识点");
    expect(wrapper.text()).toContain("返回学习路线");
    expect(wrapper.text()).not.toContain("我已完成这些补学");
    expect(wrapper.text()).not.toContain("开始薄弱点重测");
    expect(loadRemediationRecoveryHint()).toBeNull();

    await findButtonByText(wrapper, "返回学习路线").trigger("click");
    await flushPromises();

    expect(wrapper.emitted("closed")).toHaveLength(1);
    expect(wrapper.text()).not.toContain("进程是什么？");
  });

  it("opens retest only after the backend reread confirms acknowledgement", async () => {
    vi.mocked(loadRemediationPlan)
      .mockResolvedValueOnce(remediationFixture)
      .mockResolvedValueOnce({ ...remediationFixture, acknowledged: true });
    const wrapper = await showFailedRemediation();

    await findButtonByText(wrapper, "我已完成这些补学").trigger("click");
    await flushPromises();

    expect(completeRemediation).toHaveBeenCalledOnce();
    expect(loadRemediationPlan).toHaveBeenCalledTimes(2);
    expect(wrapper.text()).toContain(
      "已记录你的补学确认。是否掌握要看重测结果。"
    );
    expect(wrapper.text()).toContain("开始薄弱点重测");
  });

  it("does not trust a successful completion POST until the reread is true", async () => {
    vi.mocked(loadRemediationPlan)
      .mockResolvedValueOnce(remediationFixture)
      .mockResolvedValueOnce(remediationFixture);
    const wrapper = await showFailedRemediation();

    await findButtonByText(wrapper, "我已完成这些补学").trigger("click");
    await flushPromises();

    expect(wrapper.text()).toContain("我已完成这些补学");
    expect(wrapper.text()).not.toContain("开始薄弱点重测");
  });

  it("keeps the last trusted plan when acknowledgement reread fails", async () => {
    vi.mocked(loadRemediationPlan)
      .mockResolvedValueOnce(remediationFixture)
      .mockRejectedValueOnce(new Error("reread unavailable"));
    const wrapper = await showFailedRemediation();

    await findButtonByText(wrapper, "我已完成这些补学").trigger("click");
    await flushPromises();

    expect(completeRemediation).toHaveBeenCalledOnce();
    expect(wrapper.text()).toContain("进程的定义");
    expect(wrapper.text()).toContain("暂时无法连接服务，请稍后重试当前操作。");
    expect(wrapper.text()).not.toContain("开始薄弱点重测");
  });

  it("keeps the last trusted remediation plan when acknowledgement fails", async () => {
    vi.mocked(completeRemediation).mockRejectedValueOnce(
      new Error("completion unavailable")
    );
    const wrapper = await showFailedRemediation();

    await findButtonByText(wrapper, "我已完成这些补学").trigger("click");
    await flushPromises();

    expect(wrapper.text()).toContain("进程的定义");
    expect(wrapper.text()).toContain("暂时无法连接服务，请稍后重试当前操作。");
    expect(wrapper.text()).not.toContain("开始薄弱点重测");
  });

  it("recovers the failed attempt reported by remediation completion gate", async () => {
    vi.mocked(assembleStage).mockRejectedValueOnce(
      new ApiError(409, "remediation_completion_required", {
        stage_attempt_id: "attempt-existing-failed"
      })
    );
    vi.mocked(loadStageAttempt).mockResolvedValueOnce({
      ...failedAttemptFixture,
      stage_attempt_id: "attempt-existing-failed"
    });

    const wrapper = mountPanel(target());
    await flushPromises();

    expect(createLearningSession).toHaveBeenCalledOnce();
    expect(assembleStage).toHaveBeenCalledOnce();
    expect(loadStageAttempt).toHaveBeenCalledWith(
      "token",
      "session-1",
      "attempt-existing-failed"
    );
    expect(evaluateStage).toHaveBeenCalledWith(
      "token",
      "session-1",
      "attempt-existing-failed"
    );
    expect(loadRemediationPlan).toHaveBeenCalledWith(
      "token",
      "session-1",
      "attempt-existing-failed"
    );
    expect(wrapper.text()).toContain("进程的定义");
  });

  it("shows an explicit refresh recovery action without automatic requests", async () => {
    saveRemediationRecoveryHint(recoveryHint);
    vi.mocked(loadStageAttempt).mockResolvedValue(failedAttemptFixture);

    const wrapper = mountPanel(null);
    await flushPromises();

    expect(wrapper.text()).toContain("上次补弱尚未结束");
    expect(wrapper.text()).toContain("继续上次补弱");
    expect(createLearningSession).not.toHaveBeenCalled();
    expect(assembleStage).not.toHaveBeenCalled();
    expect(loadStageAttempt).not.toHaveBeenCalled();
    expect(evaluateStage).not.toHaveBeenCalled();
    expect(loadRemediationPlan).not.toHaveBeenCalled();

    await findButtonByText(wrapper, "继续上次补弱").trigger("click");
    await flushPromises();

    expect(createLearningSession).not.toHaveBeenCalled();
    expect(assembleStage).not.toHaveBeenCalled();
    expect(loadStageAttempt).toHaveBeenCalledWith(
      "token",
      "session-1",
      "attempt-1"
    );
    expect(evaluateStage).toHaveBeenCalledOnce();
    expect(loadRemediationPlan).toHaveBeenCalledOnce();
    expect(wrapper.text()).toContain("进程的定义");
  });

  it("keeps the refresh recovery action when restoration fails", async () => {
    saveRemediationRecoveryHint(recoveryHint);
    vi.mocked(loadStageAttempt).mockRejectedValueOnce(
      new Error("restore unavailable")
    );
    const wrapper = mountPanel(null);
    await flushPromises();

    await findButtonByText(wrapper, "继续上次补弱").trigger("click");
    await flushPromises();

    expect(wrapper.text()).toContain("暂时无法连接服务，请稍后重试当前操作。");
    expect(wrapper.text()).toContain("继续上次补弱");
    expect(loadRemediationRecoveryHint()).toEqual(recoveryHint);
  });

  it("preserves the confirmed plan when retest assembly fails", async () => {
    vi.mocked(loadRemediationPlan)
      .mockResolvedValueOnce(remediationFixture)
      .mockResolvedValueOnce({ ...remediationFixture, acknowledged: true });
    const wrapper = await showFailedRemediation();
    await findButtonByText(wrapper, "我已完成这些补学").trigger("click");
    await flushPromises();
    vi.mocked(assembleStage).mockRejectedValueOnce(
      new Error("retest unavailable")
    );

    await findButtonByText(wrapper, "开始薄弱点重测").trigger("click");
    await flushPromises();

    expect(wrapper.text()).toContain("进程的定义");
    expect(wrapper.text()).toContain("继续本次测评时遇到网络或服务问题");
    expect(wrapper.text()).toContain("还可重测 2 次");
    expect(wrapper.text()).not.toContain("重测机会已用完");
    expect(wrapper.text()).toContain("开始薄弱点重测");
    expect(loadRemediationRecoveryHint()).toEqual(recoveryHint);
  });

  it("keeps the confirmed plan when retest cannot cover every weak point", async () => {
    vi.mocked(loadRemediationPlan)
      .mockResolvedValueOnce(remediationFixture)
      .mockResolvedValueOnce({ ...remediationFixture, acknowledged: true });
    const wrapper = await showFailedRemediation();
    await findButtonByText(wrapper, "我已完成这些补学").trigger("click");
    await flushPromises();
    vi.mocked(assembleStage).mockRejectedValueOnce(
      new ApiError(409, "retest_weak_point_coverage_missing", {
        missing_knowledge_point_source_ids: ["KP-01-001"]
      })
    );

    await findButtonByText(wrapper, "开始薄弱点重测").trigger("click");
    await flushPromises();

    expect(wrapper.text()).toContain("本次组卷未能覆盖全部薄弱点");
    expect(wrapper.text()).toContain("进程的定义");
    expect(wrapper.text()).toContain("还可重测 2 次");
    expect(wrapper.text()).not.toContain("重测机会已用完");
    expect(loadRemediationRecoveryHint()).toEqual(recoveryHint);
  });

  it("uses the backend exhausted error as an authoritative terminal result", async () => {
    vi.mocked(loadRemediationPlan)
      .mockResolvedValueOnce(remediationFixture)
      .mockResolvedValueOnce({ ...remediationFixture, acknowledged: true });
    const wrapper = await showFailedRemediation();
    await findButtonByText(wrapper, "我已完成这些补学").trigger("click");
    await flushPromises();
    vi.mocked(assembleStage).mockRejectedValueOnce(
      new ApiError(409, "stage_retest_opportunities_exhausted", {
        maximum_attempts: 3
      })
    );

    await findButtonByText(wrapper, "开始薄弱点重测").trigger("click");
    await flushPromises();

    expect(wrapper.text()).toContain("重测机会已用完");
    expect(wrapper.text()).toContain("进程的定义");
    expect(wrapper.text()).not.toContain("开始薄弱点重测");
    expect(loadRemediationRecoveryHint()).toBeNull();
    expect(wrapper.emitted("overviewChanged")?.length).toBeGreaterThanOrEqual(2);
  });

  it("clears the old hint only after retest assembly succeeds", async () => {
    vi.mocked(loadRemediationPlan)
      .mockResolvedValueOnce(remediationFixture)
      .mockResolvedValueOnce({ ...remediationFixture, acknowledged: true });
    const wrapper = await showFailedRemediation();
    await findButtonByText(wrapper, "我已完成这些补学").trigger("click");
    await flushPromises();
    vi.mocked(assembleStage).mockResolvedValueOnce({
      stage_attempt_id: "attempt-2",
      attempt_number: 2,
      blueprint_source_id: "BP-01",
      question_count: 1,
      question_source_ids: ["Q-02"],
      excluded_source_ids: ["Q-01"]
    });
    vi.mocked(loadStageAttempt).mockResolvedValueOnce({
      ...attemptFixture,
      stage_attempt_id: "attempt-2",
      attempt_number: 2,
      questions: [
        {
          ...attemptFixture.questions[0],
          source_id: "Q-02",
          prompt: "线程是什么？"
        }
      ]
    });

    await findButtonByText(wrapper, "开始薄弱点重测").trigger("click");
    await flushPromises();

    expect(wrapper.text()).toContain("线程是什么？");
    expect(wrapper.text()).not.toContain("针对性补弱");
    expect(loadRemediationRecoveryHint()).toBeNull();
  });

  it("clears confidence from a repeated question before the remediation retest", async () => {
    vi.mocked(submitQuestionAttempt).mockResolvedValueOnce({
      id: "attempt-answer-1",
      question_source_id: "Q-01",
      correct: false,
      score: 0,
      review_status: "not_required"
    });
    vi.mocked(loadStageAttempt)
      .mockResolvedValueOnce(attemptFixture)
      .mockResolvedValueOnce(failedAttemptFixture)
      .mockResolvedValueOnce(failedAttemptFixture)
      .mockResolvedValueOnce({
        ...attemptFixture,
        stage_attempt_id: "attempt-2",
        attempt_number: 2
      });
    vi.mocked(loadRemediationPlan)
      .mockResolvedValueOnce(remediationFixture)
      .mockResolvedValueOnce({ ...remediationFixture, acknowledged: true });
    vi.mocked(assembleStage)
      .mockResolvedValueOnce({
        stage_attempt_id: "attempt-1",
        attempt_number: 1,
        blueprint_source_id: "BP-01",
        question_count: 1,
        question_source_ids: ["Q-01"],
        excluded_source_ids: []
      })
      .mockResolvedValueOnce({
        stage_attempt_id: "attempt-2",
        attempt_number: 2,
        blueprint_source_id: "BP-01",
        question_count: 1,
        question_source_ids: ["Q-01"],
        excluded_source_ids: []
      });
    const wrapper = mountPanel(target());
    await flushPromises();

    await wrapper.get('input[name="Q-01"][value="A"]').setValue();
    await wrapper
      .get('input[name="confidence-Q-01"][value="0.8"]')
      .setValue();
    await findButtonByText(wrapper, "提交本题").trigger("click");
    await flushPromises();
    await findButtonByText(wrapper, "形成阶段诊断").trigger("click");
    await flushPromises();
    await findButtonByText(wrapper, "我已完成这些补学").trigger("click");
    await flushPromises();
    await findButtonByText(wrapper, "开始薄弱点重测").trigger("click");
    await flushPromises();

    expect(
      wrapper.get<HTMLInputElement>(
        'input[name="confidence-Q-01"][value="0.8"]'
      ).element.checked
    ).toBe(false);
  });
});

describe("StageTestPanel with production text-form options", () => {
  it("renders radio options parsed from 'A. .. B. ..' strings", async () => {
    vi.mocked(loadStageAttempt).mockResolvedValue({
      ...attemptFixture,
      questions: [
        {
          ...attemptFixture.questions[0],
          question_type: "选择题",
          prompt: "计算机系统的组成包括？",
          options: "A. CPU B. 内存 C. 外存 D. 源程序"
        }
      ]
    });
    const wrapper = mountPanel(target());
    await flushPromises();

    const radios = wrapper.findAll(".option-list input[type='radio']");
    expect(radios.length).toBe(4);
    expect(radios.map((r) => r.attributes("value"))).toEqual([
      "A",
      "B",
      "C",
      "D"
    ]);
    const listText = wrapper.get(".option-list").text();
    expect(listText).toContain("CPU");
    expect(listText).toContain("源程序");
  });
});
