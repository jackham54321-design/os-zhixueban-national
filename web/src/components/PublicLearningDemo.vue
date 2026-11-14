<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { useRoute } from "vue-router";
import { learningDemos, processCases, processTransition, stateLabels, schedulingCases, schedule, pagingCases, translateAddress, type ProcessState } from "../learningDemos";
const route = useRoute();
const demo = computed(() => learningDemos.find(item => item.slug === route.params.slug));
const scenario = ref(0);
const preemptive = ref(false);
const cpuFree = ref(false);
const present = ref(true);
const prediction = ref('');
const revealed = ref(false);
const step = ref(0);
const independentAnswer = ref('');
const checked = ref(false);
const shareMessage = ref('');
const shareUrl = computed(() => `${window.location.origin}/try/${demo.value?.slug ?? ''}`);
const processCase = computed(() => processCases[scenario.value]!);
const processResult = computed(() => processTransition(processCase.value.initial, processCase.value.event, cpuFree.value));
const schedulingCase = computed(() => schedulingCases[scenario.value]!);
const trace = computed(() => schedule(schedulingCase.value.jobs, preemptive.value));
const atProbe = computed(() => trace.value.find(segment => segment.start <= schedulingCase.value.probe && segment.end > schedulingCase.value.probe)?.id ?? '');
const pagingCase = computed(() => pagingCases[scenario.value]!);
const translated = computed(() => translateAddress(pagingCase.value.address, pagingCase.value.pageSize, pagingCase.value.frame, present.value));
const expected = computed(() => demo.value?.slug === 'process-states' ? processResult.value
  : demo.value?.slug === 'cpu-scheduling' ? atProbe.value : translated.value.physical === null ? 'fault' : String(translated.value.physical));
