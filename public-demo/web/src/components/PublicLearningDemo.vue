<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { useRoute } from "vue-router";
import { learningDemos, processCases, processTransition, stateLabels, pagingCases, translateAddress, type ProcessState } from "../learningDemos";
import LessonIllustration from "./LessonIllustration.vue";
import CpuPrediction from "./cpu/CpuPrediction.vue";
const route = useRoute();
const demo = computed(() => learningDemos.find(item => item.slug === route.params.slug));
const scenario = ref(0);
const cpuFree = ref(false);
const present = ref(true);
const prediction = ref('');
const revealed = ref(false);
const independentAnswer = ref('');
const checked = ref(false);
const shareMessage = ref('');
const shareUrl = computed(() => `${window.location.origin}/try/${demo.value?.slug ?? ''}`);
const processCase = computed(() => processCases[scenario.value]!);
const processResult = computed(() => processTransition(processCase.value.initial, processCase.value.event, cpuFree.value));
const pagingCase = computed(() => pagingCases[scenario.value]!);
const translated = computed(() => translateAddress(pagingCase.value.address, pagingCase.value.pageSize, pagingCase.value.frame, present.value));
const expected = computed(() => demo.value?.slug === 'process-states' ? processResult.value
  : translated.value.physical === null ? 'fault' : String(translated.value.physical));
const correct = computed(() => prediction.value.trim() === expected.value);
const independentCorrect = computed(() => independentAnswer.value.trim() === (demo.value?.slug === 'process-states' ? 'blocked' : demo.value?.slug === 'cpu-scheduling' ? 'F' : '4609'));
function resetPrediction(): void { prediction.value = ''; revealed.value = false; }
watch([scenario, cpuFree, present], resetPrediction);
watch(() => demo.value?.slug, () => {
  scenario.value = 0; resetPrediction(); shareMessage.value = ''; independentAnswer.value = ''; checked.value = false;
  cpuFree.value = false; present.value = true;
  if (demo.value) document.title = `${demo.value.title} · 操作系统课程智能体`;
}, { immediate: true });
async function share(): Promise<void> {
  if (!demo.value) return;
  try {
    if (navigator.share) await navigator.share({ title: demo.value.title, text: demo.value.takeaway, url: shareUrl.value });
    else { await navigator.clipboard.writeText(shareUrl.value); shareMessage.value = '体验链接已复制。'; }
  } catch { shareMessage.value = '可直接复制下面的体验地址。'; }
}
</script>

