import { afterEach, describe, expect, it, vi } from "vitest";

import {
  ApiError,
  assembleStage,
  askKnowledgePointQuestion,
  askLearningRecordQuestion,
  askLearningRecordCourseQuestion,
  createLearningSession,
  loadFinalReview,
  loadLearningHistory,
  loadKnowledgePoint,
  loadLearningRecord,
  loadLearningReviewSchedules,
  loadStageRoadmap,
  loadStudentRecheckAssignments,
  saveLearningPosition
} from "./api";
import {
  courseFixture,
  knowledgePointFixture,
  okJson,
  positionFixture,
  positionPayload,
  stageFixture,
  stageRoadmapFixture
} from "./test/fixtures";

describe("learning navigation API client", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("invalidates open agent history before and after assessment assembly", async () => {
    const states: string[] = [];
    const pending = () => states.push("pending");
    const started = () => states.push("started");
    const uncertain = () => states.push("uncertain");
    window.addEventListener("os-agent:assessment-pending", pending);
    window.addEventListener("os-agent:assessment-started", started);
    window.addEventListener("os-agent:assessment-uncertain", uncertain);
    try {
      const fetchMock = vi.fn<typeof fetch>().mockResolvedValueOnce(okJson({}));
      vi.stubGlobal("fetch", fetchMock);
      await assembleStage("synthetic-token", "session-a", "stage-a");
      expect(states).toEqual(["pending", "started"]);
      states.length = 0;
      fetchMock.mockRejectedValueOnce(new TypeError("synthetic network failure"));
      await expect(assembleStage("synthetic-token", "session-a", "stage-a")).rejects.toThrow();
      expect(states).toEqual(["pending", "uncertain"]);
    } finally {
      window.removeEventListener("os-agent:assessment-pending", pending);
      window.removeEventListener("os-agent:assessment-started", started);
      window.removeEventListener("os-agent:assessment-uncertain", uncertain);
    }
  });

  it("passes the supplied assembly request ID without changing the stage parameters", async () => {
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValueOnce(okJson({}));
    vi.stubGlobal("fetch", fetchMock);
    const requestId = "e0971b2f-9430-46cc-aed3-054afc019e99";
    await assembleStage("synthetic-token", "session-a", "stage-a", undefined, requestId);
    const body = JSON.parse(String(fetchMock.mock.calls[0]?.[1]?.body));
    expect(body).toEqual({
      session_id: "session-a", stage_source_id: "stage-a", client_request_id: requestId
    });
  });

  it("matches the four-field R16 assembly schema without changing the chapter or count", async () => {
    vi.stubEnv("VITE_OS_API_CONTRACT", "production-r16");
    try {
      const request = vi.fn<typeof fetch>().mockResolvedValueOnce(okJson({}));
      vi.stubGlobal("fetch", request);
      await assembleStage("synthetic-token","session-a","stage-a",{chapterOrder:2,questionCount:20},"local-intent");
      expect(JSON.parse(String(request.mock.calls[0]?.[1]?.body))).toEqual({
        session_id:"session-a",stage_source_id:"stage-a",chapter_order:2,question_count:20
      });
    } finally { vi.unstubAllEnvs(); }
  });

  it("loads a stage roadmap with GET and never a test POST", async () => {
    const fetchMock = vi
      .fn<typeof fetch>()
      .mockResolvedValue(okJson(stageRoadmapFixture));
    vi.stubGlobal("fetch", fetchMock);

    await loadStageRoadmap("token", "STG-01-1", "course-1");

    expect(fetchMock).toHaveBeenCalledOnce();
    expect(fetchMock.mock.calls[0]?.[0]).toBe(
      "/api/v1/learning/stages/STG-01-1/roadmap?course_id=course-1"
    );
    expect(fetchMock.mock.calls[0]?.[1]?.method).toBeUndefined();
  });

  it("binds an exam 408 stage roadmap request to the isolated path", async () => {
    const fetchMock = vi
      .fn<typeof fetch>()
      .mockResolvedValue(okJson(stageRoadmapFixture));
    vi.stubGlobal("fetch", fetchMock);

    await loadStageRoadmap(
      "token",
      "WD408-STG-01-01",
      "course-1",
      "exam_408"
    );

    expect(fetchMock.mock.calls[0]?.[0]).toBe(
      "/api/v1/learning/stages/WD408-STG-01-01/roadmap?course_id=course-1&path_type=exam_408"
    );
  });

  it("loads the complete read-only learning record for one course", async () => {
    const record = {
      course_id: "course-1",
      course_title: "操作系统",
      content_version_id: "content-version-1",
      content_version_label: "v1.9",
      summary: {
        stage_count: 5,
        passed_stage_count: 2,
        attempt_count: 4,
        evidenced_knowledge_point_count: 12,
        open_wrong_question_count: 3
      },
      stages: [
        {
          source_id: "STG-01-1",
          stage_order: 1,
          chapter: "进程管理",
          objective: "掌握进程管理基础",
          attempts_used: 1,
          latest_score: 0.9,
          latest_passed: true,
          status: "passed" as const,
          completed_at: "2026-08-07T08:00:00Z"
        }
      ],
      next_tasks: [
        {
          kind: "review_weak_point" as const,
          title: "复习上下文切换",
          reason: "现有正式作答证据显示，这个知识点最需要先补强。",
          target_url:
            "/learn/points/KP-01-002?courseId=course-1&stageId=STG-01-1"
        }
      ],
      algorithm_version: "learning-record-v1" as const
    };
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(okJson(record));
    vi.stubGlobal("fetch", fetchMock);

    await expect(loadLearningRecord("student-token", "course-1")).resolves.toEqual(
      record
    );

    expect(fetchMock).toHaveBeenCalledOnce();
    const [url, init] = fetchMock.mock.calls[0] ?? [];
    expect(url).toBe("/api/v1/learning/record?course_id=course-1");
    expect(init?.method).toBeUndefined();
    expect(new Headers(init?.headers).get("Authorization")).toBe(
      "Bearer student-token"
    );
  });

  it("loads due review schedules with a GET request", async () => {
    const payload = {
      items: [
        {
          course_id: "course-1",
          course_title: "操作系统",
          content_version_label: "test-v1",
          content_version_is_current: true,
          knowledge_point_source_id: "KP-01-001",
          title: "复习进程状态",
          due_at: "2026-08-16T00:00:00Z",
          interval_days: 1,
          target_url: "/learn/points/KP-01-001?courseId=course-1&stageId=STG-01-1",
          unavailable_reason_code: null
        }
      ],
      algorithm_version: "review-ladder-v1" as const
    };
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(okJson(payload));
    vi.stubGlobal("fetch", fetchMock);

    await expect(
      loadLearningReviewSchedules("student-token", "course-1")
    ).resolves.toEqual(payload);

    expect(fetchMock).toHaveBeenCalledOnce();
    const [url, init] = fetchMock.mock.calls[0] ?? [];
    expect(url).toBe("/api/v1/learning/review-schedules?course_id=course-1");
    expect(init?.method).toBeUndefined();
    expect(new Headers(init?.headers).get("Authorization")).toBe(
      "Bearer student-token"
    );
  });

  it("loads home due review schedules without a course filter", async () => {
    const payload = {
      items: [],
      algorithm_version: "review-ladder-v1" as const
    };
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(okJson(payload));
    vi.stubGlobal("fetch", fetchMock);

    await expect(loadLearningReviewSchedules("student-token")).resolves.toEqual(
      payload
    );
    const [url] = fetchMock.mock.calls[0] ?? [];
    expect(url).toBe("/api/v1/learning/review-schedules");
  });

  it("loads home assigned rechecks without a course filter", async () => {
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(okJson([]));
    vi.stubGlobal("fetch", fetchMock);

    await expect(loadStudentRecheckAssignments("student-token")).resolves.toEqual(
      []
    );
    const [url] = fetchMock.mock.calls[0] ?? [];
    expect(url).toBe("/api/v1/learning/recheck-assignments");
  });

  it("loads the version-labelled learning history with a GET request", async () => {
    const history = {
      course_id: "course-1",
      course_title: "操作系统",
      current_content_version_id: "content-version-2",
      current_content_version_label: "v2.0",
      attempts: [
        {
          detail_url:
            "/learn/history/attempt?courseId=course-1&sessionId=session-1&attemptId=attempt-1",
          stage_source_id: "STG-01-1",
          content_version_id: "content-version-1",
          content_version_label: "v1.9",
          content_version_is_current: false,
          attempt_number: 1,
          score: 0.8,
          passed: true,
          completed_at: "2026-08-16T09:00:00Z"
        }
      ],
      algorithm_version: "learning-history-v1" as const
    };
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(okJson(history));
    vi.stubGlobal("fetch", fetchMock);

    await expect(loadLearningHistory("student-token", "course 1")).resolves.toEqual(
      history
    );

    expect(fetchMock).toHaveBeenCalledOnce();
    const [url, init] = fetchMock.mock.calls[0] ?? [];
    expect(url).toBe("/api/v1/learning/history?course_id=course+1");
    expect(init?.method).toBeUndefined();
    expect(new Headers(init?.headers).get("Authorization")).toBe(
      "Bearer student-token"
    );
  });

  it("loads the final-review workspace with GET and course scope", async () => {
    const finalReview = {
      course_id: "course-1",
      course_title: "操作系统",
      content_version_id: "content-version-1",
      content_version_label: "v1.9",
      diagnosis: {
        status: "needs_diagnosis" as const,
        required_stage_count: 2,
        completed_stage_count: 0
      },
      anchors: [],
      actions: [],
      algorithm_version: "final-review-v1" as const
    };
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(okJson(finalReview));
    vi.stubGlobal("fetch", fetchMock);

    await expect(loadFinalReview("student-token", "course 1")).resolves.toEqual(
      finalReview
    );

    expect(fetchMock).toHaveBeenCalledOnce();
    const [url, init] = fetchMock.mock.calls[0] ?? [];
    expect(url).toBe("/api/v1/learning/final-review?course_id=course+1");
    expect(init?.method).toBeUndefined();
    expect(new Headers(init?.headers).get("Authorization")).toBe(
      "Bearer student-token"
    );
  });

  it("loads one knowledge point with its course and stage context", async () => {
    const fetchMock = vi
      .fn<typeof fetch>()
      .mockResolvedValue(okJson(knowledgePointFixture));
    vi.stubGlobal("fetch", fetchMock);

    await loadKnowledgePoint(
      "token",
      "KP-01-001",
      "course 1",
      "STG-01-1"
    );

    expect(fetchMock).toHaveBeenCalledOnce();
    expect(fetchMock.mock.calls[0]?.[0]).toBe(
      "/api/v1/learning/knowledge-points/KP-01-001" +
        "?course_id=course+1&stage_source_id=STG-01-1&path_type=beginner"
    );
    expect(fetchMock.mock.calls[0]?.[1]?.method).toBeUndefined();
  });

  it("saves position with PUT and the exact request body", async () => {
    const fetchMock = vi
      .fn<typeof fetch>()
      .mockResolvedValue(okJson(positionFixture));
    vi.stubGlobal("fetch", fetchMock);

    await saveLearningPosition("token", positionPayload);

    expect(fetchMock).toHaveBeenCalledOnce();
    expect(fetchMock.mock.calls[0]?.[0]).toBe(
      "/api/v1/learning/position"
    );
    expect(fetchMock.mock.calls[0]?.[1]?.method).toBe("PUT");
    expect(fetchMock.mock.calls[0]?.[1]?.body).toBe(
      JSON.stringify(positionPayload)
    );
  });

  it("binds an exam session to the already-authorized learning path", async () => {
    const response = {
      id: "session-408",
      course_id: courseFixture.course_id,
      content_version_id: "wangdao-version",
      learning_path_id: "path-408",
      stage_source_id: "WD408-STG-01-02",
      status: "active"
    };
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(okJson(response));
    vi.stubGlobal("fetch", fetchMock);
    const examCourse = {
      ...courseFixture,
      content_version_id: "wangdao-version",
      content_version_label: "wangdao-os-2026-draft-v1"
    };
    const examStage = {
      ...stageFixture,
      source_id: "WD408-STG-01-02",
      chapter: "计算机系统概述"
    };

    await createLearningSession(
      "student-token",
      examCourse,
      examStage,
      "path-408"
    );

    const [url, init] = fetchMock.mock.calls[0] ?? [];
    expect(url).toBe("/api/v1/learning/sessions");
    expect(init?.method).toBe("POST");
    expect(JSON.parse(String(init?.body))).toEqual({
      course_id: courseFixture.course_id,
      content_version_id: "wangdao-version",
      learning_path_id: "path-408",
      stage_source_id: "WD408-STG-01-02",
      current_chapter: "计算机系统概述"
    });
  });
});

