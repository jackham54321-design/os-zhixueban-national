<script setup lang="ts">
import { computed, nextTick, ref, watch } from "vue";
import type { WrongBookItem } from "../api";
import { useMotionMode } from "../motionStudio";

const props = defineProps<{ items: WrongBookItem[] }>();
const emit = defineEmits<{close:[]}>();
const mode = useMotionMode();
const at = ref(0), revealed = ref(false);
const heading = ref<HTMLElement>(), comparison = ref<HTMLElement>();
async function toggleAnswer(){
  revealed.value=!revealed.value;
  await nextTick();
  if (!revealed.value || !comparison.value) return;
  const bounds=comparison.value.getBoundingClientRect();
  if (bounds.bottom>window.innerHeight-16) {
    comparison.value.scrollIntoView?.({block:"start",behavior:mode.value==="focus"?"auto":"smooth"});
  }
}
// A practice session lives only in this component. No answer or visit events.
const thoughts = ref(new Map<string,string>());
const item = computed(() => props.items[at.value]);
const thought = computed({
  get:()=>thoughts.value.get(item.value.entry_id) ?? "",
  set:(value:string)=>thoughts.value.set(item.value.entry_id,value)
});
const options = computed(() => {
  const source = item.value.options;
  if (!source || typeof source!=="object" || Array.isArray(source)) return [];
  const pairs=Object.entries(source);
  return pairs.length && pairs.every(([,v])=>typeof v==="string") ? pairs as [string,string][] : [];
});
const canChoose = computed(()=>options.value.length>1 && ["单选题","单项选择题","单选","single_choice"].includes(item.value.question_type));
function showAnswer(value:unknown) {
  if(value===null || value===undefined || value==="") return "暂无";
  const label = options.value.find(([key])=>key===value);
  return label ? label.join(" · ") : typeof value==="string" ? value : JSON.stringify(value);
}
watch(()=>props.items,()=>{
  at.value=0; revealed.value=false; thoughts.value.clear();
},{flush:"sync"});
async function move(index:number){
  if(index<0 || index>=props.items.length) return;
  revealed.value=false;at.value=index;
  await nextTick();
  heading.value?.focus({preventScroll:true});
  heading.value?.scrollIntoView?.({block:"nearest",behavior:mode.value==="focus"?"auto":"smooth"});
}
</script>
<template>
  <section v-if="item" class="recall" :class="{vivid:mode==='immersive'}" aria-label="错题自查">
    <header>
      <span>第 {{at+1}} / {{items.length}} 题</span>
      <progress :max="items.length" :value="at+1" aria-label="当前题目位置" />
      <button type="button" class="plain" @click="emit('close')">返回错题列表</button>
    </header>
    <div :key="item.entry_id" class="sheet">
      <div class="meta">{{item.chapter}} · {{item.question_type}} · {{item.content_version_label}}</div>
      <h2 ref="heading" tabindex="-1">{{item.prompt}}</h2>
      <fieldset v-if="canChoose" :disabled="revealed">
        <legend>这次你会怎么选？</legend>
        <label v-for="[key,label] in options" :key="key" :class="{chosen:thought===key}">
          <input v-model="thought" type="radio" :value="key" name="recall-choice" />
          <span>{{key}}. {{label}}</span>
        </label>
      </fieldset>
      <template v-else>
        <p v-for="[key,label] in options" :key="key">{{key}}. {{label}}</p>
        <label for="reason-now">先写下自己的思路</label>
        <textarea id="reason-now" v-model="thought" :readonly="revealed" rows="3" maxlength="3000" placeholder="也可以在心里想一遍，再核对答案。"></textarea>
      </template>
      <section v-if="revealed" ref="comparison" class="compare" aria-label="核对思路" aria-live="polite">
        <dl class="answer-pair">
          <div><dt>上次作答</dt><dd>{{showAnswer(item.response)}}</dd></div>
          <div><dt>参考答案</dt><dd>{{showAnswer(item.standard_answer)}}</dd></div>
        </dl>
        <p v-if="item.explanation">{{item.explanation}}</p>
        <p v-else-if="!item.standard_answer">这道题还没有可核对的参考答案。</p>
        <RouterLink v-if="item.content_version_is_current && item.target_url" :to="item.target_url">回到课程补学 →</RouterLink>
        <p v-else-if="!item.content_version_is_current">这是历史版本的题目，仅供回看。</p>
      </section>
      <footer>
        <button type="button" :disabled="at===0" @click="move(at-1)">上一题</button>
        <button type="button" class="check" :aria-expanded="revealed" @click="toggleAnswer">{{revealed?'合上答案':'核对思路'}}</button>
        <button v-if="at<items.length-1" type="button" @click="move(at+1)">下一题</button>
        <button v-else type="button" @click="emit('close')">结束自查</button>
      </footer>
      <small>仅供自己核对，不计分。退出自查或更改筛选后，本轮草稿会清空。</small>
    </div>
  </section>
