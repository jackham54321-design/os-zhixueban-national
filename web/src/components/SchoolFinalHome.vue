<script setup lang="ts">
import { ref } from "vue";
import { studioEnabled, useMotionMode } from "../motionStudio";
import { schoolFinal } from "../schoolFinal";
import CourseCharacter from "./CourseCharacter.vue";
import writing from "../data/schoolFinalWriting.json";
import fileHomework from "../data/schoolFinalFiles.json";
import { teacherFinalProblems, extraFinalProblems } from "../finalReviewProblems";
defineProps<{ courseId: string }>();
const teacherProblems = teacherFinalProblems;
const reviewSteps = [
  { title: "基础小题：找弱项", text: writing.home_order.foundation_stop },
  { title: "18道本校简答：合上讲解写完整", text: writing.home_order.writing_stop },
  { title: "老师原大题：独立列出过程", text: writing.home_order.problem_stop }
];
const mode = useMotionMode();
const essentials = ref<HTMLElement>();
const problems = ref<HTMLElement>();
function jumpTo(title?: HTMLElement) {
  title?.focus({ preventScroll: true });
  title?.scrollIntoView({ behavior: mode.value === "immersive" ? "smooth" : "instant" });
}
</script>

<template>
  <div class="school-final-home" data-school-final-home>
    <section class="learning-section school-start">
      <CourseCharacter class="school-character" variant="process" />
      <p class="route-kicker">先拿基础分，再把会的题做稳</p>
      <h3>从老师的练习开始</h3>
      <component :is="studioEnabled ? 'details' : 'div'" class="school-guide">
        <summary v-if="studioEnabled">三步复习建议</summary>
        <p>{{ writing.home_order.intro }}</p>
        <ol class="school-steps">
          <li v-for="(step,i) in reviewSteps" :key="step.title">
            <span class="school-step-number">{{ i + 1 }}</span>
            <div><strong>{{ step.title }}</strong><p>{{ step.text }}</p></div>
          </li>
        </ol>
      </component>
      <RouterLink class="route-card route-card-link school-practice-link"
        :to="{path:'/learn/final/practice',query:{courseId}}">
        <strong>先练基础小题</strong><span>25道老师自测题 · 八章短练与按章选练 →</span>
      </RouterLink>
      <nav v-if="studioEnabled" class="school-jumps" aria-label="期末复习快速定位">
        <button type="button" @click="jumpTo(essentials)">考点与简答 ↓</button>
        <button type="button" @click="jumpTo(problems)">典型大题 ↓</button>
      </nav>
    </section>
    <section class="learning-section" aria-labelledby="school-essentials-title">
      <h3 id="school-essentials-title" ref="essentials" :tabindex="studioEnabled ? -1 : undefined">基础考点与本校简答</h3>
      <p>先能写出要点；不明白的地方，再展开讲解和图解。</p>
      <div class="school-topic-grid"><RouterLink v-for="topic in schoolFinal.topics" :key="topic.id"
        class="route-card route-card-link" :to="{path:`/learn/final/essentials/${topic.id}`,query:{courseId}}">
        <strong>{{ topic.title }}</strong><span>答法与图解 →</span>
      </RouterLink></div>
    </section>
    <section class="learning-section worked-problems" aria-labelledby="school-worked-problems-title">
      <h3 id="school-worked-problems-title" ref="problems" :tabindex="studioEnabled ? -1 : undefined">老师布置的典型大题</h3>
      <p>{{ writing.home_order.optional_intro }}</p>
      <p data-file-homework-note>{{ fileHomework.home_file_note }}</p>
      <RouterLink class="route-card route-card-link" :to="{path:'/learn/final/sample',query:{courseId}}"><strong>四进程搬砖流水线</strong><span>进入 →</span></RouterLink>
      <RouterLink v-for="problem in teacherProblems" :key="problem.slug" class="route-card route-card-link"
        :to="{path:`/learn/final/problems/${problem.slug}`,query:{courseId}}"><strong>{{ problem.title }}</strong><span>进入 →</span></RouterLink>
      <details>
        <summary class="fold-summary"><strong>同范围补充练习</strong></summary>
        <RouterLink v-for="problem in extraFinalProblems" :key="problem.slug" class="route-card route-card-link"
          :to="{path:`/learn/final/problems/${problem.slug}`,query:{courseId}}"><strong>{{ problem.title }}</strong><span>选做 →</span></RouterLink>
      </details>
    </section>
    <details class="learning-section" data-school-source-inventory>
      <summary class="fold-summary"><strong>练习来源与范围</strong></summary>
      <p>优先使用你确认的课堂、课后练习，配合老师课件和《简答题范围》。本批小题取自八组自测，答案逐题核对；作业中的其他题型继续整理，不把资料目录当作全部已完成。</p>
      <ul><li v-for="source in schoolFinal.sources" :key="source.id">{{ source.source }}</li></ul>
      <p>Word用原文件名、章节和题号定位；本机固定渲染页只是辅助，不冒充原卷物理页。</p>
      <p data-final-scope-pending>网络题审核已完成：6题保留为范围线索，10题剔除，原7个网络综合题页退出路线。旧综合诊断暂不使用，已有作答记录保留。</p>
      <RouterLink :to="{path:'/learn/final/scope-review',query:{courseId}}">查看已审核的16题 →</RouterLink>
    </details>
  </div>
</template>

<style scoped>
.school-start { background: transparent; }
div.school-guide { display: contents; }
details.school-guide { padding: 0; margin: 0; border: 0; background: transparent; }
.school-guide summary { font-size: 15px; line-height: 1.6; padding: 10px 0; color: var(--course-blue); }
.school-jumps { display: flex; gap: 10px; flex-wrap: wrap; margin-top: 12px; }
.school-jumps button { flex: 1 0 auto; min-height: 44px; font: inherit; font-weight: 600; font-size: 15px; border-radius: 12px; background: #e6ebfe; color: #2845ce; padding: 8px; border: none; cursor: pointer; }
.school-jumps button + button { background: #2845ce; color: #fff; }
.school-jumps button:hover { filter: brightness(.97); }
.school-jumps button:active { filter: brightness(.92); }
h3[tabindex] { scroll-margin-top: 20px; }
details.school-guide + .school-practice-link { clear: both; }
@media (min-width: 761px) {
  .school-jumps { max-width: 420px; }
}
.school-steps { list-style: none; padding: 0; margin: 1.4rem 0; }
.school-steps li { display: flex; gap: 1rem; align-items: flex-start; margin-block: 1.2rem; }
.school-steps p { margin: .3rem 0; line-height: 1.8; }
.school-step-number { border-radius: 50%; background: var(--accent); color: white; min-width: 2rem; height: 2rem; display: grid; place-items: center; font-weight: 800; }
.school-topic-grid { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 1rem; }
.school-final-home .route-card { grid-template-columns: minmax(0, 1fr) auto; }
.school-topic-grid .route-card { margin: 0; min-width: 0; }
.school-final-home p, .school-final-home li { line-height: 1.8; overflow-wrap: anywhere; }
.school-practice-link { background: var(--tint); }
.school-final-home summary { cursor: pointer; }
@media (max-width: 620px) {
  .school-topic-grid { grid-template-columns: minmax(0, 1fr); }
  .school-final-home .route-card { grid-template-columns: minmax(0, 1fr); align-items: start; gap: .5rem; }
}
</style>
