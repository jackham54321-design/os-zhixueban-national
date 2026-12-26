<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
import FormativeCheckpoint from "./FormativeCheckpoint.vue";
import SchedulingTrace from "./SchedulingTrace.vue";
import { courseV2, themeOptions, isCourseTheme, type CourseTheme, type CourseLesson } from "../content/courseV2";

const storageKey = "os408-v2-preview-reading-v1";
const storageNote = ref("");
let saved: { lesson?: string; theme?: CourseTheme; read?: string[]; fontSize?: number } = {};
try {
  const parsed: unknown = JSON.parse(localStorage.getItem(storageKey) ?? "{}");
  if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) saved = parsed;
} catch { storageNote.value = "本机书签不可用；你仍可浏览，地址栏链接也能保留当前位置。"; }
const query = new URLSearchParams(window.location.search);
const requestedTheme = query.get("theme") ?? saved.theme;
const theme = ref<CourseTheme>(isCourseTheme(requestedTheme) ? requestedTheme : "fusion");
const initialId = query.get("lesson") ?? saved.lesson;
const currentId = ref(courseV2.lessons.some((lesson) => lesson.id === initialId) ? initialId! : "OS408-SC-L02");
const readIds = ref(new Set(Array.isArray(saved.read) ? saved.read.filter((id) => courseV2.lessons.some((lesson) => lesson.id === id)) : []));
const lesson = computed(() => courseV2.lessons.find((item) => item.id === currentId.value)!);
const titleParts = computed(() => lesson.value.title.split("、"));
const lessonIndex = computed(() => courseV2.lessons.indexOf(lesson.value));
const module = computed(() => courseV2.modules.find((item) => item.id === lesson.value.module_id)!);
const direction = computed(() => themeOptions.find((item) => item.id === theme.value)!);
const navigationOpen = ref(false);
const search = ref("");
const focusMode = ref(false);
const explorationOpen = ref(false);
const settingsOpen = ref(false);
const fontSize = ref([16, 18, 20].includes(saved.fontSize ?? 0) ? saved.fontSize! : 18);
const activeSection = ref("mechanism");
const readingSections = [{ id: "mechanism", label: "理解机制" }, { id: "worked", label: "动手推演" }, { id: "practice", label: "自测检验" }];
const guided = computed(() => theme.value === "fusion" || theme.value === "lab");
const visibleModules = computed(() => courseV2.modules.filter((item) => moduleLessons(item.id).length));
const questionMode = ref<"original" | "true">("original");
const questionIndex = ref(0);
const questions = computed(() => questionMode.value === "original" ? lesson.value.practice : lesson.value.true_exams);
const question = computed(() => questions.value[questionIndex.value]);
const quizLocationKey = "os408-v2-quiz-locations-v1";
const quizLocations: Record<string, { mode: "original" | "true"; index: number }> = {};
try {
  const parsed: unknown = JSON.parse(sessionStorage.getItem(quizLocationKey) ?? "{}");
  if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) {
    for (const [id, value] of Object.entries(parsed)) {
      if (!courseV2.lessons.some((item) => item.id === id) || !value || typeof value !== "object") continue;
      const position = value as { mode?: unknown; index?: unknown };
      if ((position.mode === "original" || position.mode === "true") && typeof position.index === "number" && Number.isInteger(position.index) && position.index >= 0) {
        quizLocations[id] = { mode: position.mode, index: position.index };
      }
    }
  }
} catch { storageNote.value = "练习位置暂时无法恢复，仍可手动选择题目。"; }
function restoreQuizLocation(): void {
  const location = quizLocations[currentId.value];
  questionMode.value = location?.mode ?? "original";
  questionIndex.value = Math.min(location?.index ?? 0, Math.max(0, questions.value.length - 1));
}
restoreQuizLocation();
watch([currentId, questionMode, questionIndex], () => {
  quizLocations[currentId.value] = { mode: questionMode.value, index: questionIndex.value };
  try { sessionStorage.setItem(quizLocationKey, JSON.stringify(quizLocations)); }
  catch { storageNote.value = "练习位置未能保存，刷新后可手动选择题目；当前作答不受影响。"; }
});
const imageFailed = ref(false);
const stepsShown = ref<Record<number, number>>({});
const workedList = computed(() => [lesson.value.worked, ...(lesson.value.extra_worked ? [lesson.value.extra_worked] : [])]);
const base = import.meta.env.BASE_URL;
type QuizResponse = { selected: string; reflection: string; submitted: boolean };
type QuizDefinition = { prompt: string; options: Record<string, string>; standard_answer: string };
type SavedResponse = QuizResponse & { fingerprint: string };
const responses = ref<Record<string, SavedResponse>>({});
const responseStorageKey = "os408-v2-formative-session-v1";
try {
  const parsed: unknown = JSON.parse(sessionStorage.getItem(responseStorageKey) ?? "{}");
  if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) {
    for (const [id, candidate] of Object.entries(parsed)) {
      if (!id.startsWith("OS408-") || !candidate || typeof candidate !== "object") continue;
      const item = candidate as Partial<SavedResponse>;
      if (typeof item.fingerprint === "string" && typeof item.selected === "string" &&
          typeof item.reflection === "string" && typeof item.submitted === "boolean") {
        responses.value[id] = { fingerprint: item.fingerprint, selected: item.selected, reflection: item.reflection.slice(0, 3000), submitted: item.submitted };
      }
    }
  }
} catch { storageNote.value = "会话存储暂不可用，作答仍可进行，但刷新后可能需要重做。"; }
function fingerprint(quiz: QuizDefinition): string { return JSON.stringify([quiz.prompt, quiz.options, quiz.standard_answer]); }
function responseFor(id: string, quiz: QuizDefinition): QuizResponse | undefined {
  const response = responses.value[id];
  return response?.fingerprint === fingerprint(quiz) ? response : undefined;
}
function saveResponse(id: string, quiz: QuizDefinition, response: QuizResponse): void {
  responses.value[id] = { ...response, fingerprint: fingerprint(quiz) };
  try { sessionStorage.setItem(responseStorageKey, JSON.stringify(responses.value)); }
  catch { storageNote.value = "作答暂存在当前页面；浏览器未能保存，刷新后可能需要重做。"; }
}
let sectionObserver: IntersectionObserver | undefined;
function observeSections(): void {
  sectionObserver?.disconnect();
  if (typeof IntersectionObserver === "undefined") return;
  sectionObserver = new IntersectionObserver((entries) => {
    const visible = entries.filter((entry) => entry.isIntersecting).sort((a, b) => a.boundingClientRect.top - b.boundingClientRect.top);
    if (visible[0]) activeSection.value = visible[0].target.id === "lesson-intro" ? "mechanism" : visible[0].target.id;
  }, { rootMargin: "-15% 0px -65% 0px", threshold: 0 });
  for (const id of ["lesson-intro", ...readingSections.map((section) => section.id)]) {
    const element = document.getElementById(id);
    if (element) sectionObserver.observe(element);
  }
}
onMounted(observeSections);
watch(currentId, async () => { await nextTick(); observeSections(); });