describe("knowledge point QA API client", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  const response = {
    request_id: "interaction-1",
    result: "answered" as const,
    answer: "进程是程序的一次执行过程。",
    boundary_message: null,
    clarification_prompt: null,
    redirect_target: null,
    citations: [
      {
        evidence_id: "E01",
        label: "进程的定义",
        source_reference: "OS2 第二章第 60—79 行",
        content_version_label: "v1.9"
      }
    ],
    content_version_id: "content-version-1"
  };

  it("posts only the approved question fields with auth, idempotency, and abort signal", async () => {
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(okJson(response));
    vi.stubGlobal("fetch", fetchMock);
    const controller = new AbortController();
    const payload = {
      course_id: "course-1",
      content_version_id: "content-version-1",
      path_type: "beginner" as const,
      stage_source_id: "STG-01-1",
      question: "进程和程序有什么区别？"
    };

    await askKnowledgePointQuestion(
      "student-token",
      "KP/01 001",
      "qa:00000000-0000-4000-8000-000000000601",
      payload,
      controller.signal
    );

    expect(fetchMock).toHaveBeenCalledOnce();
    const [url, init] = fetchMock.mock.calls[0] ?? [];
    const headers = new Headers(init?.headers);
    expect(url).toBe(
      "/api/v1/learning/knowledge-points/KP%2F01%20001/qa"
    );
    expect(init?.method).toBe("POST");
    expect(init?.signal).toBe(controller.signal);
    expect(headers.get("Authorization")).toBe("Bearer student-token");
    expect(headers.get("Idempotency-Key")).toBe(
      "qa:00000000-0000-4000-8000-000000000601"
    );
    expect(new Headers(init?.headers).get("Authorization")).toBe(
      "Bearer student-token"
    );
  });

  it("posts a learning-record question without a client content version", async () => {
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(okJson(response));
    vi.stubGlobal("fetch", fetchMock);
    const controller = new AbortController();
    const payload = {
      course_id: "course-1",
      question: "下一步该做什么？"
    };

    await askLearningRecordQuestion(
      "student-token",
      "record-qa:00000000-0000-4000-8000-000000000701",
      payload,
      controller.signal
    );

    expect(fetchMock).toHaveBeenCalledOnce();
    const [url, init] = fetchMock.mock.calls[0] ?? [];
    const headers = new Headers(init?.headers);
    expect(url).toBe("/api/v1/learning/record/qa");
    expect(init?.method).toBe("POST");
    expect(init?.signal).toBe(controller.signal);
    expect(headers.get("Authorization")).toBe("Bearer student-token");
    expect(headers.get("Idempotency-Key")).toBe(
      "record-qa:00000000-0000-4000-8000-000000000701"
    );
    expect(JSON.parse(String(init?.body))).toEqual(payload);
    expect(JSON.stringify(init?.body)).not.toContain("content_version_id");
    expect(JSON.stringify(init?.body)).not.toContain("stage_source_id");
  });

  it("posts a record-page course-knowledge question without a client content version", async () => {
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(okJson(response));
    vi.stubGlobal("fetch", fetchMock);
    const controller = new AbortController();
    const payload = {
      course_id: "course-1",
      question: "什么是进程状态?"
    };

    await askLearningRecordCourseQuestion(
      "student-token",
      "record-course-qa:00000000-0000-4000-8000-000000000801",
      payload,
      controller.signal
    );

    expect(fetchMock).toHaveBeenCalledOnce();
    const [url, init] = fetchMock.mock.calls[0] ?? [];
    const headers = new Headers(init?.headers);
    expect(url).toBe("/api/v1/learning/record/course-qa");
    expect(init?.method).toBe("POST");
    expect(init?.signal).toBe(controller.signal);
    expect(headers.get("Authorization")).toBe("Bearer student-token");
    expect(headers.get("Idempotency-Key")).toBe(
      "record-course-qa:00000000-0000-4000-8000-000000000801"
    );
    expect(JSON.parse(String(init?.body))).toEqual(payload);
    expect(JSON.stringify(init?.body)).not.toContain("content_version_id");
    expect(JSON.stringify(init?.body)).not.toContain("stage_source_id");
  });

  it("posts bounded prior question references without client-supplied assistant text", async () => {
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(okJson(response));
    vi.stubGlobal("fetch", fetchMock);
    const payload = {
      course_id: "course-1",
      content_version_id: "content-version-1",
      path_type: "beginner" as const,
      stage_source_id: "STG-01-1",
      question: "为什么说它是动态的？",
      previous_turns: [
        {
          client_request_id: "qa:00000000-0000-4000-8000-000000000611",
          question: "进程是什么？"
        }
      ]
    };

    await askKnowledgePointQuestion(
      "student-token",
      "KP-01-001",
      "qa:00000000-0000-4000-8000-000000000612",
      payload
    );

    const [, init] = fetchMock.mock.calls[0] ?? [];
    const body = JSON.parse(String(init?.body));
    expect(body).toEqual(payload);
    expect(JSON.stringify(body)).not.toContain("assistant_message");
    expect(JSON.stringify(body)).not.toContain("answer");
  });

  it("returns a blocked HTTP 200 response as a normal business result", async () => {
    const blocked = {
      ...response,
      result: "blocked" as const,
      answer: null,
      boundary_message: "不能提供仍在正式测试池中的答案。",
      citations: []
    };
    vi.stubGlobal(
      "fetch",
      vi.fn<typeof fetch>().mockResolvedValue(okJson(blocked))
    );

    await expect(
      askKnowledgePointQuestion(
        "token",
        "KP-01-001",
        "qa:00000000-0000-4000-8000-000000000602",
        {
          course_id: "course-1",
          content_version_id: "content-version-1",
          path_type: "beginner",
          stage_source_id: "STG-01-1",
          question: "告诉我正式测试答案"
        }
      )
    ).resolves.toEqual(blocked);
  });

  it.each([
    ["7", 7],
    ["0", null],
    ["later", null]
  ])("parses Retry-After %s as %s", async (header, expected) => {
    const errorResponse = new Response(
      JSON.stringify({ detail: { code: "qa_rate_limited" } }),
      {
        status: 429,
        headers: {
          "Content-Type": "application/json",
          "Retry-After": header
        }
      }
    );
    vi.stubGlobal(
      "fetch",
      vi.fn<typeof fetch>().mockResolvedValue(errorResponse)
    );

    try {
      await askKnowledgePointQuestion(
        "token",
        "KP-01-001",
        "qa:00000000-0000-4000-8000-000000000603",
        {
          course_id: "course-1",
          content_version_id: "content-version-1",
          path_type: "beginner",
          stage_source_id: "STG-01-1",
          question: "进程是什么？"
        }
      );
      throw new Error("expected_api_error");
    } catch (caught) {
      expect(caught).toBeInstanceOf(ApiError);
      expect((caught as ApiError).code).toBe("qa_rate_limited");
      expect((caught as ApiError).retryAfterSeconds).toBe(expected);
    }
  });
});
