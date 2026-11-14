<script setup lang="ts">
import { topicLabel } from "../learningLabels";
import { computed, ref, watch } from "vue";
import { RouterLink, useRoute } from "vue-router";
import { loadExam408, type Exam408 } from "../api";

const props = defineProps<{ accessToken: string; expectedVersion?: string | null; expectedBinding?: string | null }>();
const route = useRoute();
const expanded = ref(false);
const search = ref("");
const openChapters = ref(new Set<number>());
const catalog = ref<Exam408 | null>(null);
const loading = ref(false);
const error = ref(false);
let generation = 0;
const courseId = computed(() => typeof route.query.courseId === "string" ? route.query.courseId : "");
const showCatalog = computed(() => Boolean(courseId.value) && (route.name === "exam-408" || route.query.pathType === "exam_408" || route.name === "exam-408-training"));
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
    if (query && ![stage.chapter, stage.section_title, stage.objective, ...stage.points.map(point => point.name)].join(" ").toLocaleLowerCase().includes(query)) continue;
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
watch(() => route.fullPath, () => { expanded.value = false; });
</script>

<template>
  <aside class="fusion-navigation" aria-label="学习导航">
    <button class="fusion-mobile-catalog" type="button" :aria-expanded="expanded" aria-controls="fusion-navigation-body" @click="expanded = !expanded">学习目录 <span>{{ expanded ? '收起 −' : '展开 +' }}</span></button>
    <div id="fusion-navigation-body" class="fusion-navigation-body" :class="{ 'is-open': expanded }">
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
        <label class="fusion-catalog-search">查找一课<input v-model="search" type="search" placeholder="例如：缺页、线程…" /></label>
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
        <RouterLink class="fusion-catalog-return" :to="{ path: '/learn/408', query: courseQuery }">查看完整课程与历年真题 →</RouterLink>
      </template>
    </div>
  </aside>
</template>
