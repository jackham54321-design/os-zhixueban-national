<script setup lang="ts">
import { topicLabel } from "../learningLabels";
import { computed, nextTick, onBeforeUnmount, ref, watch } from "vue";
import { studioEnabled, useMotionMode } from "../motionStudio";
import { matchesCourse } from "../courseSearch";
import { usePanelViewport } from "../panelViewport";
import { RouterLink, useRoute } from "vue-router";
import { loadExam408, type Exam408 } from "../api";

const props = defineProps<{ accessToken: string; expectedVersion?: string | null; expectedBinding?: string | null }>();
const route = useRoute();
const expanded = ref(false);
const search = ref("");
const mode = useMotionMode();
const compact = studioEnabled && typeof HTMLDialogElement !== "undefined"
  && typeof HTMLDialogElement.prototype.showModal === "function" ? window.matchMedia?.("(max-width: 700px)") : undefined;
const sheet = ref(compact?.matches ?? false);
const {style:sheetStyle,short:shortSheet}=usePanelViewport(computed(()=>sheet.value && expanded.value));
const container = ref<HTMLElement>();
const trigger = ref<HTMLButtonElement>();
const catalogSearch = ref<HTMLInputElement>();
function positionSearch() {
  if (!shortSheet.value || catalogSearch.value!==document.activeElement) return;
  const body = catalogSearch.value?.closest<HTMLElement>(".sheet-body");
  if(body && catalogSearch.value) {
    const top=body.getBoundingClientRect().top;
    const header=body.querySelector(".sheet-heading")?.getBoundingClientRect().height ?? 0;
    body.scrollTop += catalogSearch.value.getBoundingClientRect().top-top-header-6;
  }
}
watch(shortSheet,()=>{void nextTick(positionSearch)});
function dismiss() {
  if (sheet.value && container.value instanceof HTMLDialogElement && container.value.open) {
    container.value.close();
    trigger.value?.focus({preventScroll:true});
  }
  expanded.value = false;
}
function toggle() {
  if (expanded.value) { dismiss(); return; }
  if (sheet.value && container.value instanceof HTMLDialogElement) container.value.showModal();
  expanded.value = true;
  if (sheet.value) void nextTick(()=>{
    container.value?.querySelector<HTMLButtonElement>(".sheet-heading button")?.focus({preventScroll:true});
  });
}
function changeWidth() {
  dismiss();
  sheet.value = compact?.matches ?? false;
}
compact?.addEventListener("change",changeWidth);
onBeforeUnmount(()=>{ compact?.removeEventListener("change",changeWidth); dismiss(); });
function closeOnSelection(event: MouseEvent) {
  if (!sheet.value || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
  if ((event.target as Element)?.closest("a[href]")) dismiss();
}
function clearSearch(event:KeyboardEvent) {
  if (!search.value) return;
  event.preventDefault();
  search.value="";
}
const openChapters = ref(new Set<number>());
const catalog = ref<Exam408 | null>(null);
const loading = ref(false);
const error = ref(false);
let generation = 0;
const courseId = computed(() => typeof route.query.courseId === "string" ? route.query.courseId : "");
// The 408 landing page already owns the complete searchable catalog.
const showCatalog = computed(() => Boolean(courseId.value) && (route.name === "exam-408"
  ? !studioEnabled
  : route.query.pathType === "exam_408" || route.name === "exam-408-training"));
const versionChanged = computed(() => Boolean(catalog.value && (
  (props.expectedVersion && props.expectedVersion !== catalog.value.content_version_id) ||
  (props.expectedBinding && props.expectedBinding !== catalog.value.course_path_binding_id)
)));
const courseQuery = computed(() => courseId.value ? { courseId: courseId.value } : {});
const chapters = computed(() => {
  if (versionChanged.value) return [];
  const grouped = new Map<number, { order: number; title: string; stages: Exam408["stages"] }>();
  const query = search.value.trim().toLocaleLowerCase();
  for (const stage of [...(catalog.value?.stages ?? [])].sort((a, b) => a.chapter_order - b.chapter_order || a.stage_order - b.stage_order)) {
    const fields=[stage.chapter, stage.section_title, stage.objective, ...stage.points.map(point => point.name)];
    if (query && !(studioEnabled ? matchesCourse(query,fields) : fields.join(" ").toLocaleLowerCase().includes(query))) continue;
    const chapter = grouped.get(stage.chapter_order) ?? { order: stage.chapter_order, title: stage.chapter, stages: [] };
    chapter.stages.push(stage);
    grouped.set(stage.chapter_order, chapter);
  }
  return [...grouped.values()];
});
watch([chapters, () => route.params.pointId], () => {
  openChapters.value = new Set(chapters.value.filter(chapter =>
    search.value.trim() || chapter.stages.some(stage => stage.points.some(point => point.source_id === route.params.pointId))
  ).map(chapter => chapter.order));
});
function rememberCatalogChapter(order: number, event: Event): void {
  const opened = new Set(openChapters.value);
  if ((event.target as HTMLDetailsElement).open) opened.add(order);
  else opened.delete(order);
  openChapters.value = opened;
}
function safePointLink(target: string): string | null {
  try {
    const url = new URL(target, window.location.origin);
    if (url.origin !== window.location.origin || !url.pathname.startsWith("/learn/points/") || url.searchParams.get("courseId") !== courseId.value || url.searchParams.get("pathType") !== "exam_408") return null;
    return url.pathname + url.search + url.hash;
  } catch { return null; }
}
async function refreshCatalog(): Promise<void> {
  const ownGeneration = ++generation;
  catalog.value = null; error.value = false;
  if (!showCatalog.value) { loading.value = false; return; }
  loading.value = true;
  try {
    const result = await loadExam408(props.accessToken, courseId.value);
    if (ownGeneration === generation) catalog.value = result;
  } catch {
    if (ownGeneration === generation) error.value = true;
  } finally {
    if (ownGeneration === generation) loading.value = false;
  }
}
watch(() => [props.accessToken, courseId.value, showCatalog.value] as const, refreshCatalog, { immediate: true });
watch(() => route.fullPath, dismiss);
watch([()=>props.accessToken,courseId],()=>{ search.value = ""; dismiss(); });
</script>

<template>
  <aside class="fusion-navigation" aria-label="学习导航">
    <button ref="trigger" class="fusion-mobile-catalog" type="button" :aria-expanded="expanded" :aria-haspopup="sheet?'dialog':undefined" aria-controls="fusion-navigation-body" @click="toggle">
      <svg v-if="sheet" viewBox="0 0 22 22" width="18" height="18" aria-hidden="true" fill="none" stroke="currentColor" stroke-linecap="round" stroke-width="1.8"><path d="M3 5h1m4 0h11M3 11h1m4 0h11M3 17h1m4 0h11"/></svg>
      学习目录 <span v-if="!sheet">{{ expanded ? '收起 −' : '展开 +' }}</span>
    </button>
    <component :is="sheet?'dialog':'div'" ref="container" :class="sheet?'catalog-sheet':'catalog-inline'" :style="sheetStyle"
      :aria-label="sheet?'学习目录':undefined" @cancel.prevent="dismiss" @click.self="sheet && dismiss()">
    <div id="fusion-navigation-body" class="fusion-navigation-body" :class="{ 'is-open': expanded, 'sheet-body':sheet, 'short-sheet':shortSheet, 'sheet-motion':sheet && mode==='immersive' }" @click="closeOnSelection">
      <header v-if="sheet" class="sheet-heading">
        <strong>学习目录</strong>
        <button type="button" aria-label="关闭学习目录" @click="dismiss">
          <svg viewBox="0 0 20 20" width="18" height="18" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round"><path d="m4 4 12 12M4 16 16 4"/></svg>
        </button>
      </header>
      <nav class="fusion-service-nav" aria-label="学习服务">
        <RouterLink :to="{ path: '/learn', query: courseQuery }">学习首页</RouterLink>
        <template v-if="courseId">
        <RouterLink :to="{ path: '/learn/record', query: courseQuery }">学习记录</RouterLink>
        <RouterLink :to="{ path: '/learn/mistakes', query: courseQuery }">错题与补学</RouterLink>
        <RouterLink :to="{ path: '/learn/history', query: courseQuery }">历次作答</RouterLink>
        </template>
        <p v-else>先在首页选择课程，再查看学习记录。</p>
      </nav>
      <nav v-if="courseId" class="fusion-path-nav" aria-label="课程路径">
        <RouterLink :to="{ path: '/learn/beginner', query: courseQuery }">初学路线</RouterLink>
        <RouterLink :to="{ path: '/learn/final', query: courseQuery }">期末复习</RouterLink>
        <RouterLink :to="{ path: '/learn/408', query: courseQuery }">408 考研</RouterLink>
      </nav>
      <template v-if="showCatalog">
        <label class="fusion-catalog-search">查找一课<input ref="catalogSearch" v-model="search" type="search" placeholder="例如：缺页、线程…" @focus="positionSearch" @keydown.esc="clearSearch" /></label>
        <p v-if="loading" role="status">正在读取课程目录…</p>
        <div v-else-if="error" role="alert"><p>目录暂时无法加载。</p><button class="secondary-action" type="button" @click="refreshCatalog">重试目录</button></div>
        <p v-else-if="versionChanged" role="status">课程版本已更新，请返回课程重新打开本课。</p>
        <p v-else-if="!chapters.length" role="status">没有匹配的课程。</p>
        <nav v-else aria-label="408 课程目录" class="fusion-curriculum">
          <details v-for="chapter in chapters" :key="chapter.order" class="fusion-chapter" :data-ui-key="`catalog-chapter-${chapter.order}`" :data-ui-transient="search.trim() ? '' : undefined" :data-course-id="courseId" :data-ui-version="catalog?.content_version_id" :open="openChapters.has(chapter.order)" @toggle="rememberCatalogChapter(chapter.order, $event)">
            <summary><h2><span>{{ String(chapter.order).padStart(2, '0') }}</span>{{ chapter.title }}</h2></summary>
            <ul>
              <template v-for="stage in chapter.stages" :key="stage.source_id">
                <li v-for="point in stage.points" :key="point.source_id">
                  <RouterLink v-if="safePointLink(point.target_url)" :to="safePointLink(point.target_url)!" :aria-current="route.params.pointId === point.source_id ? 'page' : undefined">{{ topicLabel(point.name) }}</RouterLink>
                </li>
              </template>
            </ul>
          </details>
        </nav>
        <RouterLink v-if="!studioEnabled" class="fusion-catalog-return" :to="{ path: '/learn/408', query: courseQuery }">查看完整课程与历年真题 →</RouterLink>
      </template>
    </div>
    </component>
  </aside>
</template>

<style scoped>
.catalog-inline{display:contents}
.fusion-navigation .catalog-sheet {
  box-sizing:border-box;position:fixed;inset:auto 0 calc(100dvh - var(--panel-height,100dvh) - var(--panel-top,0px));margin:0 auto;width:min(100%,540px);
  max-width:100%;max-height:90dvh;border:0;padding:0;border-radius:24px 24px 0 0;
  background:var(--paper,#faf9f4);color:var(--ink);overflow:hidden;box-shadow:0 -18px 64px #17182e21;
}
.catalog-sheet:not([open]){display:none}
.catalog-sheet::backdrop{background:#13152869}
:global(html:has(.catalog-sheet[open])){overflow:hidden}
.fresh-layout .system-fusion .access-page .fusion-navigation .catalog-sheet .sheet-body.is-open {
  display:block;position:static;margin:0;width:100%;box-sizing:border-box;
  padding:0 16px max(18px,env(safe-area-inset-bottom));border:0;border-radius:0;
  max-height:min(calc(var(--panel-height,100dvh) * .88),740px);overflow:auto;overscroll-behavior:contain;background:#faf9f4;
}
.sheet-heading{display:flex;align-items:center;justify-content:space-between;position:sticky;top:0;z-index:2;padding:11px 0 8px;background:#faf9f4}
.sheet-heading strong{font-size:20px;letter-spacing:-.02em}
.system-fusion .sheet-heading button {display:grid;place-items:center;width:44px;min-height:44px;background:white;border:1px solid #dfded8;color:#27283c;box-shadow:none;border-radius:14px;padding:0}
.system-fusion .sheet-body :is(.fusion-service-nav,.fusion-path-nav) {display:grid;gap:8px;padding:0;margin:0 0 10px;border:none}
.system-fusion .sheet-body .fusion-service-nav{grid-template-columns:repeat(2,minmax(0,1fr))}
.system-fusion .sheet-body .fusion-path-nav{grid-template-columns:repeat(3,minmax(0,1fr))}
.fresh-layout .system-fusion .sheet-body :is(.fusion-service-nav,.fusion-path-nav) a {
  display:flex;align-items:center;justify-content:center;min-height:48px;font-size:14px;
  padding:7px 3px;gap:7px;border:1px solid #e2e1d9;border-radius:13px;background:white;
}
.fresh-layout .system-fusion .sheet-body .fusion-path-nav a::before {
  content:"";width:9px;height:9px;border-radius:3px;background:#d9f45c;box-shadow:inset 0 0 0 1px #25263130;
}
.fresh-layout .system-fusion .sheet-body .fusion-path-nav a:nth-child(2)::before{background:#ffad8e}
.fresh-layout .system-fusion .sheet-body .fusion-path-nav a:nth-child(3)::before{background:#b7a4ff}
.fresh-layout .system-fusion .sheet-body :is(.fusion-service-nav,.fusion-path-nav) .router-link-exact-active{background:#e7edff;color:#2342bb;border-color:#b6c4f9}
.fresh-layout .system-fusion .sheet-body :is(.fusion-service-nav,.fusion-path-nav) a.router-link-exact-active::after{display:none}
.sheet-body .fusion-catalog-search {font-size:15px;margin:18px 0 10px}
.sheet-body .fusion-catalog-search input {min-height:46px;border-radius:12px;font-size:16px}
.sheet-body.short-sheet .fusion-catalog-search{margin-top:12px}
.sheet-body .fusion-chapter :is(a,summary),.sheet-body .fusion-catalog-return{min-height:44px;align-content:center;scroll-margin-top:70px}
@media(prefers-reduced-motion:no-preference){
  .catalog-sheet[open]:has(.sheet-motion){animation:slide-sheet .29s cubic-bezier(.16,.8,.22,1)}
  @keyframes slide-sheet{from{transform:translateY(25%)}}
}
</style>
