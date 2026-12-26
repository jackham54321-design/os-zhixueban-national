<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from "vue";
import { studioEnabled, useMotionMode } from "../motionStudio";
import { usePanelViewport } from "../panelViewport";
import { RouterLink, useRoute } from "vue-router";

const props = defineProps<{ accessToken: string; expectedVersion?: string | null; expectedBinding?: string | null }>();
const route = useRoute();
const expanded = ref(false);
const mode = useMotionMode();
const compact = studioEnabled && typeof HTMLDialogElement !== "undefined"
  && typeof HTMLDialogElement.prototype.showModal === "function" ? window.matchMedia?.("(max-width: 700px)") : undefined;
const sheet = ref(compact?.matches ?? false);
const {style:sheetStyle,short:shortSheet}=usePanelViewport(computed(()=>sheet.value && expanded.value));
const container = ref<HTMLElement>();
const trigger = ref<HTMLButtonElement>();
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
const courseId = computed(() => typeof route.query.courseId === "string" ? route.query.courseId : "");
const courseQuery = computed(() => courseId.value ? { courseId: courseId.value } : {});
watch(() => route.fullPath, dismiss);
watch([()=>props.accessToken,courseId],dismiss);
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
      </nav>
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
