<script setup lang="ts">
import { computed, inject, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, watch, type Component } from "vue";
import { motionEnabledKey } from "../uiPreferences";
import copy from "../data/courseAssetCopy.json";
import { checkBuildVersion } from "../routeRecovery";
import type { BridgePlayback, CopyPlayback, FaultPlayback, IoPlayback, LinkingPlayback } from "../visuals/courseAssetModels";
import { COURSE_ASSET_CONTROL, bridgeAssetKey, ownCourseAssetFrame, parseCourseAssetState,
  type CourseAssetAction, type CourseAssetState, type CourseAssetTopic, type StorageLevel, type ThreadId } from "../courseAssetBridge";

const props = defineProps<{ topic: CourseAssetTopic; sourceRoot: HTMLElement | null }>();
const open = ref(false), failed = ref(false);
const scene = shallowRef<Component | null>(null), state = shallowRef<CourseAssetState | null>(null);
const motion = inject(motionEnabledKey, ref(true));
const partition = computed(() => state.value?.topic === "partition-homework" ? state.value : null);
const buffer = computed(() => state.value?.topic === "buffering-basics" ? state.value : null);
const paging = computed(() => state.value?.topic === "address-homework" ? state.value : null);
const linked = computed(() => state.value?.topic === "file-linked" ? state.value : null);
const hierarchy = computed(() => state.value?.topic === "storage-hierarchy" ? state.value : null);
const threads = computed(() => state.value?.topic === "process-thread" ? state.value : null);
const io = computed(() => state.value?.topic === "io-control" ? state.value : null);
const fault = computed(() => state.value?.topic === "page-fault-interrupt" ? state.value : null);
const linking = computed(() => state.value?.topic === "linking-modes" ? state.value : null);
const linkingPlayback = shallowRef<LinkingPlayback | null>(null);
const linkingSyncing = ref(false);
function updateLinkingPlayback(value: LinkingPlayback | null): void {
  linkingSyncing.value = false;
  linkingPlayback.value = value;
}
const pendingLinking = computed(() => {
  const s=linking.value,p=linkingPlayback.value;
  return open.value && !failed.value && s?.visible && p && s.mode === p.mode && s.step === p.step ? p : null;
});
const linkingModes=[{id:"static",label:"静态链接"},{id:"load",label:"装入时"},{id:"runtime",label:"运行时"}] as const;
const bridge = computed(() => state.value?.topic === "bridge" ? state.value : null);
const bridgePlayback=shallowRef<BridgePlayback|null>(null),bridgeSyncing=ref(false),bridgeLimit=ref(3);
const bridgeModes=[{id:"one",label:"① 全桥仅1人"},{id:"same",label:"② 同向最多N人"},{id:"asym",label:"③ 南北容量不同"}] as const;
const pendingBridge=computed(()=>bridge.value?.visible && bridgePlayback.value?.key===bridgeAssetKey(bridge.value) ? bridgePlayback.value : null);
function updateBridgePlayback(value:BridgePlayback|null):void {
  if(value && (!bridge.value || value.key!==bridgeAssetKey(bridge.value)))return;
  bridgeSyncing.value=false;bridgePlayback.value=value;
}
function applyBridgeLimit():void {
  const actions=["N1","N2","N3","N4","N5"] as const;
  if(Number.isInteger(bridgeLimit.value) && bridgeLimit.value>=1 && bridgeLimit.value<=5)control(actions[bridgeLimit.value-1]!);
}
const faultPlayback = shallowRef<FaultPlayback | null>(null);
const pendingFault = computed(() => {
  const s=fault.value,p=faultPlayback.value;
  return open.value && !failed.value && s?.visible && s.phase === 'ready' && p
    && p.mode === s.mode && p.step === s.step && p.page === s.activePage && s.residentPages.includes(p.page) ? p : null;
});
const displayedFaultPages = computed(() => fault.value?.residentPages.filter(page=>page !== pendingFault.value?.page) ?? []);
const threadIds = ["P1","P2","Q1","Q2"] as const;
const threadCurrent = computed(() => {
  const s = threads.value;
  return s ? {P1:s.processes.P.threads.P1,P2:s.processes.P.threads.P2,
    Q1:s.processes.Q.threads.Q1,Q2:s.processes.Q.threads.Q2}[s.selected] : null;
});
const processCurrent = computed(() => threads.value && (threads.value.selected[0] === "P" ? threads.value.processes.P : threads.value.processes.Q));
const ioPlayback = shallowRef<IoPlayback | null>(null);
const ioDelivered = computed(() => {
  const s = io.value, p = ioPlayback.value;
  return open.value && !failed.value && s?.visible && p && p.mode === s.mode && p.step === s.step
    && Number.isInteger(p.delivered) && p.delivered >= 0 && p.delivered <= s.transferred ? p.delivered : s?.transferred ?? 0;
});
const ioModes = [{id:"direct",label:"程序直接控制"},{id:"interrupt",label:"中断控制"},
  {id:"dma",label:"DMA控制"},{id:"channel",label:"通道控制"}] as const;
