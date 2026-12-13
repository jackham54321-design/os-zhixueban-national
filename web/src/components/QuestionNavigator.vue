<script setup lang="ts">
import { computed, ref } from "vue";
import { useMotionMode } from "../motionStudio";

const props = defineProps<{ submitted: boolean[] }>();
const emit = defineEmits<{ jump:[index:number] }>();
const mode=useMotionMode();
const count=computed(()=>props.submitted.filter(Boolean).length);
const firstOpen=computed(()=>props.submitted.indexOf(false));
const menu=ref<HTMLDetailsElement>();
function collapse() {
  if(!menu.value?.open) return;
  menu.value.open=false;
  menu.value.querySelector("summary")?.focus();
}
function jump(index:number) {
  if(index<0 || index>=props.submitted.length) return;
  if(menu.value) menu.value.open=false;
  emit("jump",index);
}
</script>
<template>
  <nav class="question-nav" aria-label="本卷题号" :class="{moving:mode==='immersive'}">
    <details ref="menu" data-ui-transient @keydown.esc.prevent="collapse">
      <summary>
        <svg width="18" height="18" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true"><rect v-for="(x,i) in [2,11,2,11]" :key="i" :x="x" :y="i<2?2:11" width="6" height="6" rx="1.5"/></svg>
        题号 <span>已提交 {{count}} / {{submitted.length}}</span>
        <svg class="caret" width="14" height="10" viewBox="0 0 14 10" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="m1 2 6 6 6-6"/></svg>
      </summary>
      <div class="numbers">
        <button v-for="(done,i) in submitted" :key="i" type="button" :class="{done}"
          :aria-label="'第 '+(i+1)+' 题，'+(done?'已提交':'未提交')" @click="jump(i)">{{i+1}}<span v-if="done" aria-hidden="true">✓</span></button>
      </div>
    </details>
    <button v-if="firstOpen>=0" type="button" class="first-open" @click="jump(firstOpen)">首道未交题</button>
    <span class="meter" aria-hidden="true"><i :style="{width:100*count/submitted.length+'%'}"></i></span>
  </nav>
</template>
<style scoped>
.question-nav{position:sticky;top:58px;z-index:5;background:#fff;border-block:1px solid #e3e4e9;color:#242538;margin-top:10px;font-variant-numeric:tabular-nums}
.question-nav details{margin:0;border:0;padding:0}
.question-nav summary{display:flex;align-items:center;gap:8px;min-height:52px;cursor:pointer;font-size:15px;font-weight:670;list-style:none;width:fit-content}
.question-nav summary::-webkit-details-marker{display:none}
.question-nav summary span{font-size:14px;font-weight:500;color:#5a6077}
.question-nav details[open] .caret{transform:rotate(180deg)}
.numbers{display:grid;grid-template-columns:repeat(auto-fill,minmax(44px,1fr));gap:6px;padding:3px 2px 12px;max-height:32dvh;overflow:auto;overscroll-behavior:contain}
.system-fusion .question-nav button{font:600 14px/1.25 var(--ui-font);border-radius:11px;min-height:44px;color:#252842;background:white;border:1px solid #ced0de;box-shadow:none;padding:3px;cursor:pointer}
.system-fusion .question-nav .done{background:#e9f9d1;color:#2b5212;border-color:#a0c779}
.system-fusion .question-nav .first-open{position:absolute;top:4px;right:0;color:#304bcc;border:0}
.question-nav button:hover{background:#e9edff}
.meter{position:absolute;inset:auto 0 -1px;height:3px;pointer-events:none}
.meter i{height:100%;display:block;background:#3954dd;border-radius:4px}
@media(prefers-reduced-motion:no-preference){
 .moving .meter i{background:linear-gradient(90deg,#3855df,#8758e0,#168e7d);transition:width .3s ease-out}
 .moving details[open] .numbers{animation:pull .2s ease-out}
 @keyframes pull{from{transform:translateY(-4px);opacity:.4}}
}
@media(max-width:380px){.question-nav summary{font-size:14px;gap:5px}.question-nav summary span,.system-fusion .question-nav button{font-size:13px}}
@media(max-height:510px){.question-nav{position:relative;top:auto}}
</style>