function locationFor(target: string, chosenTheme: CourseTheme = theme.value): string {
  return `?theme=${chosenTheme}&lesson=${encodeURIComponent(target)}`;
}
function save(): void {
  try {
    localStorage.setItem(storageKey, JSON.stringify({ lesson: currentId.value, theme: theme.value, read: [...readIds.value], fontSize: fontSize.value }));
  } catch { storageNote.value = "本机书签保存失败；当前位置仍在地址栏中，可复制链接继续阅读。"; }
}
function setTheme(value: CourseTheme): void {
  theme.value = value;
  search.value = "";
  window.history.replaceState(null, "", locationFor(currentId.value));
  save();
}
async function selectLesson(id: string, push = true): Promise<void> {
  if (!courseV2.lessons.some((item) => item.id === id)) return;
  currentId.value = id;
  restoreQuizLocation();
  stepsShown.value = {};
  imageFailed.value = false;
  navigationOpen.value = false;
  explorationOpen.value = false;
  settingsOpen.value = false;
  search.value = "";
  activeSection.value = "mechanism";
  if (push) window.history.pushState(null, "", locationFor(id));
  save();
  await nextTick();
  document.getElementById("lesson-title")?.focus({ preventScroll: true });
  window.scrollTo({ top: 0, behavior: "instant" });
}
function onPopState(): void {
  const state = new URLSearchParams(window.location.search);
  const chosen = state.get("theme");
  if (isCourseTheme(chosen)) theme.value = chosen;
  void selectLesson(state.get("lesson") ?? "OS408-SC-L02", false);
}
function onReadingEscape(event: KeyboardEvent): void {
  if (settingsOpen.value && event.key === "Escape") {
    event.preventDefault();
    void closeReadingSettings();
  }
}
window.addEventListener("popstate", onPopState);
window.addEventListener("keydown", onReadingEscape);
onBeforeUnmount(() => { window.removeEventListener("popstate", onPopState); window.removeEventListener("keydown", onReadingEscape); sectionObserver?.disconnect(); });
function changeFont(delta: number): void { fontSize.value = Math.min(20, Math.max(16, fontSize.value + delta)); save(); }
async function closeReadingSettings(): Promise<void> {
  settingsOpen.value = false;
  await nextTick();
  document.getElementById("reading-settings-toggle")?.focus();
}
function markRead(): void {
  const next = new Set(readIds.value);
  if (next.has(currentId.value)) next.delete(currentId.value); else next.add(currentId.value);
  readIds.value = next;
  save();
}
function setQuestionMode(value: "original" | "true"): void { questionMode.value = value; questionIndex.value = 0; }
function titleOf(id: string): string { return courseV2.lessons.find((item) => item.id === id)?.title ?? id; }
function moduleLessons(id: string): CourseLesson[] {
  const needle = search.value.trim().toLocaleLowerCase();
  return courseV2.lessons.filter((item) => item.module_id === id && (!needle || `${item.title} ${courseV2.modules.find((m) => m.id === id)?.title ?? ''}`.toLocaleLowerCase().includes(needle)));
}
function choices(options: Record<string, string>): Array<{ key: string; text: string }> { return Object.entries(options).map(([key, text]) => ({ key, text })); }
</script>

