<script setup lang="ts">
import { computed, inject, onBeforeUnmount, ref, watch } from "vue";
import { motionEnabledKey } from "../uiPreferences";

const props = withDefaults(defineProps<{ active?: boolean }>(), { active: true });
const motionEnabled = inject(motionEnabledKey, ref(true));
const destination = ref<"allowed" | "denied">("allowed");
const position = ref(0);
const playing = ref(false);
const stages = computed(() => destination.value === "allowed" ? [
  { role: "app", title: "应用先准备好视频", text: "剪辑软件处理画面、字幕与编码，准备把视频写进你选择的文件夹。" },
  { role: "os", title: "操作系统接到写入请求", text: "应用通过程序接口请求保存。操作系统检查路径和写入权限。" },
  { role: "hardware", title: "硬件执行写入", text: "CPU 执行相关程序指令，存储设备完成数据存取。" },
  { role: "app", title: "保存结果回到应用", text: "应用收到成功结果，再向你显示“保存完成”。视频内容仍由应用决定。" }
] : [
  { role: "app", title: "应用提出保存请求", text: "视频数据已经准备好，应用请求写入受限文件夹。" },
  { role: "os", title: "写入请求被拒绝", text: "这个文件夹没有授予应用写入权限。操作系统拒绝请求，存储设备不执行这次写入。" },
  { role: "app", title: "应用显示保存失败", text: "应用收到拒绝结果。选择有写入权限的文件夹后，可以重新保存。" }
]);
const stage = computed(() => stages.value[position.value]!);
let timer: ReturnType<typeof setTimeout> | undefined;
function stop(): void { clearTimeout(timer); playing.value = false; }
function advance(): void {
  if (position.value < stages.value.length - 1) position.value++;
  if (position.value === stages.value.length - 1) stop();
  else if (playing.value) timer = setTimeout(advance, 1600);
}
function play(): void {
  if (playing.value) { stop(); return; }
  if (position.value === stages.value.length - 1) position.value = 0;
  playing.value = true;
  timer = setTimeout(advance, 1600);
}
function move(delta: number): void { stop(); position.value += delta; }
watch(destination, () => { stop(); position.value = 0; });
watch(motionEnabled, enabled => { if (!enabled) stop(); });
watch(() => props.active, active => { if (!active) stop(); });
onBeforeUnmount(stop);
</script>

<template>
  <section class="save-video-demo" aria-label="保存视频推演">
    <h4>点下“保存”，谁来接棒？</h4>
    <div class="save-destinations" role="group" aria-label="选择保存位置">
      <button v-for="value in (['allowed', 'denied'] as const)" :key="value" type="button" :aria-pressed="destination === value" @click="destination = value">{{ value === 'allowed' ? '我的文件夹' : '受限文件夹' }}</button>
    </div>
    <div class="save-cast" aria-label="应用、操作系统与硬件的分工">
      <template v-for="(actor, index) in [{ id: 'app', name: '应用', job: '决定内容' }, { id: 'os', name: '操作系统', job: '管理与服务' }, { id: 'hardware', name: '硬件', job: '执行操作' }]" :key="actor.id">
        <span v-if="index" class="save-arrow" aria-hidden="true">→</span>
        <div class="save-actor" :class="{ active: stage.role === actor.id }">
          <span class="save-eyes" aria-hidden="true"><i></i><i></i></span><strong>{{ actor.name }}</strong><small>{{ actor.job }}</small>
        </div>
      </template>
    </div>
    <div class="save-explanation" aria-live="polite" aria-atomic="true"><span>{{ position + 1 }} / {{ stages.length }}</span><div><strong>{{ stage.title }}</strong><p>{{ stage.text }}</p></div></div>
    <div class="save-controls">
      <button type="button" :disabled="!motionEnabled" :aria-pressed="playing" @click="play">{{ playing ? '暂停' : position === stages.length - 1 ? '再看一遍' : '播放过程' }}</button>
      <div><button type="button" :disabled="position === 0" @click="move(-1)">上一步</button><button type="button" :disabled="position === stages.length - 1" @click="move(1)">下一步 →</button></div>
    </div>
  </section>
</template>

