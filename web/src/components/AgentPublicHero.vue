<script setup lang="ts">
const sampleUrl = import.meta.env.BASE_URL + "samples/agent-paging-sample.png";
</script>

<template>
  <section class="agent-hero" data-agent-public-hero aria-labelledby="public-title">
    <div class="hero-intro">
      <p class="hero-label">OS 智学伴 · 操作系统多工具教学智能体</p>
      <h1 id="public-title">不只告诉你答案，<br>更能找到你<br><em>从哪一步</em>开始错。</h1>
      <p class="hero-lead">上传手写过程，由视觉模型提取条件、服务端程序逐步验算、定位第一个出错步骤，并结合课程原文与变式练习帮你真正弄懂。</p>
      <div class="hero-actions">
        <RouterLink to="/learn" class="agent-hero-primary">体验 AI 助教工作台 →</RouterLink>
        <a href="#scheduling" class="agent-hero-secondary">先免登录试玩交互实验 ↓</a>
      </div>
    </div>
    <figure class="hero-sample">
      <figcaption>脱敏手写样例 · 核验流程示例</figcaption>
      <img :src="sampleUrl" width="960" height="580" loading="eager"
        alt="脱敏手写分页地址转换样例">
      <ol>
        <li>
          <strong>多模态识图确认</strong>
          <p>Qwen3.8 Flash 提取手写题设与步骤，由学生核对后再验算</p>
        </li>
        <li>
          <strong>程序确定性复算</strong>
          <p>4099 B ÷ 1024 B 得页号 4、页内偏移 3 B。查表得页框 9 → <b>9219 B</b></p>
        </li>
        <li>
          <strong>首错定位与变式验证</strong>
          <p>页号和偏移都对，首错是把页框 9 写成了 8。<br>变式题改用逻辑地址 4612 B、2 KB 页，页号 2、页内偏移 516 B、页框 5 → <b>10756 B</b></p>
        </li>
        <li>
          <strong>原文溯源与 403 测评护栏</strong>
          <p>区分课程依据与补充推导，正式测评自动锁定读图与验算工具</p>
        </li>
      </ol>
    </figure>
  </section>
</template>

<style scoped>
.agent-hero {
  display: grid;
  grid-template-columns: minmax(0, 1.1fr) minmax(0, 1fr);
  gap: clamp(32px, 5vw, 76px);
  align-items: center;
  padding: clamp(36px, 4vw, 64px) 0;
  color: var(--ink);
  border-bottom: 1px solid #dedfd9;
}
.agent-hero p { margin: 0; }
.hero-intro, .hero-sample { min-width: 0; overflow-wrap: anywhere; }
.hero-label { font-weight: 700; font-size: clamp(14px, 1.2vw, 16px); color: var(--accent); }
.hero-label::before {
  content: "";
  display: inline-block;
  width: .74em;
  height: .74em;
  margin-right: .65em;
  background: #e0f680;
  border: 2px solid var(--ink);
  border-radius: 4px;
  box-shadow: 2px 2px var(--ink);
  transform: rotate(-9deg);
}
#public-title {
  margin: 22px 0;
  font-size: clamp(36px, 4.45vw, 66px);
  line-height: 1.24;
  letter-spacing: -.045em;
  font-weight: 850;
}
#public-title em {
  color: var(--accent);
  font-style: normal;
  background: linear-gradient(transparent 76%, #e0f680 76% 94%, transparent 94%);
}
.agent-hero .hero-lead { max-width: 29em; color: #50576b; line-height: 1.85; font-size: clamp(16px, 1.4vw, 20px); }
.hero-actions { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 22px; margin-top: 28px; }
.hero-actions a {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-height: 48px;
  text-decoration: none;
  font-weight: 650;
}
.hero-actions .agent-hero-primary { padding: 0 21px; color: #fff; background: var(--accent); border-radius: 12px; }
.agent-hero-primary:hover { background: #2037a8; }
.hero-actions .agent-hero-secondary { color: var(--accent); font-size: 15px; }
.agent-hero-secondary:hover { text-decoration: underline; text-underline-offset: 5px; }
.hero-sample {
  margin: 0;
  padding: clamp(16px, 2vw, 26px);
  border-radius: 20px;
  background: var(--panel);
  border: 1px solid var(--line);
  box-shadow: 0 6px 0 #e5e7f2;
}
.hero-sample figcaption { font-size: 15px; font-weight: 700; line-height: 1.5; }
.hero-sample img {
  display: block;
  margin-block: 14px 4px;
  width: 100%;
  height: 150px;
  object-fit: contain;
  border: 1px solid #dbe0f0;
  border-radius: 10px;
  background: #f3f5ff;
}
.hero-sample ol { list-style: none; padding: 0; margin: 0; counter-reset: stage; }
.hero-sample li {
  display: grid;
  grid-template-columns: 30px minmax(0, 1fr);
  gap: 2px 10px;
  padding-top: 13px;
  font-size: 15px;
  line-height: 1.5;
}
.hero-sample li::before {
  counter-increment: stage;
  content: counter(stage, decimal-leading-zero);
  grid-row: 1 / 3;
  align-self: start;
  text-align: center;
  background: #f3f5ff;
  color: var(--accent);
  font: 650 13px/26px ui-monospace, monospace;
  border-radius: 7px;
}
.hero-sample li p { font-size: 14px; color: #50576b; line-height: 1.6; }
.hero-sample b { color: var(--accent); white-space: nowrap; }
@media (max-width: 840px) {
  .agent-hero { grid-template-columns: minmax(0, 1fr); max-width: 580px; margin-inline: auto; gap: 24px; }
  #public-title { font-size: min(9.8vw, 54px); margin: 16px 0; }
  .hero-actions { margin-top: 18px; }
}
@media (max-width: 480px) {
  .agent-hero { padding-block: 26px; gap: 14px; }
  .hero-actions { display: grid; gap: 0; }
  .hero-label, .hero-sample figcaption { font-size: 13px; }
  .agent-hero .hero-lead { line-height: 1.7; }
  .hero-sample li { grid-template-columns: 26px minmax(0, 1fr); gap: 2px 8px; }
}
</style>