const copyPlayback = shallowRef<CopyPlayback | null>(null);
const levelNames: Record<StorageLevel, string> = { disk: "外存", memory: "主存", cache: "Cache", register: "寄存器" };
// Presentation only. The original iframe remains the sole writer of lesson state.
const activeCopy = computed(() => {
  const lesson = hierarchy.value, playing = copyPlayback.value;
  return open.value && !failed.value && lesson?.visible && lesson.step > 0 && playing && lesson.mode === playing.mode
    && lesson.step === playing.step && lesson.route[lesson.step] === playing.target
    ? { source: lesson.route[lesson.step - 1]!, target: playing.target } : null;
});
const intros: Record<CourseAssetTopic, string> = { "partition-homework": copy.partition_intro, "buffering-basics": copy.buffer_intro,
  "address-homework": copy.paging_intro, "file-linked": copy.linked_intro, "storage-hierarchy": copy.hierarchy_intro,
  "process-thread": "只操作一件事：同进程的线程共享资源，却有各自执行进度和栈。",
  "io-control": "观察同一份4单位输入任务：CPU什么时候等待、什么时候能做别的，以及数据真正由谁搬。",
  "page-fault-interrupt": "按步骤区分缺页异常、调页I/O、就绪、调度与重试，再和一次普通外部中断对照。",
  "linking-modes": "主模块A会调用B，但备用模块C在本例始终不会被调用。观察调用关系何时接上、哪些模块被装入。",
  "bridge": "①全桥仅一人；②同方向最多N人；③南→北最多N人，北→南仅一人。" };