<template>
  <main v-if="demo" class="learning-page public-learning public-demo" :class="{ 'cpu-practice cpu-palette':demo.slug==='cpu-scheduling' }" aria-labelledby="demo-title">
    <nav class="fusion-inline-nav"><RouterLink to="/">← 所有体验</RouterLink><a href="#independent-question">直接挑战新题</a></nav>
    <header class="learning-page-heading">
      <div><p class="route-kicker">{{ demo.topic }} · 原创免登录体验</p><h1 id="demo-title">{{ demo.title }}</h1><p>{{ demo.lead }}</p></div>
      <LessonIllustration v-if="demo.slug !== 'cpu-scheduling'" class="demo-illustration cpu-palette" :slug="demo.slug" />
    </header>
    <CpuPrediction v-if="demo.slug === 'cpu-scheduling'" />
    <template v-else>
    <section class="demo-reading">
      <h2>先抓住一个判断</h2>
      <template v-if="demo.slug === 'process-states'">
        <p><strong>只等CPU，叫就绪；必须等I/O等事件，叫阻塞。</strong>运行表示此刻正在执行指令。</p>
        <p>I/O完成只解决了等待事件。进程先回到就绪队列，获得调度后才运行。本体验使用单CPU、三状态模型。</p>
      </template>
      <template v-else>
        <p><strong>先拆页号与页内偏移，查出页框，再合成物理地址。</strong>页内偏移保持不变。</p>
        <p>页号、页框从0编号，地址单位为字节。这里给出单级页表和已允许的访问；页不在内存时先处理缺页，不能使用不存在的页框。</p>
      </template>
    </section>
    <section class="demo-lab" aria-labelledby="lab-title">
      <h2 id="lab-title">换一个条件，亲手验证</h2>
      <label class="demo-control">选择情境<select v-model.number="scenario">
        <option v-for="(item, index) in demo.slug === 'process-states' ? processCases : pagingCases" :key="index" :value="index">{{ item.title }}</option>
      </select></label>
      <label v-if="demo.slug === 'process-states'" class="demo-control"><input v-model="cpuFree" type="checkbox" /> CPU当前空闲，可进行后续调度</label>
      <label v-if="demo.slug === 'paging-address'" class="demo-control"><input v-model="present" type="checkbox" /> 当前页已在内存（存在位=1）</label>
      <p v-if="demo.slug === 'process-states'">起点：{{ stateLabels[processCase.initial] }}。事件：{{ processCase.title }}。</p>
      <p v-if="demo.slug === 'paging-address'">逻辑地址 {{ pagingCase.address }}；页大小 {{ pagingCase.pageSize }} 字节；存在时页表给出的页框号 {{ pagingCase.frame }}。</p>
      <form @submit.prevent="revealed = true">
        <fieldset :disabled="revealed"><legend>{{ demo.slug === 'process-states' ? '这个事件刚发生，进程先变成什么状态？' : '你预测物理地址是多少？' }}</legend>
          <div v-if="demo.slug === 'process-states'" class="demo-options"><label v-for="(label, key) in stateLabels" :key="key"><input v-model="prediction" type="radio" name="prediction" :value="key" /> {{ label }}</label></div>
          <template v-else><label v-if="present">物理地址（字节）<input v-model="prediction" inputmode="numeric" autocomplete="off" /></label><label v-else><input v-model="prediction" type="radio" name="prediction" value="fault" /> 先处理缺页，没有当前可用的物理地址</label></template>
        </fieldset>
        <button v-if="!revealed" type="submit" :disabled="!prediction.trim()">验证我的预测</button>
        <button v-else type="button" @click="resetPrediction">再试一次</button>
      </form>
      <div v-if="revealed" class="demo-result" aria-live="polite"><p><strong>{{ correct ? '预测正确。' : '这里值得再想一下。' }}</strong></p>
        <template v-if="demo.slug === 'process-states'">
          <ol class="state-diagram"><li v-for="(label, key) in stateLabels" :key="key" :class="{ 'is-active': key === processResult }">{{ label }}<small>{{ key === processResult ? '事件后的状态' : '' }}</small></li></ol>
          <p>{{ processCase.explanation }}</p>
          <p v-if="processResult === 'ready'">随后调度：{{ cpuFree ? 'CPU空闲，可以选中它，转为运行。' : 'CPU正被其他任务使用，它继续保持就绪。' }}</p>
          <p v-if="!correct">先判断缺的是CPU还是其他事件，再区分“事件完成”和“调度选中”。</p>
        </template>
        <template v-else>
          <ol class="address-diagram"><li>拆地址<strong>页号 {{ translated.page }}，偏移 {{ translated.offset }}</strong><small>{{ pagingCase.address }} = {{ translated.page }} × {{ pagingCase.pageSize }} + {{ translated.offset }}</small></li><li>查页表<strong>{{ present ? `页框 ${pagingCase.frame}` : '存在位为0' }}</strong></li><li>结果<strong>{{ present ? `物理地址 ${translated.physical}` : '先处理缺页' }}</strong><small v-if="present">{{ pagingCase.frame }} × {{ pagingCase.pageSize }} + {{ translated.offset }}</small></li></ol>
          <p v-if="!correct">页号用于查表，不能直接当页框号；合成地址时偏移不变，先确认存在位。</p>
        </template>
      </div>
    </section>
    </template>
    <section id="independent-question" class="demo-reading">
      <h2>现在，换一道新题</h2>
      <form @submit.prevent="checked = true"><fieldset :disabled="checked">
        <template v-if="demo.slug === 'process-states'"><legend>音乐播放器发起读取后，必须等待声音数据，即使CPU空闲也不能继续这一步。它属于什么状态？</legend><div class="demo-options"><label v-for="(label, key) in stateLabels" :key="key"><input v-model="independentAnswer" type="radio" name="independent" :value="key" /> {{ label }}</label></div></template>
        <template v-else-if="demo.slug === 'cpu-scheduling'"><legend>D(0,5)、E(1,2)、F(3,1)，按SRTF执行。3时刻处理完到达和完成事件后，谁运行？</legend><div class="demo-options"><label v-for="id in ['D','E','F']" :key="id"><input v-model="independentAnswer" type="radio" name="independent" :value="id" /> {{ id }}</label></div></template>
        <template v-else><legend>页大小512字节，逻辑地址1537。对应页已在内存，页表给出的页框号为9，物理地址是多少？</legend><label>物理地址（字节）<input v-model="independentAnswer" inputmode="numeric" /></label></template>
      </fieldset><button v-if="!checked" type="submit" :disabled="!independentAnswer.trim()">检验这道新题</button><button v-else type="button" @click="checked = false; independentAnswer = ''">重新思考</button></form>
      <div v-if="checked" aria-live="polite"><p><strong>{{ independentCorrect ? '这道新题做对了。' : '先补清这一点，再试一次。' }}</strong></p><p>{{ demo.slug === 'process-states' ? '缺少I/O结果，属于阻塞；CPU空闲也不能替它生成数据。' : demo.slug === 'cpu-scheduling' ? 'D执行0–1，E执行1–3并完成，F的需求1比D剩余4短，所以F执行3–4。' : '1537 = 3×512+1；查页表得到页框9；9×512+1 = 4609。' }}</p></div>
    </section>
    <section class="continue-panel"><div><h2>继续探索操作系统</h2><p>{{ demo.takeaway }}</p><p>体验结果不计入正式成绩。登录后可进入示例课。</p></div><RouterLink :to="demo.point ? { path: '/learn', query: { demo: demo.slug } } : '/learn'" class="learning-link learning-link-primary">{{ demo.point ? '接着学这一课' : '查看示例课' }} →</RouterLink></section>
    <details class="learning-section"><summary class="fold-summary">分享这次体验</summary><button type="button" @click="share">分享或复制链接</button><p role="status">{{ shareMessage }}</p><a :href="shareUrl">{{ shareUrl }}</a></details>
    <details class="learning-section"><summary class="fold-summary">模型边界与依据</summary><p>情境与题目为本系统原创。以上过程按本页列出的简化条件推演；真实操作系统可能采用更复杂的机制。</p><a :href="`https://pages.cs.wisc.edu/~remzi/OSTEP/${demo.source}.pdf`" target="_blank" rel="noopener noreferrer">阅读OSTEP对应章节</a></details>
  </main>
  <main v-else class="learning-page"><h1>没有这个体验</h1><RouterLink to="/">返回体验首页</RouterLink></main>
