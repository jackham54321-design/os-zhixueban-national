import { describe, expect, it } from "vitest";
import { passwordValidationMessage } from "./passwordPolicy";

describe("server-compatible password policy", () => {
  it.each([
    ["Abcde1!", "密码长度至少 8 位"],
    ["abcdefgh", "密码必须包含大写字母、数字、特殊字符"],
    ["ABCDEFG1!", "密码必须包含小写字母"],
    ["Abcdefg!", "密码必须包含数字"],
    ["Abcdefg1", "密码必须包含特殊字符"],
    ["Abcdef1!", null],
    ["Aa1!" + "文".repeat(508), null],
    ["Aa1!" + "文".repeat(509), "密码长度不能超过 512 位"],
    ["Aa1" + "😀".repeat(2), "密码长度至少 8 位"]
  ])("validates a password without changing its characters", (value, expected) => {
    expect(passwordValidationMessage(value!)).toBe(expected);
  });
});