const intro = computed(() => intros[props.topic]);
const requiresReadyScene = computed(() => ["file-linked","storage-hierarchy","process-thread","io-control","page-fault-interrupt","linking-modes","bridge"].includes(props.topic));
const canInspect = computed(() => (!paging.value || paging.value.mode === "paging") && (!requiresReadyScene.value || state.value?.visible));
let owner: Window | null = null, generation = 0;
let timeout: ReturnType<typeof setTimeout> | undefined;
function requestState(): void {
  for (const frame of props.sourceRoot?.querySelectorAll<HTMLIFrameElement>("iframe.supplemental-html-demo") ?? []) {
    // The lesson owns the simulation. Opening the 3D surface never submits its quiz.
    frame.contentWindow?.postMessage({ type: COURSE_ASSET_CONTROL, topic: props.topic, action: "request", explore: open.value }, "*");
  }
}
function receive(event: MessageEvent): void {
  const source = ownCourseAssetFrame(props.sourceRoot, event.source);
  if (!source) return;
  const value = parseCourseAssetState(event.data, props.topic);
  if (value) {
    if(value.topic==="bridge"){
      if(bridge.value && value.visible && open.value && scene.value && bridgeAssetKey(bridge.value)!==bridgeAssetKey(value))bridgeSyncing.value=true;
      if(!bridge.value || bridge.value.limit!==value.limit || bridge.value.mode!==value.mode)bridgeLimit.value=value.limit;
      if(!value.visible || !bridge.value || bridgeAssetKey(bridge.value)!==bridgeAssetKey(value))bridgePlayback.value=null;
      if(!value.visible)bridgeSyncing.value=false;
    }else{bridgePlayback.value=null;bridgeSyncing.value=false;}
    if (value.topic === "linking-modes" && linking.value && value.visible && open.value && scene.value
      && (linking.value.mode !== value.mode || linking.value.step !== value.step)) linkingSyncing.value = true;
    if (value.topic !== "linking-modes" || !value.visible) linkingSyncing.value = false;
    if (value.topic !== "linking-modes" || linking.value?.mode !== value.mode
      || linking.value?.step !== value.step || !value.visible) linkingPlayback.value = null;
    if (value.topic !== "page-fault-interrupt" || fault.value?.mode !== value.mode
      || fault.value?.step !== value.step || !value.visible) faultPlayback.value = null;
    if (value.topic !== "io-control" || io.value?.mode !== value.mode
      || io.value?.step !== value.step || !value.visible) ioPlayback.value = null;
    if (value.topic !== "storage-hierarchy" || hierarchy.value?.mode !== value.mode
      || hierarchy.value?.step !== value.step || !value.visible) copyPlayback.value = null;
    owner = source; state.value = value;
  }
}
function loaded(event: Event): void { if (event.target instanceof HTMLIFrameElement) requestState(); }
function control(action: CourseAssetAction): void {
  if (!state.value?.visible || !owner || ownCourseAssetFrame(props.sourceRoot, owner) !== owner) return;
  owner.postMessage({ type: COURSE_ASSET_CONTROL, topic: props.topic, action }, "*");
}
function selectThread(action: CourseAssetAction): void {
  if (threads.value && threadIds.includes(action as ThreadId)) control(action);
}
function checkVersion(): void { window.dispatchEvent(new Event(checkBuildVersion)); }
async function setOpen(show: boolean): Promise<void> {
  open.value = show; const current = ++generation;
  copyPlayback.value = null;
  ioPlayback.value = null;
  faultPlayback.value = null;
  linkingPlayback.value = null;
  linkingSyncing.value = false;
  bridgePlayback.value=null;bridgeSyncing.value=false;
  clearTimeout(timeout);
  if (!open.value) { scene.value = null; requestState(); return; }
  checkVersion();
  failed.value = false; requestState();
  timeout = setTimeout(() => { if (generation === current && (!scene.value || !state.value)) failed.value = true; }, 15000);
  try {
    const component = (await import("./CourseAsset3D.vue")).default;
    if (generation === current && open.value && !failed.value) scene.value = component;
  } catch { if (generation === current) { failed.value = true; checkVersion(); } }
}
// Start on the lesson page only. A late import must not reopen a closed view.
onMounted(() => { void setOpen(true); });
watch(() => props.sourceRoot, (root, previous) => {
  previous?.removeEventListener("load", loaded, true);
  root?.addEventListener("load", loaded, true);
  void nextTick(requestState);
}, { immediate: true });
watch(() => props.topic, () => {
  generation++; clearTimeout(timeout); open.value = false; failed.value = false;
  scene.value = null; state.value = null; owner = null; void setOpen(true);
  copyPlayback.value = null;
  ioPlayback.value = null;
  faultPlayback.value = null;
  linkingPlayback.value = null;
  linkingSyncing.value = false;
  bridgePlayback.value=null;bridgeSyncing.value=false;
});
window.addEventListener("message", receive);
onBeforeUnmount(() => {
  generation++; clearTimeout(timeout); window.removeEventListener("message", receive);
  props.sourceRoot?.removeEventListener("load", loaded, true);
});
</script>

