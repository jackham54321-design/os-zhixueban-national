import { createApp, defineComponent, h, ref } from "vue";
import { createWebHistory } from "vue-router";
import App from "../App.vue";
import { createAppRouter } from "../router";
import { storePilotToken } from "../api";
import { installCplusFixtures } from "./cplusFixtures";
import { contrastReport } from "./contrastAudit";
import "../style.css";
import "../systemFusion.css";
import "../learningBright.css";
import ReviewNav from "./ReviewNav.vue";
import { installFreshLayout } from "../freshLayout";

if (location.hostname !== "127.0.0.1" || location.port !== "4207") throw new Error("Isolated UI preview requires 127.0.0.1:4207");
const query = new URLSearchParams(location.search);
const role = query.get("uiRole") ?? sessionStorage.getItem("cplus-fixture-role") ?? "student";
const scene = query.get("uiState") ?? sessionStorage.getItem("cplus-fixture-state") ?? "normal";
sessionStorage.setItem("cplus-fixture-role", role); sessionStorage.setItem("cplus-fixture-state", scene);
const fixtures = installCplusFixtures(role, scene);
const sample = scene === "sample";
storePilotToken(role === "guest" ? "" : `local-ui-fixture-${role}`);
const router = createAppRouter(createWebHistory());

if (sample && window.top === window) createApp(ReviewNav, { teacher:role==="teacher", route:router.currentRoute }).mount("#fixture-controls");
if (!sample) createApp(defineComponent({
  setup() {
    const selectedRole = ref(role), selectedScene = ref(scene), report = ref("");
    return () => h("section", { class: "local-fixture-bar" }, [
      h("strong", "本地界面验收 · 隔离测试数据"),
      h("label", ["身份 ", h("select", { "aria-label": "测试身份", value: selectedRole.value, onChange: (event: Event) => { selectedRole.value = (event.target as HTMLSelectElement).value; } }, ["guest", "student", "teacher", "admin", "multi"].map((value, index) => h("option", { value }, ["访客", "学习者", "教师", "管理员", "多角色"][index])))]),
      h("label", ["状态 ", h("select", { "aria-label": "测试状态", value: selectedScene.value, onChange: (event: Event) => { selectedScene.value = (event.target as HTMLSelectElement).value; } }, ["normal", "empty", "error", "loading", "expired", "session-error", "session-loading", "forbidden", "consent", "review", "save-error", "qa-loading", "qa-error", "qa-blocked", "qa-partial"].map(value => h("option", { value }, value)))]),
      h("button", { onClick: () => { const next = new URLSearchParams(location.search); next.set("uiRole", selectedRole.value); next.set("uiState", selectedScene.value); location.search = next.toString(); } }, "切换测试场景"),
      h("button", { onClick: () => { report.value = JSON.stringify({ contrast: JSON.parse(contrastReport(document.querySelector(".system-cplus")!)), unhandled: fixtures.requests.filter(request => !request.handled), externalApi: false }); } }, "检查可读性"),
      h("span", "不连接生产，不发送邮件，不调用模型"),
      report.value ? h("details", { class: "local-fixture-report" }, [h("summary", "查看检查结果"), h("pre", { "data-ui-report": "", "data-contrast-report": "", style: "max-height:180px;max-width:80vw;overflow:auto;white-space:pre-wrap" }, report.value)]) : null
    ]);
  }
})).mount("#fixture-controls");
const style = document.createElement("style");
style.textContent = ".local-fixture-bar{display:flex;align-items:center;gap:12px;flex-wrap:wrap;padding:10px 16px;background:#222333;color:#fff;font:13px/1.6 system-ui}.local-fixture-bar :is(button,select){font:inherit;background:#fff;color:#222333;border:1px solid #858897;border-radius:6px;padding:5px 8px;min-height:34px}.local-fixture-bar>span{color:#d6f260}.local-fixture-bar strong{font-size:13px}";
document.head.append(style);
const app = createApp(App);
installFreshLayout(app);
app.use(router);
void router.isReady().then(() => app.mount("#app"));