const correct = computed(() => prediction.value.trim() === expected.value);
const independentCorrect = computed(() => independentAnswer.value.trim() === (demo.value?.slug === 'process-states' ? 'blocked' : demo.value?.slug === 'cpu-scheduling' ? 'F' : '4609'));
function resetPrediction(): void { prediction.value = ''; revealed.value = false; step.value = 0; }
watch([scenario, preemptive, cpuFree, present], resetPrediction);
watch(() => demo.value?.slug, () => {
  scenario.value = 0; resetPrediction(); independentAnswer.value = ''; checked.value = false;
  preemptive.value = false; cpuFree.value = false; present.value = true;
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
  <main v-if="demo" class="learning-page public-learning public-demo" aria-labelledby="demo-title">
    <nav class="fusion-inline-nav"><RouterLink to="/">← 所有体验</RouterLink><a href="#independent-question">直接挑战新题</a></nav>
    <header class="learning-page-heading"><div><p class="route-kicker">{{ demo.topic }} · 原创免登录体验</p><h1 id="demo-title">{{ demo.title }}</h1><p>{{ demo.lead }}</p></div></header>
    <section class="demo-reading">
      <h2>先抓住一个判断</h2>
      <template v-if="demo.slug === 'process-states'">
        <p><strong>只等CPU，叫就绪；必须等I/O等事件，叫阻塞。</strong>运行表示此刻正在执行指令。</p>
        <p>I/O完成只解决了等待事件。进程先回到就绪队列，获得调度后才运行。本体验使用单CPU、三状态模型。</p>
      </template>
      <template v-else-if="demo.slug === 'cpu-scheduling'">
        <p><strong>SJF一旦开始，就做完这段CPU工作；SRTF在有更短剩余工作到达时，可以换人。</strong></p>
        <p>都只比较已经到达的任务。这里假设单CPU、CPU需求已知、无I/O、切换开销为0；同长按到达顺序，同长新任务不触发抢占。</p>
      </template>
      <template v-else>
        <p><strong>先拆页号与页内偏移，查出页框，再合成物理地址。</strong>页内偏移保持不变。</p>
        <p>页号、页框从0编号，地址单位为字节。这里给出单级页表和已允许的访问；页不在内存时先处理缺页，不能使用不存在的页框。</p>
      </template>
    </section>
    <section class="demo-lab" aria-labelledby="lab-title">
      <h2 id="lab-title">换一个条件，亲手验证</h2>
      <label class="demo-control">选择情境<select v-model.number="scenario">
        <option v-for="(item, index) in demo.slug === 'process-states' ? processCases : demo.slug === 'cpu-scheduling' ? schedulingCases : pagingCases" :key="index" :value="index">{{ item.title }}</option>
      </select></label>
      <label v-if="demo.slug === 'process-states'" class="demo-control"><input v-model="cpuFree" type="checkbox" /> CPU当前空闲，可进行后续调度</label>
      <fieldset v-if="demo.slug === 'cpu-scheduling'" class="demo-control"><legend>调度规则</legend>
        <label><input v-model="preemptive" type="radio" :value="false" name="schedule-mode" /> SJF · 非抢占</label>
        <label><input v-model="preemptive" type="radio" :value="true" name="schedule-mode" /> SRTF · 可抢占</label>
      </fieldset>
      <label v-if="demo.slug === 'paging-address'" class="demo-control"><input v-model="present" type="checkbox" /> 当前页已在内存（存在位=1）</label>
      <p v-if="demo.slug === 'process-states'">起点：{{ stateLabels[processCase.initial] }}。事件：{{ processCase.title }}。</p>
      <template v-if="demo.slug === 'cpu-scheduling'"><p>括号内依次为到达时间、CPU需求；时间单位相同。</p><ul><li v-for="job in schedulingCase.jobs" :key="job.id">{{ job.id }} ({{ job.arrival }}, {{ job.duration }})</li></ul></template>
      <p v-if="demo.slug === 'paging-address'">逻辑地址 {{ pagingCase.address }}；页大小 {{ pagingCase.pageSize }} 字节；存在时页表给出的页框号 {{ pagingCase.frame }}。</p>
      <form @submit.prevent="revealed = true; step = 1">
        <fieldset :disabled="revealed"><legend>{{ demo.slug === 'process-states' ? '这个事件刚发生，进程先变成什么状态？' : demo.slug === 'cpu-scheduling' ? `${schedulingCase.probe}时刻处理完到达事件后，谁在运行？` : '你预测物理地址是多少？' }}</legend>
          <div v-if="demo.slug === 'process-states'" class="demo-options"><label v-for="(label, key) in stateLabels" :key="key"><input v-model="prediction" type="radio" name="prediction" :value="key" /> {{ label }}</label></div>
          <div v-else-if="demo.slug === 'cpu-scheduling'" class="demo-options"><label v-for="job in schedulingCase.jobs" :key="job.id"><input v-model="prediction" type="radio" name="prediction" :value="job.id" /> {{ job.id }}</label></div>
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
        <template v-else-if="demo.slug === 'cpu-scheduling'">
          <div class="schedule-diagram" role="img" :aria-label="trace.slice(0, step).map(item => `${item.id}从${item.start}到${item.end}`).join('；')"><span v-for="(item, index) in trace.slice(0, step)" :key="index" :style="{ flexGrow: item.end - item.start }"><strong>{{ item.id }}</strong><small>{{ item.start }}–{{ item.end }}</small></span></div>
          <p>{{ preemptive ? '每次到达都比较剩余需求，只有更短才抢占。' : '正在执行的任务完成之前，新到的任务先等着。' }} {{ schedulingCase.probe }}时刻运行的是{{ atProbe }}。</p>
          <button v-if="step < trace.length" type="button" @click="step++">继续一步</button><button v-if="step < trace.length" type="button" @click="step = trace.length">展开完整时间线</button>
          <p v-if="!correct">只比较已到达任务。先确认现在是否允许抢占，再比较服务需求或剩余需求。</p>
        </template>
        <template v-else>
          <ol class="address-diagram"><li>拆地址<strong>页号 {{ translated.page }}，偏移 {{ translated.offset }}</strong><small>{{ pagingCase.address }} = {{ translated.page }} × {{ pagingCase.pageSize }} + {{ translated.offset }}</small></li><li>查页表<strong>{{ present ? `页框 ${pagingCase.frame}` : '存在位为0' }}</strong></li><li>结果<strong>{{ present ? `物理地址 ${translated.physical}` : '先处理缺页' }}</strong><small v-if="present">{{ pagingCase.frame }} × {{ pagingCase.pageSize }} + {{ translated.offset }}</small></li></ol>
          <p v-if="!correct">页号用于查表，不能直接当页框号；合成地址时偏移不变，先确认存在位。</p>
        </template>
      </div>
    </section>
    <section id="independent-question" class="demo-reading">
      <h2>现在，换一道新题</h2>
      <form @submit.prevent="checked = true"><fieldset :disabled="checked">
        <template v-if="demo.slug === 'process-states'"><legend>音乐播放器发起读取后，必须等待声音数据，即使CPU空闲也不能继续这一步。它属于什么状态？</legend><div class="demo-options"><label v-for="(label, key) in stateLabels" :key="key"><input v-model="independentAnswer" type="radio" name="independent" :value="key" /> {{ label }}</label></div></template>
        <template v-else-if="demo.slug === 'cpu-scheduling'"><legend>D(0,5)、E(1,2)、F(3,1)，按SRTF执行。3时刻处理完到达和完成事件后，谁运行？</legend><div class="demo-options"><label v-for="id in ['D','E','F']" :key="id"><input v-model="independentAnswer" type="radio" name="independent" :value="id" /> {{ id }}</label></div></template>
        <template v-else><legend>页大小512字节，逻辑地址1537。对应页已在内存，页表给出的页框号为9，物理地址是多少？</legend><label>物理地址（字节）<input v-model="independentAnswer" inputmode="numeric" /></label></template>
      </fieldset><button v-if="!checked" type="submit" :disabled="!independentAnswer.trim()">检验这道新题</button><button v-else type="button" @click="checked = false; independentAnswer = ''">重新思考</button></form>
      <div v-if="checked" aria-live="polite"><p><strong>{{ independentCorrect ? '这道新题做对了。' : '先补清这一点，再试一次。' }}</strong></p><p>{{ demo.slug === 'process-states' ? '缺少I/O结果，属于阻塞；CPU空闲也不能替它生成数据。' : demo.slug === 'cpu-scheduling' ? 'D执行0–1，E执行1–3并完成，F的需求1比D剩余4短，所以F执行3–4。' : '1537 = 3×512+1；查页表得到页框9；9×512+1 = 4609。' }}</p></div>
    </section>
    <section class="continue-panel"><div><h2>把这个判断带进完整课程</h2><p>{{ demo.takeaway }}</p><p>体验结果不计入正式成绩。登录后可继续对应知识点。</p></div><RouterLink :to="{ path: '/learn', query: { demo: demo.slug } }" class="learning-link learning-link-primary">接着学这一课 →</RouterLink></section>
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
.schedule-diagram { display: flex; flex-wrap: wrap; gap: .4rem; margin: 1rem 0; }
.schedule-diagram span { min-width: 60px; padding: .7rem; background: #e9f0d6; color: #26392c; border: 1px solid #7a8e71; text-align: center; }
.continue-panel { margin-block: 2rem; }
@media (max-width: 600px) { .address-diagram { grid-template-columns: 1fr; } .state-diagram { gap: .35rem; } .state-diagram li { padding: .7rem .3rem; } .continue-panel { display: block; } .demo-options { gap: 1rem; } }
</style>