<template>
  <section class="course-asset" data-course-asset aria-label="三维实验台">
    <button class="asset-entry" type="button" :aria-expanded="open" @click="setOpen(!open)"><span>{{ open ? '收起三维模型' : copy.entry }}</span><span aria-hidden="true">{{ open ? '−' : '＋' }}</span></button>
    <div v-if="open" class="asset-body">
      <p v-if="!requiresReadyScene || state?.visible" class="asset-intro">{{ intro }}</p>
      <slot v-if="threads?.visible && $slots.workbench" name="workbench" :snapshot="threads" :control="control" />
      <p v-else-if="failed" class="asset-message" role="status">{{ copy.unavailable }}</p>
      <p v-else-if="!scene || !state" role="status">{{ copy.loading }}</p>
      <template v-else>
        <component v-if="canInspect" :is="scene" :state="state" :active="open && !failed" :motion="motion"
          @copy-playback="copyPlayback = $event" @io-playback="ioPlayback = $event" @fault-playback="faultPlayback = $event" @linking-playback="updateLinkingPlayback" @bridge-playback="updateBridgePlayback" @lesson-action="selectThread"
          @unavailable="failed = true; scene = null; copyPlayback = null; ioPlayback = null; faultPlayback = null; linkingPlayback = null; linkingSyncing = false; bridgePlayback = null; bridgeSyncing = false; checkVersion()" />
        <div class="asset-course-controls">
          <p v-if="!state.visible" class="asset-message">{{ copy.locked }}</p>
          <template v-if="partition">
            <p class="asset-step">第 {{ partition.step }} / 7 步</p>
            <div class="asset-actions"><button type="button" :disabled="!state.visible || partition.step === 0" @click="control('previous')">上一步</button><button type="button" :disabled="!state.visible || partition.step === 7" @click="control('next')">下一事件 →</button><button type="button" :disabled="!state.visible" @click="control('reset')">重来</button></div>
            <p class="asset-note">{{ copy.scale_hint }}</p>
          </template>
          <template v-else-if="buffer">
            <p class="asset-step">CPU已发送 {{ buffer.produced }} / 6 · 设备已处理 {{ buffer.consumed }} / 6 · 暂存 {{ buffer.queue.length }} / {{ buffer.capacity }}</p>
            <div class="asset-actions"><button type="button" :disabled="!state.visible" :aria-pressed="buffer.mode === 'buffered'" @click="control('buffered')">有缓冲</button><button type="button" :disabled="!state.visible" :aria-pressed="buffer.mode === 'unbuffered'" @click="control('unbuffered')">无缓冲</button></div>
            <div class="asset-actions"><button type="button" :disabled="!state.visible || buffer.produced === 6" @click="control('send')">CPU发送</button><button type="button" :disabled="!state.visible || buffer.consumed === 6" @click="control('consume')">设备处理</button><button type="button" :disabled="!state.visible" @click="control('reset')">重来</button></div>
            <p v-if="buffer.waiting === 'full'" class="asset-message" role="status">{{ copy.full }}</p>
            <p v-else-if="buffer.waiting === 'empty'" class="asset-message" role="status">{{ copy.empty }}</p>
          </template>
          <template v-else-if="paging">
            <button v-if="paging.mode === 'segment'" type="button" :disabled="!state.visible" @click="control('paging')">第2题：分页</button>
            <template v-else>
              <p class="asset-step">第 {{ paging.step }} / 4 步<span v-if="paging.step >= 2 && paging.paging"> · 页 {{ paging.paging.page }}<span v-if="paging.step >= 3"> → 框 {{ paging.paging.frame }}</span> · 偏移 {{ paging.paging.offset }} B</span><strong v-if="paging.result !== null"> · 物理地址 {{ paging.result }} B</strong></p>
              <div class="asset-actions"><button type="button" :disabled="!state.visible || paging.step === 0" @click="control('previous')">上一步</button><button type="button" :disabled="!state.visible || paging.step === 4" @click="control('next')">下一步 →</button><button type="button" :disabled="!state.visible" @click="control('reset')">重来</button></div>
            </template>
          </template>
          <template v-else-if="linked">
            <p v-if="state.visible" class="asset-step">逻辑块 {{ linked.traceIndex < 0 ? '—' : linked.traceIndex }} · 物理块 {{ linked.currentPhysical ?? '—' }} · 块内偏移 {{ linked.byteInBlock }} B · 磁盘I/O {{ linked.diskReads }} 次</p>
            <p v-if="state.visible" class="asset-note">链接表初始在{{ linked.tableResident ? '内存' : '磁盘' }}；目标数据{{ linked.targetRead ? '已读取' : '尚未读取' }}。</p>
            <div class="asset-actions"><button type="button" :disabled="!state.visible || linked.traceIndex >= linked.targetLogical || linked.targetRead" @click="control('next')">沿表下一块</button><button type="button" :disabled="!state.visible || linked.traceIndex !== linked.targetLogical || linked.targetRead" @click="control('read')">读取目标块</button><button type="button" :disabled="!state.visible" @click="control('reset')">重来</button></div>
          </template>
          <template v-else-if="hierarchy">
            <p v-if="state.visible" class="asset-step">第 {{ hierarchy.step }} / {{ hierarchy.route.length - 1 }} 步 · <template v-if="activeCopy">复制D：{{ levelNames[activeCopy.source] }} → {{ levelNames[activeCopy.target] }}</template><template v-else>CPU已取到D：{{ hierarchy.cpuReady ? '是' : '否' }}</template></p>
            <div class="asset-actions"><button type="button" :disabled="!state.visible" :aria-pressed="hierarchy.mode === 'first'" @click="control('first')">首次取用</button><button type="button" :disabled="!state.visible" :aria-pressed="hierarchy.mode === 'hit'" @click="control('hit')">缓存命中</button></div>
            <div class="asset-actions"><button type="button" :disabled="!state.visible || hierarchy.step === 0" @click="control('previous')">上一步</button><button type="button" :disabled="!state.visible || hierarchy.cpuReady" @click="control('next')">下一步 →</button><button type="button" :disabled="!state.visible" @click="control('reset')">重来</button></div>
          </template>
          <template v-else-if="threads">
            <p v-if="state.visible && threadCurrent && processCurrent" class="asset-step">当前线程 {{ threads.selected }} · PC {{ threadCurrent.pc }} · 自己的栈值 {{ threadCurrent.stack }} · 共享数据 {{ processCurrent.shared }}</p>
            <div class="asset-actions asset-switches"><button v-for="id in threadIds" :key="id" type="button" :disabled="!state.visible" :aria-pressed="threads.selected === id" @click="control(id)">{{ id[0] }} · 线程{{ id[1] }}</button></div>
            <div class="asset-actions"><button type="button" :disabled="!state.visible" @click="control('run')">执行一步</button><button type="button" :disabled="!state.visible" @click="control('write')">共享值 +1</button><button type="button" :disabled="!state.visible" @click="control('stack')">栈值 +1</button><button type="button" :disabled="!state.visible" @click="control('reset')">重来</button></div>
          </template>
          <template v-else-if="fault">
            <p v-if="state.visible" class="asset-step">第 {{ fault.step }} / {{ fault.totalSteps }} 步 · PC {{ fault.pc }} · 保存返回PC {{ fault.savedPC ?? '—' }} · P：{{ pendingFault ? '阻塞' : fault.processState }} · 已驻留 {{ displayedFaultPages.join('、') || '无' }}<template v-if="pendingFault"> · 等待外存I/O</template></p>
            <div class="asset-actions"><button type="button" :disabled="!state.visible" :aria-pressed="fault.mode === 'single'" @click="control('single')">一次缺页</button><button type="button" :disabled="!state.visible" :aria-pressed="fault.mode === 'double'" @click="control('double')">两次缺页</button><button type="button" :disabled="!state.visible" :aria-pressed="fault.mode === 'external'" @click="control('external')">外部中断</button></div>
            <div class="asset-actions"><button type="button" :disabled="!state.visible || fault.step === 0" @click="control('previous')">上一步</button><button type="button" :disabled="!state.visible || fault.completed" @click="control('next')">下一步 →</button><button type="button" :disabled="!state.visible" @click="control('reset')">重来</button></div>
          </template>
          <template v-else-if="bridge">
            <p v-if="state.visible" class="asset-step"><template v-if="bridgeSyncing">{{ copy.loading }}</template><template v-else-if="pendingBridge">{{ pendingBridge.direction==='SN'?'南→北':'北→南' }} {{ pendingBridge.kind==='enter'?'入桥':'离桥' }}</template><template v-else>桥上总人数 {{ bridge.inside.SN.length+bridge.inside.NS.length }} · {{ bridge.owner ? bridge.owner==='SN'?'南→北':'北→南' : '空桥' }} · bridge许可={{ bridge.bridge }}</template></p>
            <div class="asset-actions asset-switches bridge-modes"><button v-for="mode in bridgeModes" :key="mode.id" type="button" :disabled="!state.visible" :aria-pressed="bridge.mode===mode.id" @click="control(mode.id)">{{ mode.label }}</button></div>
            <div class="asset-actions bridge-limit"><label>参数 N <select v-model="bridgeLimit" :disabled="!state.visible||bridge.mode==='one'"><option v-for="n in 5" :key="n" :value="n">{{ n }}</option></select></label><button type="button" :disabled="!state.visible||bridge.mode==='one'" @click="applyBridgeLimit">应用N并重来</button></div>
            <div class="asset-actions asset-switches"><button type="button" :disabled="!state.visible" @click="control('enterSN')">南→北 入桥</button><button type="button" :disabled="!state.visible||bridge.inside.SN.length===0" @click="control('exitSN')">南→北 离桥</button><button type="button" :disabled="!state.visible" @click="control('enterNS')">北→南 入桥</button><button type="button" :disabled="!state.visible||bridge.inside.NS.length===0" @click="control('exitNS')">北→南 离桥</button></div>
            <div class="asset-actions"><button type="button" :disabled="!state.visible" @click="control('reset')">重来</button></div>
            <p v-if="state.visible&&!bridgeSyncing&&!pendingBridge" class="asset-message" role="status">{{ bridge.notice }}</p>
          </template>
          <template v-else-if="linking">
            <p v-if="state.visible" class="asset-step">第 {{ linking.step }} / {{ linking.totalSteps }} 步 · <template v-if="linkingSyncing">{{ copy.loading }}</template><template v-else-if="pendingLinking">{{ {link:'链接',load:'装入',call:'调用'}[pendingLinking.kind] }}：{{ pendingLinking.modules.join('、') }}</template><template v-else>已装入 {{ linking.loadedUnits }} 教学单位 · 链接：{{ linking.linkedTargets.join('、') || '尚未链接' }}</template></p>
            <div class="asset-actions"><button v-for="mode in linkingModes" :key="mode.id" type="button" :disabled="!state.visible" :aria-pressed="linking.mode === mode.id" @click="control(mode.id)">{{ mode.label }}</button></div>
            <div class="asset-actions"><button type="button" :disabled="!state.visible || linking.step === 0" @click="control('previous')">上一步</button><button type="button" :disabled="!state.visible || linking.completed" @click="control('next')">下一步 →</button><button type="button" :disabled="!state.visible" @click="control('reset')">重来</button></div>
            <p class="asset-note">A4 + B3 + C2 · 教学模块示意，不代表实际页面驻留量。</p>
          </template>
          <template v-else-if="io">
            <p v-if="state.visible" class="asset-step">第 {{ io.step }} / {{ io.totalSteps }} 步 · CPU：{{ io.cpuState }} · 数据搬运：{{ io.transferBy ?? '—' }} · 内存 {{ ioDelivered }} / 4</p>
            <div class="asset-actions asset-switches"><button v-for="mode in ioModes" :key="mode.id" type="button" :disabled="!state.visible" :aria-pressed="io.mode === mode.id" @click="control(mode.id)">{{ mode.label }}</button></div>
            <div class="asset-actions"><button type="button" :disabled="!state.visible || io.step === 0" @click="control('previous')">上一步</button><button type="button" :disabled="!state.visible || io.completed" @click="control('next')">下一步 →</button><button type="button" :disabled="!state.visible" @click="control('reset')">重来</button></div>
          </template>
        </div>
      </template>
    </div>
  </section>
