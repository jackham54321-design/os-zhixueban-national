<script setup lang="ts">
import { computed, defineAsyncComponent, inject, nextTick, onBeforeUnmount, ref, shallowRef } from "vue";
import type { ProcessThreadAssetState, ThreadId } from "../courseAssetBridge";
import type { ThreadStep } from "../a2/a2Schema";
import { motionEnabledKey } from "../uiPreferences";
import {
  applyProcessThreadAction, createInitialProcessThreadState, selectThread, THREAD_IDS,
  type ProcessThreadAction
} from "../visuals/processThreadEngine";

const unavailable = ref(false);
// The final-review iframe owns its simulation. Only standalone lessons step locally.
const props = defineProps<{ snapshot?: ProcessThreadAssetState }>();
const emit = defineEmits<{ control: [action: ThreadId | ProcessThreadAction | "reset"] }>();
const CourseAsset3D = defineAsyncComponent(async () => {
  try { return (await import("./CourseAsset3D.vue")).default; }
  catch { unavailable.value = true; return { render: () => null }; }
});
const motion = inject(motionEnabledKey, ref(true));
const local = shallowRef(createInitialProcessThreadState());
const state = computed(() => props.snapshot ?? local.value);
const transitioning = ref(false);
const processes = computed(() => (["P", "Q"] as const).map(id => ({
  id, shared: state.value.processes[id].shared,
  threads: THREAD_IDS.filter(t => t.startsWith(id)).map(t => ({
    id: t, ...(t === "P1" || t === "P2" ? state.value.processes.P.threads[t] : state.value.processes.Q.threads[t])
  }))
})));
const actions = { write: "写文稿", run: "执行一步", stack: "记便签" };
function select(thread: ThreadId) {
  if (props.snapshot) return emit("control", thread);
  if (!transitioning.value) local.value = selectThread(state.value, thread);
}
function explore(action: ProcessThreadAction) {
  if (props.snapshot) return emit("control", action);
  if (!transitioning.value) local.value = applyProcessThreadAction(state.value, action);
}
let generation = 0;
function reset() {
  if (props.snapshot) return emit("control", "reset");
  generation++;
  transitioning.value = false;
  local.value = createInitialProcessThreadState();
}
onBeforeUnmount(() => { generation++; });
async function play({ thread, action }: ThreadStep) {
  if (props.snapshot) return false;
  const current = ++generation;
  transitioning.value = true;
  if (state.value.step || state.value.selected !== thread) {
    local.value = selectThread(createInitialProcessThreadState(), thread);
    // The WebGL watcher must enqueue its zero-state draw before the step.
    await nextTick();
    await new Promise<void>(resolve => requestAnimationFrame(() => resolve()));
    if (current !== generation) return false;
  }
  local.value = applyProcessThreadAction(state.value, action);
  transitioning.value = false;
  return true;
}
defineExpose({ play, reset });
</script>

<template>
  <section class="workbench" aria-label="进程与线程实验台">
    <div class="pair" data-pt-2d-board :data-step="state.step" :data-selected="state.selected">
      <div v-for="proc in processes" :key="proc.id" class="process">
        <strong>进程 {{ proc.id }}</strong>
        <div class="shared">共享文稿 <b>{{ proc.shared }}</b></div>
        <button v-for="t in proc.threads" :key="t.id" :data-thread="t.id" type="button"
          :aria-pressed="state.selected === t.id" :disabled="transitioning" @click="select(t.id)">
          <strong>{{ t.id }} · {{ t.id.endsWith("1") ? "打字" : "保存" }}</strong>
          <span>PC {{ t.pc }} · 栈 {{ t.stack }}</span>
        </button>
      </div>
    </div>
    <p aria-live="polite">选中 {{ state.selected }} · 已操作 {{ state.step }} 步。点选线程，再试一个动作。</p>
    <div class="controls">
      <button v-for="(label, action) in actions" :key="action" type="button" :data-action="action"
        :disabled="transitioning" @click="explore(action)">{{ label }}</button>
      <button type="button" :disabled="transitioning" @click="reset">全部归零</button>
    </div>
    <p v-if="unavailable" role="status">当前设备暂时显示不了立体图，平面图的数字和操作完全一样。</p>
    <template v-else>
      <p>立体图 · 拖动转换视角，点选线程与平面图同步。</p>
      <CourseAsset3D :state="state" :active="true" :motion="motion" @lesson-action="select" @unavailable="unavailable = true" />
    </template>
  </section>
</template>

<style scoped>
.workbench { min-width:0; margin:20px 0; font-size:16px; color:#20274a; overflow-wrap:anywhere }
.pair { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:clamp(6px,2vw,16px) }
.process { background:#edf1ff; border:1px solid #d2dcff; border-radius:16px; padding:clamp(6px,2vw,14px); display:grid; gap:8px; text-align:center }
.process + .process { background:#f6f2e9; border-color:#e4dcc8 }
.shared { padding:5px; background:#dcf597; border-radius:8px }
.process button,.controls button { min-height:44px; background:white; border:1px solid #acb9e2; color:#233783; border-radius:10px; padding:8px 5px; cursor:pointer; font:inherit; white-space:normal }
.process button[aria-pressed=true] { background:#2845ce; color:#fff }
.process span { display:block; font-size:14px; font-variant-numeric:tabular-nums }
.controls { display:flex; flex-wrap:wrap; gap:8px }
.controls button { flex:1 1 95px }
.workbench p { margin:14px 0; font-size:15px; line-height:1.65 }
</style>
