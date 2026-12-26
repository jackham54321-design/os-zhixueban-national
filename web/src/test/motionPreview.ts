import { installCplusFixtures } from "./cplusFixtures";
import { storePilotToken } from "../api";
if (location.hostname !== "127.0.0.1" || !["4390", "4391"].includes(location.port)) {
  throw new Error("Local motion preview only");
}
const query = new URLSearchParams(location.search);
const requested = query.get("uiRole");
const role = requested && ["teacher","guest","admin","multi"].includes(requested) ? requested : "student";
const assistantExample = query.get("assistant") === "example";
installCplusFixtures(role, "sample", assistantExample);
storePilotToken(role === "guest" ? "" : "local-ui-fixture-" + role);
if (assistantExample) {
  const note = document.createElement("div");
  note.style.cssText = "padding:8px 14px;background:#edeaff;color:#393660;text-align:center;font:14px/1.6 system-ui";
  note.className = "offline-motion-note";
  const style = document.createElement("style");
  style.textContent = "@media(min-width:1000px){body:has(.agent-docked) .offline-motion-note{padding-right:450px}}";
  document.head.append(style);
  note.textContent = "本机动效示例 · 打开「问助教」，选「先用例子讲一遍」后发送。使用预写回答，不调用模型。";
  document.body.prepend(note);
}
void import("../main");
