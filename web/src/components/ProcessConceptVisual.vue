<script setup lang="ts">
import { computed, ref, useId } from "vue";
import { stateLabels, type ProcessState } from "../learningDemos";

const props = defineProps<{
  mode: "KP-02-039" | "KP-02-040" | "KP-02-041";
  activeState?: ProcessState;
  transition?: { from: ProcessState; to: ProcessState; label?: string } | null;
}>();

const valueP = ref(0);
const exited = ref(false);
const step = ref(0);
const steps = ["0 初始：A 运行中", "1 暂停 A，现场存入 PCB-A", "2 内核选中就绪的 B", "3 从 PCB-B 恢复装回 CPU"];
const cpu = ["进程 A · PC = 128", "内核保存现场 · 用户 PC 已保存", "内核调度 · 待装入 B 的 PC", "进程 B · PC = 256"];

const arrowId = useId();
const nodes = [
  { state: "ready", x: 92, y: 72 },
  { state: "running", x: 548, y: 72 },
  { state: "blocked", x: 320, y: 196 }
] as const;
const edges = [
  { from: "ready", to: "running", label: "调度选中", path: "M174 46 H462", x: 320, y: 33 },
  { from: "running", to: "ready", label: "时间片用完", path: "M466 94 H178", x: 320, y: 130 },
  { from: "running", to: "blocked", label: "等待 I/O 或事件", path: "M620 110 V188 Q620 212 596 212 H406", x: 512, y: 179 },
  { from: "blocked", to: "ready", label: "I/O 或事件完成", path: "M238 212 H44 Q20 212 20 188 V114", x: 128, y: 179 }
] as const;
const activeEdge = computed(() => edges.find(edge =>
  edge.from === props.transition?.from && edge.to === props.transition.to));
const currentState = computed(() => props.transition?.to ?? props.activeState);
</script>

<template>
  <figure class="concept" :data-concept="mode">
    <template v-if="mode === 'KP-02-039'">
      <figcaption>一份程序，两口独立锅</figcaption>
      <div class="panel source" data-disk>磁盘 · 静态程序文件（只读）</div>
      <svg class="fork" width="100%" height="36" aria-hidden="true">
        <line x1="50%" x2="50%" y2="12" />
        <line x1="25%" x2="75%" y1="12" y2="12" />
        <g v-for="x in ['25%', '75%']" :key="x">
          <line :x1="x" :x2="x" y1="12" y2="32" />
          <svg :x="x" width="16" height="36" overflow="visible"><path d="M-6 26 L0 32 L6 26" /></svg>
        </g>
      </svg>
      <div class="pair">
        <div class="panel" data-process="P" :class="{ highlight: valueP && !exited, exited }">
          <strong>进程 P</strong>
          <span>独立内存空间</span>
          <b>当前数值：{{ exited ? '—' : valueP }}</b>
          <span>{{ exited ? '已退出' : '运行中' }}</span>
        </div>
        <div class="panel" data-process="Q">
          <strong>进程 Q</strong>
          <span>独立内存空间</span>
          <b>当前数值：0</b>
          <span>运行中</span>
        </div>
      </div>
      <div class="controls">
        <button type="button" class="primary" :disabled="exited" @click="valueP++">在 P 里输入 +1</button>
        <button type="button" :disabled="exited" @click="exited = true">关闭进程 P</button>
        <button type="button" @click="valueP = 0; exited = false">重置演示</button>
      </div>
      <div aria-live="polite">
        {{ exited ? 'P 退出，Q 仍运行，文件完好。' : valueP
          ? `只有 P 变为 ${valueP}，Q 和文件不变。` : 'P 和 Q 各自从 0 开始。' }}
      </div>
    </template>

    <template v-else-if="mode === 'KP-02-040'">
      <figcaption>单核 CPU 切换：<span>先存 PCB-A，再读 PCB-B</span></figcaption>
      <div aria-live="polite" aria-atomic="true">
        <div class="panel source" :class="{ highlight: step === 0 || step === 3 }" data-cpu>
          <strong>单核 CPU</strong>{{ cpu[step] }}
        </div>
        <div class="pair transfers">
          <span :class="{ selected: step === 1 }">↓ 保存 A</span>
          <span :class="{ selected: step >= 2 }">{{ step === 2 ? "选中 B" : "↑ 恢复 B" }}</span>
        </div>
        <div class="kernel">
          <strong>操作系统内核区</strong><span>（用户进程不可直接改写）</span>
          <div class="pair">
            <div class="panel" data-pcb="A" :class="{ highlight: step === 1 }">
              <strong>PCB-A 档案卡</strong>
              <span>{{ step === 0 ? "运行中" : "就绪" }}</span>
              <b>{{ step === 0 ? "PC 在 CPU 中" : "PC = 128" }}</b>
            </div>
            <div class="panel" data-pcb="B" :class="{ highlight: step >= 2 }">
              <strong>PCB-B 档案卡</strong>
              <span>{{ step === 3 ? "运行中" : step === 2 ? "就绪 · 已选中" : "就绪" }}</span>
              <b>PC = 256</b>
            </div>
          </div>
        </div>
      </div>
      <div class="steps" role="group" aria-label="选择切换步骤">
        <button v-for="(label, i) in steps" :key="label" type="button"
          :aria-current="step === i ? 'step' : undefined" @click="step = i">{{ label }}</button>
      </div>
      <div class="controls">
        <button type="button" class="primary" :disabled="step === 3" @click="step++">下一步</button>
        <button type="button" @click="step = 0">重置</button>
      </div>
    </template>

    <template v-else>
      <figcaption>三态流转实时图</figcaption>
      <svg class="states" viewBox="0 0 640 240" role="img" aria-label="调度选中，就绪转运行。时间片用完，运行转就绪。等待 I/O 或事件，运行转阻塞。I/O 或事件完成，阻塞转就绪。">
        <defs>
          <marker v-for="kind in ['normal', 'active']" :id="arrowId + kind" :key="kind"
            markerUnits="userSpaceOnUse" markerWidth="20" markerHeight="20" refX="18" refY="10" orient="auto">
            <path d="M0 0 L20 10 L0 20 Z" :fill="kind === 'active' ? '#2845ce' : '#465078'" />
          </marker>
        </defs>
        <g v-for="edge in edges" :key="edge.label" :data-edge="edge.from + '-' + edge.to" :class="{ active: edge === activeEdge }">
          <path :d="edge.path" :marker-end="`url(#${arrowId}${edge === activeEdge ? 'active' : 'normal'})`" />
          <text :x="edge.x" :y="edge.y">{{ edge.label }}</text>
        </g>
        <g v-for="node in nodes" :key="node.state" :data-state="node.state" :class="{ active: node.state === currentState }">
          <rect :x="node.x - 82" :y="node.y - 38" width="164" height="76" rx="18" />
          <text :x="node.x" :y="node.y + 11">{{ stateLabels[node.state] }}态</text>
        </g>
      </svg>
      <div v-if="currentState" class="reading" aria-live="polite">
        <template v-if="activeEdge">{{ stateLabels[activeEdge.from] }}态 · {{ transition?.label || activeEdge.label }} → {{ stateLabels[currentState] }}态</template>
        <template v-else-if="transition">{{ stateLabels[currentState] }}态 · 状态不变</template>
        <template v-else>起点 · {{ stateLabels[currentState] }}态</template>
      </div>
      <div class="legend">没有「阻塞 → 运行」直连线：事件完成后必须先回就绪态排队</div>
    </template>
  </figure>