<template>
  <div class="course-preview" :class="[`theme-${theme}`, { 'focus-reading': focusMode && theme === 'fusion' }]" :data-theme="theme" :style="{ '--lesson-size': `${fontSize}px` }">
    <a class="skip-link" href="#lesson-title">跳到课程正文</a>
    <div v-if="theme !== 'fusion'" class="proposal-bar">
      <span class="proposal-label">原稿对照 <span>当前方向：A × C 融合</span></span>
      <nav aria-label="切换视觉方案"><a v-for="option in themeOptions" :key="option.id" :href="locationFor(currentId, option.id)" :aria-current="theme === option.id ? 'page' : undefined" @click.prevent="setTheme(option.id)">{{ option.name }}</a></nav>
      <span class="proposal-status">仅本地候选 · 未发布</span>
    </div>

    <header class="site-masthead">
      <a class="brand" :href="locationFor('OS408-OV-L01')" @click.prevent="selectLesson('OS408-OV-L01')"><span class="brand-mark">OS<span>·</span></span><span class="brand-name">操作系统<br><small>{{ direction.English }}</small></span></a>
      <nav class="masthead-links" aria-label="本课快捷入口"><span v-if="theme === 'fusion'" class="fusion-motto">读懂一个机制，亲手走通一次。</span><template v-else><a href="#mechanism">理解机制</a><a href="#worked">推导例题</a><a href="#practice">做题检验 <span>↗</span></a></template></nav>
      <span class="reading-count">{{ readIds.size }}<small> / 42 已读标记</small></span>
    </header>
    <aside v-if="storageNote" class="preview-notice" role="status"><p>{{ storageNote }}</p><button type="button" @click="storageNote = ''">知道了</button></aside>

    <div class="course-layout">
      <aside class="course-navigation" :class="{ 'is-open': navigationOpen }" aria-label="全课程目录">
        <button class="mobile-catalog" type="button" :aria-expanded="navigationOpen" aria-controls="course-catalog" @click="navigationOpen = !navigationOpen">{{ String(module.order).padStart(2, '0') }} / {{ module.title }} <span>{{ navigationOpen ? '收起 −' : '目录 +' }}</span></button>
        <div id="course-catalog" class="catalog-body">
          <p class="eyebrow">THE CURRICULUM <span>08 / 42</span></p>
          <p class="catalog-intro">从机制出发，<br>把知识连成系统。</p>
          <label v-if="theme === 'fusion'" class="catalog-search"><span>查找一课</span><input v-model="search" type="search" placeholder="例如：缺页、线程…" /><small>按课程或模块标题查找</small></label>
          <p v-if="!visibleModules.length" class="catalog-empty" role="status">没有匹配的课程。<button type="button" @click="search = ''">清空搜索</button></p>
          <details v-for="item in visibleModules" :key="item.id" :open="!!search.trim() || item.id === lesson.module_id" class="module-group">
            <summary><span>{{ String(item.order).padStart(2, '0') }}</span>{{ item.title }}</summary>
            <a v-for="unit in moduleLessons(item.id)" :key="unit.id" :href="locationFor(unit.id)" :aria-current="unit.id === currentId ? 'page' : undefined" @click.prevent="selectLesson(unit.id)"><span class="lesson-dot">{{ readIds.has(unit.id) ? '✓' : '·' }}</span>{{ unit.title }}</a>
          </details>
          <div class="catalog-footer"><span>课程重构 · V2</span><p>8 个模块 / 42 课<br>原创讲解与可追溯真题</p></div>
        </div>
      </aside>

      <main id="course-main" class="course-main">
        <section id="lesson-intro" class="lesson-hero">
          <div class="hero-copy">
            <p class="eyebrow"><span class="module-number">{{ String(module.order).padStart(2, '0') }}</span>{{ module.title }}</p>
            <h1 id="lesson-title" tabindex="-1"><template v-for="(part, index) in titleParts" :key="index"><span :class="{ 'title-phrase': titleParts.length > 1 && (part.length <= 9 || /^[\x00-\x7F]+$/.test(part)) }">{{ part }}{{ index < titleParts.length - 1 ? '、' : '' }}</span><wbr v-if="index < titleParts.length - 1" /></template></h1>
            <p class="hero-lead">{{ lesson.lead }}</p>
            <div class="hero-meta"><span>第 {{ lessonIndex + 1 }} / 42 课</span><span>建议 {{ lesson.estimated_minutes }} 分钟，含练习</span><span>模型 → 推导 → 迁移</span></div>
            <div class="hero-actions"><a class="hero-action" href="#mechanism">静下心，开始读 <span>↓</span></a><a v-if="theme === 'fusion'" class="hero-secondary" href="#worked">先试一次推演 ↗</a></div>
          </div>
          <div v-if="theme === 'folio'" class="folio-number" aria-hidden="true"><span>Chapter</span>{{ String(module.order).padStart(2, '0') }}<small>OPERATING<br>SYSTEMS</small></div>
          <div v-if="theme === 'lab'" class="lab-hero-object">
            <SchedulingTrace v-if="currentId === 'OS408-SC-L02'" />
            <div v-else class="lab-object-copy"><span class="object-ring" aria-hidden="true">{{ String(module.order).padStart(2, '0') }}</span><p>先预测，<br>再解释。</p><a href="#worked">用一个具体问题检验理解 →</a></div>
          </div>
          <aside v-if="theme === 'fusion'" class="fusion-hero-object" aria-label="本课探索入口">
            <div class="exploration-label"><span class="live-dot" aria-hidden="true"></span><span>把抽象，变成看得见的过程</span><button class="exploration-mobile-toggle" type="button" :aria-expanded="explorationOpen" aria-controls="exploration-content" @click="explorationOpen = !explorationOpen">{{ explorationOpen ? '收起 −' : '探索 +' }}</button></div>
            <div id="exploration-content" class="exploration-body" :class="{ 'is-expanded': explorationOpen }">
              <SchedulingTrace v-if="currentId === 'OS408-SC-L02'" compact />
              <template v-else><span class="exploration-number" aria-hidden="true">{{ String(module.order).padStart(2, '0') }}</span><p class="exploration-goal">{{ lesson.goals[0] }}</p><div class="exploration-path"><span>看条件</span><i aria-hidden="true">→</i><span>找机制</span><i aria-hidden="true">→</i><span>验结论</span></div><a href="#worked">从这道例题出发 <span>↗</span></a></template>
            </div>
          </aside>
        </section>

        <div v-if="theme === 'fusion'" class="reading-toolbar">
          <nav aria-label="阅读路线"><a v-for="(section, index) in readingSections" :key="section.id" :href="`#${section.id}`" :aria-current="activeSection === section.id ? 'location' : undefined" @click="activeSection = section.id"><span>0{{ index + 1 }}</span>{{ section.label }}</a></nav>
          <button id="reading-settings-toggle" class="reading-settings-toggle" type="button" aria-label="阅读设置" aria-controls="reading-settings" :aria-expanded="settingsOpen" @click="settingsOpen = !settingsOpen">Aa</button>
          <div id="reading-settings" class="reading-tools" :class="{ 'is-open': settingsOpen }"><button type="button" class="focus-toggle" :aria-pressed="focusMode" @click="focusMode = !focusMode">{{ focusMode ? '退出专注' : '专注阅读' }}</button><div class="font-controls" aria-label="正文字号"><button type="button" aria-label="缩小正文字号" :disabled="fontSize === 16" @click="changeFont(-2)">A−</button><button type="button" aria-label="增大正文字号" :disabled="fontSize === 20" @click="changeFont(2)">A＋</button></div></div>
        </div>

        <div class="lesson-content-grid">
          <article class="lesson-prose">
            <section id="mechanism" class="mechanism-section">
              <div class="section-heading"><span>01</span><h2>把机制讲清楚</h2><small>UNDERSTAND</small></div>
              <p v-for="(paragraph, index) in lesson.paragraphs" :key="`${currentId}-${index}`">{{ paragraph }}</p>
              <div v-if="lesson.table" class="course-table-wrap" role="region" tabindex="0" :aria-label="lesson.table.title">
                <table><caption>{{ lesson.table.title }}</caption><thead><tr><th v-for="header in lesson.table.headers" :key="header" scope="col">{{ header }}</th></tr></thead><tbody><tr v-for="(row, index) in lesson.table.rows" :key="index"><td v-for="(cell, cellIndex) in row" :key="cellIndex">{{ cell }}</td></tr></tbody></table>
              </div>
              <div v-if="lesson.algorithm" class="algorithm-block"><h3>{{ lesson.algorithm.title }}</h3><pre><code>{{ lesson.algorithm.code }}</code></pre><small>教学伪代码，用来表达机制，不是可直接部署的并发实现。</small></div>
              <figure class="course-diagram">
                <div v-if="imageFailed" class="diagram-error" role="status"><p>插图暂时没有载入。下方说明仍可阅读。</p><button type="button" @click="imageFailed = false">重试插图</button></div>
                <a v-else :href="`${base}course-v2-assets/${lesson.diagram.path}`" target="_blank" rel="noopener noreferrer" :aria-label="`查看完整插图：${lesson.title}`"><picture><source media="(max-width: 700px)" :srcset="`${base}course-v2-assets/${lesson.diagram.mobile_path}`" /><img :src="`${base}course-v2-assets/${lesson.diagram.path}`" :alt="lesson.diagram.alt" loading="lazy" @error="imageFailed = true" /></picture></a>
                <figcaption><b>机制图</b>{{ lesson.diagram.caption }}<small>原创图示 · 可点开查看</small></figcaption>
              </figure>
            </section>

            <section id="worked" class="worked-section">
              <div class="section-heading"><span>02</span><h2>沿着条件推导</h2><small>WORK THROUGH</small></div>
              <SchedulingTrace v-if="currentId === 'OS408-SC-L02' && theme !== 'lab' && theme !== 'fusion'" />
              <section v-for="(worked, workIndex) in workedList" :key="`${currentId}-worked-${workIndex}`" class="worked-problem">
                <h3>{{ workIndex ? '再换一个角度' : '先读题，保留每一个条件' }}</h3><p class="worked-prompt">{{ worked.problem }}</p>
                <div v-if="guided" class="worked-progress"><span>推演 {{ Math.min(stepsShown[workIndex] ?? 1, worked.steps.length) }} / {{ worked.steps.length }}</span><button type="button" @click="stepsShown[workIndex] = (stepsShown[workIndex] ?? 1) < worked.steps.length ? worked.steps.length : 1">{{ (stepsShown[workIndex] ?? 1) < worked.steps.length ? '一次展开' : '重新推演' }}</button></div>
                <ol class="worked-steps" aria-live="polite"><li v-for="(step, index) in worked.steps" v-show="!guided || index < (stepsShown[workIndex] ?? 1)" :key="index"><span>{{ String(index + 1).padStart(2, '0') }}</span><p>{{ step }}</p></li></ol>
                <button v-if="guided && (stepsShown[workIndex] ?? 1) < worked.steps.length" type="button" class="next-reason" @click="stepsShown[workIndex] = (stepsShown[workIndex] ?? 1) + 1">展开下一步推理 →</button>
                <p v-if="!guided || (stepsShown[workIndex] ?? 1) >= worked.steps.length" class="worked-conclusion"><strong>所以</strong>{{ worked.answer }}</p>
              </section>
              <section v-for="method in lesson.method_sections ?? []" :key="method.title" class="worked-problem">
                <h3>{{ method.title }}</h3>
                <p v-for="paragraph in method.paragraphs" :key="paragraph">{{ paragraph }}</p>
                <div v-if="method.table" class="course-table-wrap" role="region" tabindex="0" :aria-label="method.table.title">
                  <table><caption>{{ method.table.title }}</caption><thead><tr><th v-for="header in method.table.headers" :key="header" scope="col">{{ header }}</th></tr></thead><tbody><tr v-for="(row, index) in method.table.rows" :key="index"><td v-for="(cell, cellIndex) in row" :key="cellIndex">{{ cell }}</td></tr></tbody></table>
                </div>
                <p class="worked-prompt">{{ method.worked.problem }}</p>
                <ol class="worked-steps"><li v-for="(step, index) in method.worked.steps" :key="index"><span>{{ String(index + 1).padStart(2, '0') }}</span><p>{{ step }}</p></li></ol>
                <p class="worked-conclusion"><strong>所以</strong>{{ method.worked.answer }}</p>
                <aside class="model-boundary"><span>本方法的适用条件</span><p>{{ method.boundary }}</p></aside>
              </section>
              <aside class="model-boundary"><span>边界与反例</span><p>{{ lesson.boundary }}</p></aside>
            </section>

            <section id="practice" class="practice-section">
              <div class="section-heading"><span>03</span><h2>让理解接受检验</h2><small>TRY IT</small></div>
              <p class="practice-intro">先选择，再看依据。自测仅保存在本次浏览会话，切题、换课或刷新可继续；不上传服务器、不计正式成绩。关闭浏览会话后可能清空。</p>
              <p v-if="courseV2.exam_review_url" class="practice-intro"><a :href="courseV2.exam_review_url">打开按年真题题库 ↗</a> · 此处随课练习沿用44题旧核验台账，新增题在独立题库中审阅。</p>
              <div class="practice-switch" aria-label="题目类型"><button type="button" :aria-pressed="questionMode === 'original'" @click="setQuestionMode('original')">原创练习 <span>{{ lesson.practice.length }}</span></button><button type="button" :aria-pressed="questionMode === 'true'" @click="setQuestionMode('true')">历年真题 <span>{{ lesson.true_exams.length }}</span></button></div>
              <template v-if="question">
                <div class="question-toolbar"><label>选择题目 <select v-model.number="questionIndex"><option v-for="(item, index) in questions" :key="item.source_id" :value="index">{{ index + 1 }} / {{ questions.length }} · {{ questionMode === 'true' ? `${item.year}年第${item.exam_question_number}题` : item.difficulty }}</option></select></label><span>{{ questionMode === 'true' ? '历史双源核验台账 · 原创解析' : '原创题面 · 原创解析' }}</span></div>
                <FormativeCheckpoint :key="question.source_id" :id="question.source_id" :prompt="question.prompt" :options="choices(question.options)" :answer="question.standard_answer" :explanation="question.original_explanation.answer_logic" :analysis="question.original_explanation.option_analysis" :response="responseFor(question.source_id, question)" @change="saveResponse(question.source_id, question, $event)" />
                <div class="question-pagination"><button type="button" :disabled="questionIndex === 0" @click="questionIndex--">← 上一题</button><span>{{ questionIndex + 1 }} / {{ questions.length }}</span><button type="button" :disabled="questionIndex === questions.length - 1" @click="questionIndex++">下一题 →</button></div>
                <details v-if="question.verification_sources" class="question-sources"><summary>题面核验来源与日期</summary><ul><li v-for="source in question.verification_sources" :key="source.url"><a :href="source.url" target="_blank" rel="noopener noreferrer">{{ source.publisher }}</a><small> · {{ source.accessed_at }}</small></li></ul><p>本轮沿用原核验台账，不把旧核验日期写成本日重核。</p></details>
                <details v-if="question.original_transfer_question" class="transfer-question"><summary>再做一道原创迁移题</summary><FormativeCheckpoint :key="`${question.source_id}-transfer`" :id="`${question.source_id}-transfer`" :prompt="question.original_transfer_question.prompt" :options="choices(question.original_transfer_question.options)" :answer="question.original_transfer_question.standard_answer" :explanation="question.original_transfer_question.explanation" :response="responseFor(`${question.source_id}-transfer`, question.original_transfer_question)" @change="saveResponse(`${question.source_id}-transfer`, question.original_transfer_question, $event)" /></details>
              </template>
              <p v-else class="empty-question" role="status">这课还没有绑定已核验真题。不以相似练习冒充真题，可先完成原创练习。</p>
            </section>

            <section class="lesson-connections"><h2>把这一课接回知识网络</h2><p v-if="!lesson.prerequisites.length">这是课程起点，可以直接开始。</p><template v-else><p>如果推导还不顺，回到这些真正的前置概念：</p><a v-for="id in lesson.prerequisites" :key="id" :href="locationFor(id)" @click.prevent="selectLesson(id)">{{ titleOf(id) }} <span>↗</span></a></template></section>
            <footer class="lesson-bottom"><button type="button" class="mark-read" :aria-pressed="readIds.has(currentId)" @click="markRead">{{ readIds.has(currentId) ? '✓ 已标记读过 · 点击取消' : '标记这一课已读' }}</button><a v-if="courseV2.lessons[lessonIndex + 1]" :href="locationFor(courseV2.lessons[lessonIndex + 1]!.id)" @click.prevent="selectLesson(courseV2.lessons[lessonIndex + 1]!.id)">下一课：{{ courseV2.lessons[lessonIndex + 1]!.title }} →</a><p>已读标记仅是本机书签，不等于掌握或考试通过。</p></footer>
          </article>

          <aside class="lesson-rail" aria-label="本课目标与提纲">
            <div class="rail-sticky"><span class="eyebrow">THIS LESSON</span><h2>这一课之后</h2><ul><li v-for="goal in lesson.goals" :key="goal">{{ goal }}</li></ul><nav aria-label="本课提纲"><a href="#mechanism">01 / 机制</a><a href="#worked">02 / 推导</a><a href="#practice">03 / 检验</a></nav><p class="rail-note">不背孤立结论。<br>说出前提，才能迁移。</p></div>
          </aside>
        </div>
      </main>
    </div>
    <footer class="candidate-footer"><div><strong>{{ direction.name }}</strong><p>{{ direction.note }} · {{ direction.reference }}。</p><nav v-if="theme === 'fusion'" class="original-directions" aria-label="对照原稿"><span>对照原稿</span><a :href="locationFor(currentId, 'folio')" @click.prevent="setTheme('folio')">A · 书院</a><a :href="locationFor(currentId, 'lab')" @click.prevent="setTheme('lab')">C · 实验室</a></nav></div><p>本地课程预览 / 2026.10.02<br>不记录正式成绩 · 教师与真实学习效果仍待验证</p></footer>
  </div>
</template>
