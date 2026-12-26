<script setup lang="ts">
import { computed, ref, watch } from "vue";
import type { LearningRecord } from "../api";
import { useMotionMode } from "../motionStudio";

const props = defineProps<{ record: LearningRecord }>();
const mode = useMotionMode();
const metrics = [
  { key:"coverage", label:"作答覆盖" },
  { key:"latest", label:"最近得分" }
] as const;
const metric = ref<typeof metrics[number]["key"]>("coverage");
const index = ref(0);
watch(()=>props.record,()=>{ index.value=0; });
const bars = computed(()=>props.record.chapters.map((c,i)=>{
  const ratio=metric.value==="coverage"
    ? c.knowledge_point_count>0 ? c.evidenced_knowledge_point_count/c.knowledge_point_count : null
    : c.latest_score;
  const percent=ratio===null || !Number.isFinite(ratio) ? null : Math.round(ratio*100);
  return {chapter:c, order:c.chapter_order??i+1, percent, height:Math.max(0,Math.min(percent??0,100))};
}));
const selected=computed(()=>bars.value[index.value]);
const link=computed(()=>{
  const current=selected.value?.chapter;
  if(!current) return;
  const stage=props.record.stages.filter(s=>s.chapter===current.chapter).sort((a,b)=>a.stage_order-b.stage_order)[0];
  if (!stage?.source_id) return;
  return {path:"/learn/stages/"+encodeURIComponent(stage.source_id),query:{courseId:props.record.course_id}};
});
</script>

<template>
  <section v-if="selected" class="pulse" :class="{vivid:mode==='immersive'}" aria-label="各章学习记录">
    <header>
      <div><h3>各章进度</h3><small>已通过 {{record.summary.passed_stage_count}} / {{record.summary.stage_count}} 个阶段</small></div>
      <div class="metrics" role="group" aria-label="切换统计指标">
        <button v-for="m in metrics" :key="m.key" type="button" :aria-pressed="metric===m.key" @click="metric=m.key">{{m.label}}</button>
      </div>
    </header>
    <p class="caption">{{metric==='coverage'?'正式作答过的知识点占本章知识点的比例。':'显示每章最近一次得分，横线表示暂无得分。'}}</p>
    <div class="bars" role="group" aria-label="点选章节查看详情">
      <button v-for="(bar,i) in bars" type="button" :key="i" :aria-pressed="index===i"
        :aria-label="'第 '+bar.order+' 章 '+bar.chapter.chapter+'，'+(bar.percent===null?'暂无数据':bar.percent+'%')" @click="index=i">
        <strong>{{bar.percent===null?'—':bar.percent+'%'}}</strong>
        <span class="rail" aria-hidden="true"><i :style="{height:bar.height+'%',animationDelay:Math.min(8,i)*45+'ms'}"></i></span>
        <span class="chapter-no">{{String(bar.order).padStart(2,'0')}}</span>
      </button>
    </div>
    <div class="chapter-info" aria-live="polite">
      <div :key="index">
        <h4>第 {{selected.order}} 章　{{selected.chapter.chapter}}</h4>
        <p>已作答 {{selected.chapter.evidenced_knowledge_point_count}} / {{selected.chapter.knowledge_point_count}} 个知识点 · 薄弱点 {{selected.chapter.weak_point_count}} 个</p>
        <p class="chapter-stats">
          <span>正式作答 {{selected.chapter.attempt_count}} 次</span>
          <span>{{selected.chapter.average_mastery === null ? "暂无掌握度数据" : "平均掌握度 " + Math.round(selected.chapter.average_mastery*100) + "%"}}</span>
          <span v-if="metric !== 'latest' && selected.chapter.latest_score !== null">最近得分 {{Math.round(selected.chapter.latest_score*100)}}%</span>
        </p>
      </div>
      <RouterLink v-if="link" :to="link">打开本章第一节 →</RouterLink>
    </div>
    <RouterLink v-if="record.summary.open_wrong_question_count>0" class="retry-link" :to="{path:'/learn/mistakes',query:{courseId:record.course_id}}">
      <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M3 4v6h6M3 10a9 9 0 1 1 2 8"/></svg>
      还有 {{record.summary.open_wrong_question_count}} 道未解决的错题<span>去复习 →</span>
    </RouterLink>
  </section>
</template>

