<script setup lang="ts">
import {ref,computed,watch} from 'vue';
import {questions} from './content';
export interface Attempt {answer:number|null;hints:number;checked:boolean;reviewed?:boolean}
const props=defineProps<{attempts:Record<string,Attempt>;initialId?:string;concise?:boolean}>();const emit=defineEmits<{update:[id:string,value:Attempt];read:[target:string]}>();const index=ref(Math.max(0,questions.findIndex(q=>q.id===props.initialId)));
const question=computed(()=>questions[index.value]);const attempt=computed(()=>props.attempts[question.value.id]??{answer:null,hints:0,checked:false});
const correct=computed(()=>attempt.value.checked&&attempt.value.answer===question.value.correct);
function change(p:Partial<Attempt>){emit('update',question.value.id,{...attempt.value,...p})}
function submit(){if(attempt.value.answer!==null)change({checked:true})}
watch(index,()=>document.querySelector('#question-heading')?.scrollIntoView({block:'nearest',behavior:'instant'}));
</script>
<template>
 <div class="practice-layout"><aside class="practice-navigation"><span class="eyebrow">本次练习 · 3题</span><button v-for="(q,i) in questions" :key="q.id" :aria-current="index===i?'step':undefined" @click="index=i"><span>{{String(i+1).padStart(2,'0')}}</span><div><strong>{{q.topic}}</strong><small>{{attempts[q.id]?.checked?'已核验':attempts[q.id]?.answer!==undefined&&attempts[q.id]?.answer!==null?'已选答案':'待作答'}}</small></div><b>{{attempts[q.id]?.checked?'✓':'↗'}}</b></button><p v-if="!concise" class="fine">答案和提示记录保存在本机预览中，刷新可继续。</p></aside>
 <section class="question-sheet" aria-labelledby="question-heading"><div class="question-meta"><span>{{question.topic}}</span><span>{{index+1}} / 3</span></div><h2 id="question-heading">{{question.title}}</h2><p class="question-prompt">{{question.prompt}}</p>
 <form @submit.prevent="submit"><fieldset :disabled="attempt.checked"><legend>选择你的判断</legend><label v-for="(option,i) in question.options" :key="i" class="answer-option" :class="{chosen:attempt.answer===i,correct:attempt.checked&&i===question.correct,incorrect:attempt.checked&&attempt.answer===i&&i!==question.correct}"><input type="radio" name="answer" :checked="attempt.answer===i" @change="change({answer:i})"/><span>{{String.fromCharCode(65+i)}}</span><b>{{option}}</b><i aria-hidden="true">{{attempt.checked&&i===question.correct?'✓':'↗'}}</i></label></fieldset>
 <div class="question-actions"><button v-if="!attempt.checked" class="primary" :disabled="attempt.answer===null">核验我的答案 ↗</button><button v-else class="secondary" type="button" @click="change({answer:null,checked:false,reviewed:true})">重新思考</button><button v-if="!attempt.checked" class="text-button" type="button" :disabled="attempt.hints>=question.hints.length" @click="change({hints:attempt.hints+1})">{{attempt.hints>=2?'提示已展开':'给我一点提示'}} <span>＋</span></button></div></form>
 <div v-if="attempt.hints" class="hint-panel"><span>思考阶梯</span><p v-for="(hint,i) in question.hints.slice(0,attempt.hints)" :key="i">{{i+1}}. {{hint}}</p></div>
 <div v-if="attempt.checked" class="answer-feedback" :class="{success:correct}" aria-live="polite"><span class="feedback-symbol">{{correct?'✓':'↩'}}</span><div><span class="eyebrow">{{correct?(attempt.reviewed?'看过解析后完成':attempt.hints?'借助提示完成':'本次未用提示答对'):'先找到混淆点'}}</span><h3>{{correct?'这一步，你走通了。':'把判断依据再找准一点。'}}</h3><p>{{question.why[attempt.answer??0]}}</p><p class="rule-callout">{{question.rule}}</p><button v-if="!correct" class="text-button" @click="emit('read',question.id==='paging'?'lab/memory':'read')">{{question.id==='paging'?'打开地址转换实验，保留这次作答':'回到机制说明，保留这次作答'}} →</button><button v-else-if="index<2" class="primary" @click="index++">换一道新题 →</button><p v-else class="fine">你已走完这组三道题。稍后换一个情境再试，才能进一步判断是否真正掌握。</p></div></div>
 <div class="practice-foot"><span v-if="!concise">练习反馈只代表本次作答</span><button class="text-button" @click="index=(index+1)%3">{{index<2?'下一题 →':'返回第一题 ↺'}}</button></div></section></div>
</template>
