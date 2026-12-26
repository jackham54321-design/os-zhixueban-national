<script setup lang="ts">
import { computed, inject, ref } from "vue";
import { motionEnabledKey } from "../uiPreferences";
import { A2_KP_IDS, type CheckResult, type HelpRequestPayload, type UnitLesson } from "../a2/a2Schema";
import { getSyncUnitLesson } from "../a2/unitRegistry";
import ProcessConceptVisual from "./ProcessConceptVisual.vue";
import UnitConceptVisual from "./UnitConceptVisual.vue";
import UnitPrediction from "./UnitPrediction.vue";
import ZeroTypingCheck from "./ZeroTypingCheck.vue";

const props = defineProps<{
  lessonId: string;
  lessonData?: UnitLesson;
  pathLens?: "beginner" | "final_review" | "exam_408";
  canRequestHelp?: boolean;
  helpBusy?: boolean;
  helpNotice?: string;
  revealExplanationKey?: number;
}>();
defineEmits<{ "request-help": [payload: HelpRequestPayload]; result: [summary: CheckResult<string>] }>();
const motionEnabled = inject(motionEnabledKey, ref(true));
function jumpTo(targetId: string) {
  const target = document.getElementById(targetId);
  if (!target) return;
  const smooth = motionEnabled.value && !window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
  target.focus({ preventScroll: true });
  target.scrollIntoView?.({ behavior: smooth ? "smooth" : "auto", block: "start" });
}
const lesson = computed(() => props.lessonData ?? getSyncUnitLesson(props.lessonId));
const stepNumber = (i: number) => String(i + 1).padStart(2, "0");
const summaryId = computed(() => lesson.value?.sections.find(s => s.id === "summary")?.id ?? lesson.value?.sections.at(-1)?.id);
const hasLab = computed(() => lesson.value?.sections.some(s => s.id === "lab"));
const pathLabel = computed(() => {
  if (!lesson.value || A2_KP_IDS.has(lesson.value.kp)) return;
  if (props.pathLens === "exam_408") return "408 深化视图 · 下方含配套真题";
  if (props.pathLens === "final_review") return "期末速通视图";
});
</script>

<template>
  <article v-if="lesson" id="a2-lesson" tabindex="-1" :key="lesson.kp" class="lesson" :data-a2-lesson="lesson.kp">
    <span v-if="pathLabel" class="path-lens">{{ pathLabel }}</span>
    <h3>{{ lesson.title }}</h3>
    <nav aria-label="本课进度">
      <a v-for="(section, i) in lesson.sections" :key="section.id" :href="'#a2-' + section.id" @click.prevent="jumpTo('a2-' + section.id)">
        <b class="step-number">{{ stepNumber(i) }}</b> {{ section.label }}
      </a>
      <a href="#a2-check" @click.prevent="jumpTo('a2-check')"><b class="step-number">{{ stepNumber(lesson.sections.length) }}</b> 自测练习</a>
    </nav>
    <section v-for="(section, i) in lesson.sections" :id="'a2-' + section.id" :key="section.id" class="chapter" tabindex="-1">
      <h4><span class="step-number">{{ stepNumber(i) }}</span> {{ section.heading }}</h4>
      <p v-for="line in section.paragraphs" :key="line">{{ line }}</p>
      <aside v-if="section.takeaway">{{ section.takeaway }}</aside>
      <ProcessConceptVisual v-if="lesson.kp === 'KP-02-039' && section.id === 'isolation'" mode="KP-02-039" />
      <ProcessConceptVisual v-if="lesson.kp === 'KP-02-040' && section.id === 'dossier'" mode="KP-02-040" />
      <UnitConceptVisual v-if="lesson.visual && section.id === lesson.visual.section_id" :visual="lesson.visual" />
      <UnitPrediction v-if="section.id === 'lab' && lesson.guided_predictions.length" :lesson="lesson" />
      <div v-if="lesson.comparison_rows && section.id === summaryId" class="contrast">
        <div v-for="row in lesson.comparison_rows" :key="row.dimension" class="row">
          <strong>{{ row.dimension }}</strong>
          <span><b>{{ row.left_label ?? '进程' }}</b> {{ row.process }}</span>
          <span><b>{{ row.right_label ?? '线程' }}</b> {{ row.thread }}</span>
        </div>
      </div>
    </section>
    <div v-if="!hasLab && lesson.guided_predictions.length" id="a2-lab" tabindex="-1">
      <UnitPrediction :lesson="lesson" />
    </div>
    <details data-ui-transient>
      <summary>30 秒速查卡</summary>
      <ul><li v-for="line in lesson.quick_card_bullets" :key="line">{{ line }}</li></ul>
    </details>
    <ZeroTypingCheck id="a2-check" :check="lesson.zero_typing_check" :can-request-help="canRequestHelp"
      :help-busy="helpBusy" :help-notice="helpNotice" :reveal-explanation-key="revealExplanationKey"
      @request-help="$emit('request-help', $event)" @result="$emit('result', $event)">
      <template #number><span class="step-number">{{ stepNumber(lesson.sections.length) }}</span></template>
    </ZeroTypingCheck>
  </article>
</template>

<style scoped>
.lesson {
  max-width:none; min-width:0; margin:14px 0 28px; padding:0; background:transparent; border-radius:0;
  color:#1e233b; font-size:var(--exam408-reading-size,18px); line-height:1.85; overflow-wrap:anywhere; box-sizing:border-box;
}
.lesson,.lesson section,#a2-lab { scroll-margin-top:155px }
.lesson h3 { font-size:clamp(23px,4vw,32px); margin:0 0 18px; line-height:1.4; text-wrap:balance }
.lesson nav { display:flex; flex-wrap:wrap; gap:5px 16px; font-size:15px }
.lesson a { display:inline-flex; align-items:center; gap:6px; min-height:44px; color:#2845ce; text-decoration:none }
.lesson a:hover { text-decoration:underline }
.step-number {
  display:inline-grid; place-items:center; flex:none; min-width:35px; min-height:30px;
  background:#e6ebfe; color:#2845ce; border-radius:8px;
  font-size:15px; font-variant-numeric:tabular-nums; font-weight:700; line-height:1.4;
}
.chapter { padding-top:24px; margin-top:24px; border-top:1px solid #e6e9f4 }
.chapter h4 { display:flex; align-items:baseline; gap:10px; margin:0; font-size:1.23em; line-height:1.5 }
.chapter p { margin:12px 0 }
.lesson h3,.chapter h4,.chapter p,.chapter aside { color:#1e233b }
.chapter aside { border-left:4px solid #2845ce; padding:4px 14px; font-weight:600 }
details {
  background:#fff; border:1px solid #dfe3f0; border-radius:18px; color:#1e233b;
  padding:clamp(14px,3vw,26px); margin:20px 0;
}
.path-lens {
  display:inline-block; padding:4px 12px; margin-bottom:10px; border-radius:20px;
  font-size:14px; font-weight:600; color:#2845ce; background:#e6ebfe;
}
.row b,summary { color:#2845ce }
.row { display:grid; grid-template-columns:1fr 1fr; gap:6px 20px; border-top:1px solid #e6e9f4; padding:14px 0; font-size:.94em }
.row strong { grid-column:1/-1 }
summary { min-height:44px; align-content:center; cursor:pointer; font-weight:700 }
@media(max-width:540px) { .row { grid-template-columns:1fr } }
</style>