<style scoped>
.pulse{padding:24px 28px 12px;margin:0 0 24px;border:1px solid #e1e2da;border-radius:19px;background:white;font-variant-numeric:tabular-nums;color:#25253b;min-width:0}
.pulse header,.chapter-info,.retry-link{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}
.pulse header>div:first-child{display:flex;align-items:baseline;gap:12px;flex-wrap:wrap}
.system-fusion .pulse h3,.system-fusion .pulse h4,.system-fusion .pulse p{margin:0;line-height:1.55}
.system-fusion .pulse h3{font-size:21px}.system-fusion .pulse h4{font-size:16px}
.pulse small,.system-fusion .pulse p{font-size:14px;color:#5a5b70}
.system-fusion .pulse .caption{margin:7px 0 14px}
.pulse .metrics{display:flex;gap:2px;padding:3px;border-radius:13px;background:#f1f2f6}
.system-fusion .pulse button{margin:0;padding:0;min-width:0;min-height:0;border:0;box-shadow:none;color:#47495c;background:none;cursor:pointer;font:600 14px/1.35 var(--ui-font);border-radius:10px;transform:none}
.system-fusion .pulse .metrics button{padding:8px 14px;min-height:38px}
.system-fusion .pulse .metrics button[aria-pressed=true]{background:white;color:#2e4dd2;box-shadow:0 1px 4px #15215017}
.pulse .bars{display:grid;grid-auto-flow:column;grid-auto-columns:minmax(54px,1fr);gap:7px;padding:4px;overflow:auto}
.system-fusion .pulse .bars button{display:grid;justify-items:center;align-items:center;gap:7px;padding:10px 3px;color:#47495c;--fill:#697dce}
.pulse.vivid .bars button:nth-child(4n+1){--fill:#b9dc39}
.pulse.vivid .bars button:nth-child(4n+2){--fill:#ff9e79}
.pulse.vivid .bars button:nth-child(4n+3){--fill:#a697f6}
.pulse.vivid .bars button:nth-child(4n){--fill:#57cdb6}
.system-fusion .pulse .bars button[aria-pressed=true]{background:#eff2ff;color:#2443c2;box-shadow:inset 0 0 0 1px #9facf2}
.system-fusion .pulse .bars button:hover{box-shadow:inset 0 0 0 1px #9facf2}
.pulse button:focus-visible,.pulse a:focus-visible{outline:3px solid #314bc8;outline-offset:1px}
.rail{position:relative;width:min(65%,53px);height:93px;border-radius:8px;overflow:hidden;background:#f1f2f6}
.rail i{position:absolute;inset:auto 0 0;display:block;border-radius:5px 5px 0 0;background:var(--fill);transform-origin:bottom}
.vivid .rail:after{content:"";position:absolute;inset:0;background:repeating-linear-gradient(to top,transparent 0 calc(10% - 2px),#ffffffcb calc(10% - 2px) 10%)}
.chapter-no{font:650 13px ui-monospace,monospace}
.chapter-info{background:#f7f8fb;border-radius:13px;margin:12px 0 6px;padding:16px 18px}
.system-fusion .pulse .chapter-stats{display:flex;flex-wrap:wrap;gap:3px 14px;margin-top:6px}
.pulse a{color:#2e48bc;font-size:14px;font-weight:630;text-decoration:none;padding-block:10px}
.pulse a:hover{text-decoration:underline}
.pulse .retry-link{justify-content:flex-start;gap:9px;color:#37384c;min-height:48px}
.retry-link svg{color:#b5542a}.retry-link span{margin-left:auto;color:#2e48bc}
@media(prefers-reduced-motion:no-preference){
 .vivid .rail i{animation:charge-up .52s cubic-bezier(.22,.82,.25,1) backwards;transition:height .36s cubic-bezier(.2,.7,.3,1)}
 .vivid .chapter-info>div{animation:appear .24s ease-out}
 @keyframes charge-up{from{transform:scaleY(0)}}
 @keyframes appear{from{opacity:.4;transform:translateX(5px)}}
}
@media(max-width:700px){
 .pulse{padding:16px 12px 6px}
 .pulse header>div:first-child{gap:8px}
 .pulse .metrics{width:100%}.pulse .metrics button{flex:1}
 .pulse .bars{grid-auto-flow:row;grid-template-columns:repeat(4,minmax(0,1fr));gap:4px}
 .system-fusion .pulse .bars button{gap:4px;padding:7px 1px;font-size:13px}
 .rail{height:58px}.chapter-info{padding:12px;gap:0}.pulse .retry-link{gap:5px;font-size:13px}
}
</style>
