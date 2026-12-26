import { afterEach, describe, expect, it, vi } from "vitest";

import {
  loadKnowledgePointAsset,
  loadLearningRecord,
  loadQuestionAsset,
  postLogout,
  readStoredPilotToken,
  registerAccount,
  sendVerificationCode,
  storePilotToken
} from "./api";

describe("interrupted network requests", () => {
  const message = "网络请求中断，请检查连接后重试。";

  it.each([
    ["JSON", () => loadLearningRecord("token", "course-1")],
    ["empty", () => postLogout("token")],
    ["lesson image", () => loadKnowledgePointAsset(
      "token", "/api/v1/learning/knowledge-points/KP-1/assets/A-1"
    )],
    ["question image", () => loadQuestionAsset(
      "token", "session-1", "attempt-1", "Q-1", "A-1", "primary"
    )]
  ])("explains a failed %s request without automatically retrying", async (_kind, request) => {
    const fetchMock = vi.fn<typeof fetch>().mockRejectedValue(new TypeError("Failed to fetch"));
    vi.stubGlobal("fetch", fetchMock);

    await expect(request()).rejects.toThrow(message);
    expect(fetchMock).toHaveBeenCalledOnce();
  });

  it("explains interruption after response headers arrived", async () => {
    const response = new Response("", { status: 201 });
    vi.spyOn(response, "json").mockRejectedValue(new TypeError("Failed to fetch"));
    vi.stubGlobal("fetch", vi.fn<typeof fetch>().mockResolvedValue(response));

    await expect(loadLearningRecord("token", "course-1")).rejects.toThrow(message);
  });

  it("preserves explicit cancellation", async () => {
    const abort = new DOMException("The operation was aborted", "AbortError");
    vi.stubGlobal("fetch", vi.fn<typeof fetch>().mockRejectedValue(abort));

    await expect(loadLearningRecord("token", "course-1")).rejects.toBe(abort);
  });

  it("preserves malformed response errors", async () => {
    const invalid = new SyntaxError("Unexpected token");
    const response = new Response("", { status: 200 });
    vi.spyOn(response, "json").mockRejectedValue(invalid);
    vi.stubGlobal("fetch", vi.fn<typeof fetch>().mockResolvedValue(response));

    await expect(loadLearningRecord("token", "course-1")).rejects.toBe(invalid);
  });
});

// 直接使用真实 ./api 模块(不经组件测试的 vi.mock): 锁定传输层契约。
// 此前 send-code 经 requestEmpty 发送且缺失 Content-Type,
// 浏览器 fetch 以 text/plain 提交导致 FastAPI 恒 422。
afterEach(() => {
  vi.unstubAllGlobals();
  sessionStorage.clear();
  localStorage.clear();
  storePilotToken("");
});

describe("auth transport contract", () => {
  it("send-code posts a JSON content-type body", async () => {
    const calls: Array<RequestInit> = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (_input: RequestInfo | URL, init?: RequestInit) => {
        calls.push(init ?? {});
        return new Response(JSON.stringify({ sent: true }), {
          status: 200,
          headers: { "Content-Type": "application/json" }
        });
      })
    );

    await sendVerificationCode("user@example.com");

    const headers = new Headers(calls[0]?.headers);
    expect(headers.get("Content-Type")).toBe("application/json");
    expect(String(calls[0]?.body)).toBe('{"email":"user@example.com"}');
  });

  it("preserves FastAPI field validation issues instead of collapsing them to 422", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        new Response(
          JSON.stringify({
            detail: [
              {
                type: "value_error",
                loc: ["body", "password"],
                msg: "Value error, 密码必须包含特殊字符",
                input: "Password1"
              }
            ]
          }),
          {
            status: 422,
            headers: { "Content-Type": "application/json" }
          }
        )
      )
    );

    const request = registerAccount({
      email: "user@example.com",
      email_code: "123456",
      password: "Password1",
      course_code: "OS-PILOT"
    });

    await expect(request).rejects.toMatchObject({
      status: 422,
      code: "request_validation_error",
      detail: {
        validation_issues: [
          expect.objectContaining({
            loc: ["body", "password"],
            msg: "Value error, 密码必须包含特殊字符"
          })
        ]
      }
    });
  });

  it("keeps the access token only in same-tab session storage and clears it", () => {
    localStorage.setItem("unrelated", "keep");

    storePilotToken("  same-tab-token  ");

    expect(readStoredPilotToken()).toBe("same-tab-token");
    expect(sessionStorage.getItem("os-agent:access-token")).toBe(
      "same-tab-token"
    );
    expect(localStorage.getItem("unrelated")).toBe("keep");

    storePilotToken("");

    expect(readStoredPilotToken()).toBe("");
    expect(sessionStorage.getItem("os-agent:access-token")).toBeNull();
    expect(localStorage.getItem("unrelated")).toBe("keep");
  });
});
