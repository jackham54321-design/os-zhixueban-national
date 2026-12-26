import { ApiError } from "./api";

const messages: Record<string, string> = {
  invalid_access_token: "登录状态已失效，请重新登录",
  authentication_required: "登录状态已失效，请重新登录",
  invalid_email_or_password: "邮箱或密码不正确。",
  email_already_registered: "该邮箱已注册，请直接登录。",
  invalid_or_expired_verification_code: "验证码不正确或已过期，请重新发送。",
  authentication_not_configured: "登录服务暂未就绪，请稍后重试。",
  current_password_mismatch: "当前密码不正确。"
};
const localMessages = new Set([
  ...Object.values(messages),
  "登录服务暂时不可用，请稍后重试。",
  "暂时无法连接登录服务，请稍后重试。",
  "操作过于频繁，请稍后再试。",
  "当前账号没有可用的系统角色",
  "账号权限或隐私状态已变化，请退出后重新进入。",
  "课程权限已变化，请退出后重新进入。"
]);

export function authenticationErrorMessage(caught: unknown, fallback = "暂时无法连接登录服务，请稍后重试。"): string {
  const raw = caught instanceof ApiError ? caught.code : caught instanceof Error ? caught.message : typeof caught === "string" ? caught : "";
  if (messages[raw]) return messages[raw];
  if (localMessages.has(raw)) return raw;
  if (caught instanceof ApiError) {
    if (caught.status === 429) return "操作过于频繁，请稍后再试。";
    if (caught.status >= 500) return "登录服务暂时不可用，请稍后重试。";
    if (caught.status === 403) return "当前账号暂时无法使用此功能，请联系负责人。";
  }
  return fallback;
}