</template>

<style scoped>
.concept {
  container-type:inline-size; margin:20px 0; padding:clamp(14px,3vw,26px);
  border:1px solid #dfe3f0; border-radius:18px; background:#fff;
  font-size:clamp(15px,2vw,17px); line-height:1.55; text-align:center;
  color:#1e233b; overflow-wrap:anywhere;
}
figcaption { font-size:1.12em; font-weight:700; margin-bottom:16px; text-wrap:balance }
figcaption span { display:inline-block }
.panel { display:grid; place-content:center; padding:10px 4px; border:1px solid #bdc6eb; border-radius:12px; background:white }
.panel strong, .reading { color:#2845ce; font-weight:700 }
.panel b { font-variant-numeric:tabular-nums }
.source { background:#f1f4ff; font-weight:600 }
.highlight { background:#e6ebfe; border-color:#2845ce; box-shadow:inset 0 0 0 1px #2845ce }
.exited { background:#fafbff; border-style:dashed }
.pair { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:8px }
.fork { display:block; fill:none; stroke:#2845ce; stroke-width:2.5 }
.controls { display:flex; flex-wrap:wrap; gap:8px; margin-top:14px }
.concept button {
  flex:1 1 auto; min-width:0; min-height:44px; padding:8px 12px; font:inherit; font-weight:600;
  color:#1e233b; background:white; border:1px solid #b2bfe9; border-radius:10px;
  cursor:pointer; white-space:normal; overflow-wrap:anywhere;
}
.concept button:hover:enabled { border-color:#2845ce; box-shadow:0 2px 0 #b2bfe9 }
.concept button.primary, .concept button[aria-current] { background:#2845ce; color:white; border-color:#2845ce }
.concept button:disabled { opacity:1; cursor:default; color:#555d75; background:#f1f2f8; border-color:#d5d8eb }
.controls + div, .legend { margin-top:12px }
.transfers { margin-block:6px; color:#465078 }
.transfers span { padding:4px; border-radius:8px }
.selected { background:#2845ce; color:white; font-weight:700 }
.kernel { background:#f1f4ff; border:2px solid #2845ce; border-radius:14px; padding:10px }
.kernel > span { display:inline-block; font-size:.9em }
.kernel .pair { margin-top:10px }
.steps { display:grid; gap:6px; margin-top:16px; grid-template-columns:repeat(2,minmax(0,1fr)) }
.steps button { text-align:left; font-size:.94em }
@container (max-width: 490px) {
  .steps { grid-template-columns:1fr }
  .kernel { padding:8px 5px }
  .kernel > span { display:block }
}
.states { width:100%; display:block; margin:0 auto 12px; max-width:560px }
.states text { text-anchor:middle; fill:#1e233b; font-size:28px; font-weight:600 }
[data-edge] path { fill:none; stroke:#465078; stroke-width:4 }
[data-edge].active path { stroke:#2845ce; stroke-width:8 }
[data-edge].active text { fill:#2845ce; font-weight:800; stroke:#e6ebfe; stroke-width:8; paint-order:stroke }
[data-state] rect { fill:#f1f4ff; stroke:#6471a7; stroke-width:3 }
[data-state] text { font-size:34px; font-weight:700 }
[data-state].active rect { fill:#e6ebfe; stroke:#2845ce; stroke-width:6 }
.legend { padding:8px 12px; border-radius:10px; background:#fafbff; text-align:left }
</style>