</template>

<style scoped>
.public-learning { max-width: 1080px; margin-inline: auto; }
h1 { font-family: "Songti SC", "STSong", Georgia, serif; font-size: clamp(2rem, 5vw, 3.5rem); line-height: 1.35; }
h2 { line-height: 1.5; }
.demo-reading, .demo-lab { padding-block: 2rem; border-top: 1px solid var(--line); line-height: 1.85; }
.demo-lab { background: var(--panel); padding: clamp(1rem, 4vw, 2rem); border: 1px solid var(--line); border-radius: .5rem; }
.demo-control { display: flex; flex-wrap: wrap; align-items: center; gap: .8rem; margin-block: 1rem; }
fieldset { min-width: 0; border: 0; padding: 0; margin: 1rem 0; }
legend { font-weight: 650; margin-bottom: 1rem; }
select, input:not([type=checkbox]):not([type=radio]) { box-sizing: border-box; max-width: 100%; min-height: 44px; padding: .5rem; font: inherit; background: var(--paper); color: var(--ink); border: 1px solid var(--line); }
.demo-options { display: flex; flex-wrap: wrap; gap: 1.5rem; }
.demo-options label { padding-block: .7rem; }
button { margin: .5rem .6rem .5rem 0; }
.demo-result { margin-top: 1rem; }
.state-diagram, .address-diagram { padding: 0; list-style: none; display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 1rem; }
.state-diagram li, .address-diagram li { padding: 1rem; border: 1px solid var(--line); text-align: center; }
.state-diagram .is-active { background: #e9f0d6; border-color: #355c3e; color: #26392c; font-weight: 700; }
small, .address-diagram strong { display: block; }
.continue-panel { margin-block: 2rem; }
@media (max-width: 600px) { .address-diagram { grid-template-columns: 1fr; } .state-diagram { gap: .35rem; } .state-diagram li { padding: .7rem .3rem; } .continue-panel { display: block; } .demo-options { gap: 1rem; } }
.system-fusion .cpu-practice { max-width: 1140px; padding-top: 20px; padding-bottom: 90px; }
.cpu-practice .fusion-inline-nav { display: flex; align-items: center; justify-content: space-between; margin: 0; padding: 0; gap: 8px; }
.cpu-practice .fusion-inline-nav a { display:inline-flex; align-items: center; min-height: 44px; color: var(--accent); font-size: 14px; text-decoration: none; }
.cpu-practice .learning-page-heading { display: block; margin: 26px 0 34px; padding: 0; border: none; }
.cpu-practice .learning-page-heading .route-kicker { margin: 0 0 9px; font-size: 14px; color: var(--accent); letter-spacing: .02em; font-weight: 600; }
.cpu-practice .learning-page-heading h1 { margin: 0; font-size: clamp(29px,4vw,48px); line-height: 1.3; letter-spacing: -.04em; font-weight: 815; }
.cpu-practice .learning-page-heading h1::after { display: none; }
.cpu-practice .learning-page-heading h1 + p { font-size: 17px; line-height: 1.75; margin: 12px 0 0; color: var(--muted); }
.cpu-practice .demo-reading { margin: 48px 0 0; padding: 32px 0; scroll-margin-block-start: 24px; }
.cpu-practice .demo-reading h2, .cpu-practice .continue-panel h2 { font-size: 24px; margin: 0; letter-spacing: -.02em; }
.cpu-practice .demo-reading legend { font-size: 18px; line-height: 1.85; font-weight: 520; }
.cpu-practice .demo-options { gap: 12px; }
.cpu-practice .demo-options label { background: white; border-radius: 9px; border: 1px solid #a3acbd; min-width: 75px; padding: 8px 18px; font-weight: 600; cursor: pointer; }
.cpu-practice .demo-options input { margin: 0 5px 0 0; accent-color: var(--accent); }
.cpu-practice .demo-options label:has(:checked) { background: var(--tint); border-color: var(--accent); }
.cpu-practice .demo-reading button, .cpu-practice .learning-section button { min-height: 46px; font-size: 15px; border-radius: 10px; font-weight: 590; }
.cpu-practice .demo-reading [aria-live] { background: var(--tint); padding: 14px 16px; border-radius: 12px; }
.cpu-practice .demo-reading [aria-live] p { margin: 0; }
.cpu-practice .continue-panel { padding: 24px 0; margin: 0; display: flex; align-items:center; flex-wrap: wrap; gap: 18px; border: 0; border-block: 1px solid var(--line); border-radius: 0; box-shadow: none; background: none; }
.cpu-practice .continue-panel p { color: var(--muted); line-height: 1.65; font-size: 15px; margin: 6px 0 0; }
.cpu-practice .continue-panel .learning-link { color: #fff; background: var(--accent); border: none; box-shadow: none; border-radius: 10px; min-height: 46px; font-size: 15px; }
.cpu-practice .learning-section { padding: 14px 0; border: none; border-bottom: 1px solid var(--line); margin: 0; overflow-wrap:anywhere; }
.cpu-practice .fold-summary { font-size: 15px; padding: 10px 0; }
@media(max-width: 850px) {
  .system-fusion .cpu-practice { width: min(calc(100% - 32px), 590px); padding-top: 5px; }
  .cpu-practice .learning-page-heading { margin: 12px 0 14px; }
  .cpu-practice .learning-page-heading .route-kicker { margin: 0 0 4px; font-size: 13px; }
  .cpu-practice .learning-page-heading h1 { font-size: clamp(21px,6.6vw,32px); }
  .cpu-practice .learning-page-heading h1 + p { font-size: 14px; margin: 6px 0 0; }
  .cpu-practice .demo-reading { margin-top: 24px; padding: 20px 0; }
  .cpu-practice .demo-reading legend { font-size: 16px; }
  .cpu-practice .demo-reading h2, .cpu-practice .continue-panel h2 { font-size: 20px; }
}
</style>