</template>

<style scoped>
.course-asset{margin:0 0 20px;min-width:0;color:var(--ink,#243047)}.asset-entry{display:flex;align-items:center;justify-content:space-between;gap:16px;width:100%;min-height:50px;padding:12px 16px;border:1px solid var(--control-line,#9297a4);border-radius:12px;background:var(--lavender-soft,#f3efff);font:650 15px/1.5 var(--ui-font,sans-serif);color:inherit;cursor:pointer}.asset-body{padding-top:14px}.asset-intro{font-size:15px;line-height:1.7;margin:0 0 12px}.asset-message{padding:10px 12px;border-radius:9px;background:var(--lime-soft,#f3f9d0);font-size:14px;line-height:1.7}.asset-step{font-size:14px;line-height:1.7;font-variant-numeric:tabular-nums;margin:12px 0 8px}.asset-note{font-size:12px;color:var(--muted,#5b6474);line-height:1.7}.asset-actions{display:flex;flex-wrap:wrap;gap:8px;margin-top:8px}.asset-actions button{min-height:44px;padding:8px 13px;border:1px solid var(--control-line,#9297a4);border-radius:9px;background:var(--panel,#fff);color:inherit;font:600 14px/1.5 var(--ui-font,sans-serif);cursor:pointer}.asset-actions button[aria-pressed=true]{background:var(--lime-soft,#f3f9d0)}.asset-actions button:disabled{opacity:.45;cursor:default}.course-asset button:focus-visible{outline:3px solid var(--accent,#354fda);outline-offset:3px}@media(max-width:480px){.asset-intro{font-size:14px}.asset-actions button{flex:1}}
@media(max-width:480px){.asset-switches{display:grid;grid-template-columns:repeat(2,minmax(0,1fr))}.asset-switches button{white-space:nowrap}}
.bridge-limit{align-items:center}.bridge-limit label{display:flex;gap:10px;align-items:center;font-size:14px}.bridge-limit select{min-height:44px;min-width:64px;border:1px solid var(--control-line,#9297a4);border-radius:9px;background:var(--panel,#fff);color:inherit;font:inherit;padding:6px 10px}.bridge-limit select:focus-visible{outline:3px solid var(--accent,#354fda);outline-offset:3px}@media(max-width:480px){.bridge-modes button:last-child{grid-column:1/-1}.bridge-limit label{flex:1}}
</style>
