import { describe, expect, it } from "vitest";
import { ApiError } from "./api";
import { authenticationErrorMessage } from "./authErrors";

describe("safe Chinese authentication feedback", () => {
  it.each([
    [new ApiError(503, "temporary_unavailable", {}), "登录服务暂时不可用，请稍后重试。"],
    [new ApiError(502, "502 Bad Gateway", {}), "登录服务暂时不可用，请稍后重试。"],
    [new ApiError(429, "unknown_limit_code", {}), "操作过于频繁，请稍后再试。"],
    [new TypeError("Failed to fetch"), "暂时无法连接登录服务，请稍后重试。"],
    ["unrecognized_server_code", "暂时无法连接登录服务，请稍后重试。"],
    [new ApiError(401, "invalid_email_or_password", {}), "邮箱或密码不正确。"]
  ])("renders a useful message without echoing unknown service output", (error, expected) => {
    expect(authenticationErrorMessage(error)).toBe(expected);
  });
});
