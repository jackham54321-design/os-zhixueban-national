import { createApp, defineComponent, h, ref } from "vue";
import "../exam408Learning.css";
import "../exam408Training.css";
import "../style.css";
import SchedulingTrace from "../components/SchedulingTrace.vue";
import FormativeCheckpoint from "../components/FormativeCheckpoint.vue";
import LoginPage from "../components/LoginPage.vue";
import RegisterPage from "../components/RegisterPage.vue";
import PasswordResetPage from "../components/PasswordResetPage.vue";
import ChangePasswordPage from "../components/ChangePasswordPage.vue";
import AdminRolePage from "../components/AdminRolePage.vue";
import { contrastReport } from "./contrastAudit";

async function start(): Promise<void> {
  if (new URLSearchParams(location.search).has("before")) {
    await import("./preview-fixtures/contrast-before-style.css");
    await import("./preview-fixtures/contrast-before-system-fusion.css");
  }
  else await import("../systemFusion.css");
  const row = (title: string, children: ReturnType<typeof h>[]) => h("section", { style: "margin-block:24px", "data-color-family": title }, [h("h2", title), ...children]);
  const text = (tag: string, className: string, label: string) => h(tag, { class: className }, label);
  const finalCard = (disabled = false) => h("button", { type: "button", class: "route-card route-card-link final-action-card", disabled }, [
    text("span", "route-index", "01"), h("span", { class: "final-action-copy" }, [h("strong", "开始全课程综合诊断"), h("span", "全课程综合诊断共24题，覆盖8章；完成后安排复习。")]), text("span", "route-card-arrow", "进入 →")
  ]);
  createApp(defineComponent({ setup() {
    const report = ref("");
    return () => h("main", { class: "system-fusion", style: "width:min(1146px,92%);padding:20px 0" }, [
      h("h1", "全站文字颜色验收"), h("p", "合成样本 · 使用真实共用样式与推演/自测组件 · 不连接账号或API"),
      h("div", { "data-contrast-subject": "true" }, [
        row("期末、路线与复习卡", [finalCard(), finalCard(true), h("a", { class: "route-card route-card-link", href: "#cards" }, [text("span", "route-index", "02"), h("div", [h("h3", "课程知识点"), h("p", "复习说明文字")]), text("span", "route-card-arrow", "进入 →")]),
          h("button", { class: "route-card record-stage-card diagnosis-anchor-action" }, [text("span", "route-index", "03"), h("div", [h("h3", "同步与互斥"), h("ul", { class: "route-topics" }, [h("li", "信号量与管程")]), h("small", "未开始")])]),
          text("p", "final-review-assembly-facts", "题型分布与诊断信息"), text("p", "neighbor-placeholder", "暂无下一课")]),
        row("继续学习、主次行动和账号", [h("aside", { class: "continue-panel" }, [h("div", [text("p", "route-kicker", "继续学习"), h("h3", "从上次进度继续"), h("p", "课内练习尚未提交")]), h("a", { class: "learning-link learning-link-primary", href: "#continue" }, "继续学习 →")]),
          h("button", "主要行动"), h("button", { class: "secondary-action" }, "返回上一页"), h("button", { class: "access-switch" }, "注册学习者账号"), h("button", { disabled: true }, "暂不可提交"), h("button", { class: "account-danger-action" }, "退出全部会话"),
          h("div", { class: "access-brand" }, [text("p", "eyebrow", "账号登录"), text("h2", "product-name", "操作系统课程智能体"), text("p", "product-summary", "使用邮箱和密码登录"), text("small", "access-brand-note", "当前标签页保留登录状态")]), h("input", { placeholder: "you@example.com", class: "fusion-input" })]),
        row("正式练习、教师复核与评分", [h("section", { class: "attempt-panel" }, [text("p", "attempt-version", "2026秋季课程版"), h("article", { class: "question-card" }, [text("p", "question-meta", "第1题 单选"), text("p", "question-prompt", "就绪态何时进入运行态？"), h("div", { class: "option-list" }, [h("label", "选项文字")]), h("textarea", { placeholder: "写下你的答案" }), h("button", { disabled: true }, "提交本题")]), h("div", { class: "attempt-actions" }, [h("p", "还有题目未作答"), h("button", "提交答卷")])]),
          h("article", { class: "review-card" }, [text("p", "review-heading", "待复核答卷"), h("div", { class: "review-columns" }, [h("section", [h("span", "标准答案"), h("p", "获得CPU调度")])]), h("label", { class: "review-note" }, [h("span", "教师说明"), h("textarea", { placeholder: "填写复核说明" })]), h("div", { class: "review-actions" }, [h("button", "确认复核"), h("button", { class: "secondary" }, "暂不处理")])]),
          h("article", { class: "inheritance-review-card" }, [h("label", { class: "review-note" }, [h("span", "修订说明"), h("textarea")])]),
          h("div", { class: "teacher-course-tabs" }, [h("button", [h("span", { class: "teacher-course-tab-label" }, [h("strong", "操作系统"), h("small", "2026秋季" )]), text("span", "teacher-course-tab-count", "3")]), h("button", { class: "active" }, "当前课程")])]),
        row("状态、提示与正文来源", [text("p", "learning-state", "正在读取课程"), text("p", "learning-state-error", "读取失败，请重试"), text("p", "inline-error", "请检查输入"), text("p", "inline-success", "操作完成"), text("p", "teaching-block-source", "来源：本机历年真题"), h("figure", { class: "teaching-block-image" }, [h("figcaption", [h("small", "教学图来源说明")])]), h("div", { class: "learning-order-row" }, [h("span", "第1步"), h("strong", "理解机制")]), h("dl", { class: "learning-objective-meta" }, [h("dt", "学习目标"), h("dd", "辨析并发与并行")]), h("div", { class: "teaching-block-formula" }, [h("pre", "周转时间 = 完成时间 − 到达时间")])]),
        row("408课程、年份、训练和选中状态", [h("div", { class: "exam408-catalog" }, [h("div", { class: "exam408-year-picker" }, [h("button", ["2026", h("small", "13题")]), h("button", { "aria-pressed": "true" }, ["2025", h("small", "12题")])])]),
          h("div", { class: "exam408-reader" }, [h(SchedulingTrace), h("p", { class: "teaching-block-source" }, "课文参考资料"), h("div", { class: "exam408-reading-tools" }, [h("nav", [h("button", "理解机制"), h("button", "动手推演")]), h("button", { "aria-pressed": "true" }, "退出专注")]), h("div", { class: "example-step-controls" }, [h("button", { disabled: true }, "上一步"), h("button", "下一步")]), h(FormativeCheckpoint, { id: "contrast-local", prompt: "选出就绪态的条件", options: [{ key: "A", text: "等待CPU" }, { key: "B", text: "等待I/O" }], answer: "A" })]),
          h("div", { class: "exam408-reader exam408-training" }, [h("div", { class: "exam-training-questions" }, [h("button", "第1题 待答"), h("button", { "aria-current": "step" }, "第2题 当前")]), h("button", { class: "exam-training-primary", disabled: true }, "提交训练"), h("button", { class: "exam-training-primary" }, "继续训练")])]),
        row("实际账号与管理员表单（空状态，不提交）", [h(LoginPage), h(RegisterPage), h(PasswordResetPage), h(ChangePasswordPage, { accessToken: "local-contrast-only" }), h(AdminRolePage, { accessToken: "local-contrast-only" })])
      ]),
      h("footer", { "data-contrast-report": "true" }, [h("button", { onClick: () => { report.value = contrastReport(document.querySelector("[data-contrast-subject]")!); } }, "计算当前文字对比度"), h("pre", { style: "white-space:pre-wrap;overflow-wrap:anywhere" }, report.value)])
    ]);
  }})).mount("#app");
}
void start();