<style scoped>
/* file: lesson-01.css — replace Vue scoped CSS */
.save-video-demo,
.system-fusion .editorial-lab .save-video-demo{
  --ink:#243047;
  --blue:#2f4ed1;
  --teal:#087c67;
  --orange:#b35a13;
  --paper:#fffaf1;
  --line:#cbd3df;
  color:var(--ink);
  background:var(--paper);
  border:1.5px solid var(--line);
  border-radius:19px;
  padding:19px;
}
.save-video-demo *{box-sizing:border-box;min-width:0}
.save-video-demo h4{
  margin:0 0 16px;
  font-size:clamp(19px,3vw,24px);
  line-height:1.35;
}
.save-video-demo button{
  min-height:44px;
  padding:9px 13px;
  border:1.5px solid var(--line);
  border-radius:11px;
  background:white;
  color:var(--ink);
  font:inherit;
  font-size:14px;
  font-weight:750;
  cursor:pointer;
  overflow-wrap:anywhere;
  transition:background-color 220ms,border-color 220ms,
    color 220ms;
}
.save-video-demo button:focus-visible{
  outline:3px solid #91a5ff;
  outline-offset:3px;
}
.save-video-demo button:disabled{
  opacity:.48;
  cursor:default;
}
.save-destinations,.save-controls,
.save-controls>div{
  display:flex;
  flex-wrap:wrap;
  gap:9px;
}
.save-destinations button[aria-pressed=true]{
  color:white;
  background:var(--blue);
  border-color:var(--blue);
}
.save-cast{
  display:flex;
  align-items:center;
  justify-content:center;
  gap:9px;
  padding:24px 0;
}
.save-actor{
  --actor:#2f4ed1;
  --wash:#edf1ff;
  display:flex;
  flex:1;
  min-width:0;
  max-width:170px;
  flex-direction:column;
  align-items:center;
  justify-content:center;
  gap:9px;
  padding:16px 5px 13px;
  border:1.5px solid var(--line);
  border-radius:16px;
  background:white;
  text-align:center;
  transition:transform 240ms,border-color 240ms,
    background-color 240ms;
}
.save-actor:nth-of-type(2){
  --actor:#087c67;
  --wash:#e8f7f0;
}
.save-actor:nth-of-type(3){
  --actor:#b35a13;
  --wash:#fff0df;
}
.save-actor.active{
  transform:translateY(-4px);
  border-color:var(--actor);
  background:var(--wash);
}
.save-eyes{
  display:flex;
  justify-content:center;
  align-items:center;
  gap:14px;
  width:52px;
  height:37px;
  border:1.5px solid var(--ink);
  border-radius:13px;
  background:var(--wash);
}
.save-eyes i{
  display:block;
  width:5px;
  height:9px;
  border-radius:5px;
  background:var(--ink);
}
.save-actor strong{
  color:var(--actor);
  font-size:15px;
}
.save-actor small{
  font-size:12px;
  color:#526078;
  line-height:1.4;
}
.save-arrow{
  flex-shrink:0;
  color:#53678f;
  font-size:23px;
  font-weight:850;
}
.save-explanation{
  display:flex;
  align-items:baseline;
  flex-wrap:wrap;
  gap:7px 13px;
  min-height:91px;
  padding:14px;
  border-left:4px solid var(--blue);
  border-radius:0 11px 11px 0;
  background:#f1f4ff;
}
.save-explanation>span{
  color:#526078;
  font-size:12px;
}
.save-explanation p{
  flex:1 1 150px;
  margin:0;
  color:var(--ink);
  line-height:1.65;
}
.save-controls{
  justify-content:space-between;
  margin-top:14px;
}
.save-controls button:not(:disabled):last-child{
  border-color:var(--blue);
}
@media(max-width:360px){
  .save-video-demo,
.system-fusion .editorial-lab .save-video-demo{padding:12px 8px}
  .save-cast{gap:4px;padding:17px 0}
  .save-actor{padding:11px 3px}
  .save-actor strong{font-size:12px}
  .save-actor small{font-size:11px}
  .save-arrow{font-size:14px}
  .save-eyes{
    width:35px;
    height:28px;
    gap:8px;
  }
  .save-controls button{font-size:12px}
}
[data-motion="off"] .save-video-demo *,
[data-motion="off"] .save-video-demo *::before,
[data-motion="off"] .save-video-demo *::after{
  transition:none!important;
  animation:none!important;
}
@media(prefers-reduced-motion:reduce){
  .save-video-demo *,
  .save-video-demo *::before,
  .save-video-demo *::after{
    transition:none!important;
    animation:none!important;
  }
}

.system-fusion .editorial-lab .save-video-demo .save-controls>button{background:white;color:var(--ink);border-color:var(--line);box-shadow:none}
</style>