</template>
<style scoped>
.recall{background:white;border:1px solid #e0e0db;border-radius:18px;padding:0 clamp(16px,3vw,32px) 22px;color:#242438;overflow-wrap:anywhere}
.recall header,.recall footer{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
.recall header{padding:11px 0;border-bottom:1px solid #ebece6;justify-content:space-between;font-size:14px;font-weight:630}
.recall header progress{appearance:none;border:none;flex:1;min-width:30px;max-width:180px;height:7px;border-radius:8px;background:#e8eaf0;overflow:hidden}
.recall progress::-webkit-progress-bar{background:#e8eaf0}
.recall progress::-webkit-progress-value{background:#4964d5;border-radius:8px}
.recall .meta,.recall small,.recall legend{font-size:14px;font-weight:450;color:#646579;line-height:1.65}
.recall .meta{margin:20px 0 8px}
.system-fusion .recall h2{margin:0 0 16px;line-height:1.6;font-size:clamp(18px,2vw,23px);scroll-margin-top:150px}
.recall fieldset{margin:0;padding:0;min-width:0;border:none;display:grid;gap:8px}
.recall legend{margin-bottom:7px}
.recall fieldset label{display:flex;gap:12px;align-items:center;padding:12px 16px;border:1px solid #dcdee7;border-radius:12px;color:#292a3b;font-weight:500;cursor:pointer;line-height:1.55}
.recall fieldset label.chosen{background:#eef1ff;border-color:#5266c8}
.recall label input{width:17px;height:17px;min-height:0;flex:none;accent-color:#3855dd;margin:0}
.recall textarea{display:block;width:100%;padding:12px;margin-top:8px;background:#fcfcfa;border-radius:12px;border:1px solid #c7cad7;resize:vertical;font:inherit;line-height:1.7;box-sizing:border-box}
.recall footer{margin:20px 0 12px}
.system-fusion .recall button{padding:9px 15px;border:1px solid #d8d9e2;border-radius:11px;font:600 15px/1.45 var(--ui-font);min-height:44px;background:white;color:#32334a;box-shadow:none;cursor:pointer}
.system-fusion .recall button:disabled{color:#838698;cursor:default}
.system-fusion .recall button.check{background:#344dd6;border-color:#344dd6;color:white}
.system-fusion .recall button.plain{border:none;color:#3349bb;font-size:14px;padding-inline:3px}
.compare{scroll-margin-top:110px}
.compare dd{white-space:pre-wrap;overflow-wrap:anywhere;margin:5px 0 0}
.compare a{display:inline-flex;align-items:center;min-height:42px;color:#2d48ca}
@media(prefers-reduced-motion:no-preference){
  .vivid .sheet{animation:slide-in .27s ease-out}
  .vivid .compare{animation:unfold .32s ease-out;transform-origin:top}
  .vivid .chosen{box-shadow:inset 4px 0 #4561e5}
  .vivid progress::-webkit-progress-value{transition:width .3s}
  @keyframes slide-in{from{transform:translateX(9px);opacity:.45}}
  @keyframes unfold{from{transform:translateY(-5px) scaleY(.96);opacity:.4}}
}
@media(max-width:580px){
 .recall header,.recall footer{gap:6px}
 .system-fusion .recall footer button{flex:auto;padding:8px 5px;font-size:14px}
 .recall .answer-pair{grid-template-columns:minmax(0,1fr)}
 .recall .meta,.recall small{font-size:13px}
 .recall header progress{width:0}
}
</style>
