<script setup lang="ts">
import { computed, ref } from "vue";
import { RouterLink, useRoute } from "vue-router";

const route = useRoute();
const courseId = computed(() => typeof route.query.courseId === "string" ? route.query.courseId : "");
const diagramUrl = `${import.meta.env.BASE_URL}diagrams/memory-address-translation.svg`;
const selected = ref<Record<string, string>>({});
const submitted = ref<Record<string, boolean>>({});

const questions = [
  {
    id: "relocation",
    prompt: "一个进程的基址是 4096，界限是 1000。它访问逻辑地址 980，结果是什么？",
    options: [
      ["A", "访问物理地址 5076"],
      ["B", "访问物理地址 4980"],
      ["C", "因为 980 接近 1000，触发保护异常"]
    ],
    answer: "A",
    explanation: "先查 0 ≤ 980 < 1000，合法；再算 4096 + 980 = 5076。B 把加法算错了；C 把“接近界限”误当成“越过界限”。"
  },
  {
    id: "move",
    prompt: "进程搬到新位置，基址从 4096 改为 8192，界限仍为 1000。同一条指令继续访问逻辑地址 120，哪项正确？",
    options: [
      ["A", "必须修改程序指令里的逻辑地址为 8312"],
      ["B", "逻辑地址不变，物理地址变为 8312"],
      ["C", "逻辑地址不变，物理地址仍为 4216"]
    ],
    answer: "B",
    explanation: "120 仍在合法范围内。动态重定位改的是基址寄存器，程序继续使用逻辑地址 120；物理地址现在是 8192 + 120 = 8312。A 把程序地址与物理地址混了，C 忘了基址已经变了。"
  }
] as const;

function submit(id: string): void {
  if (selected.value[id]) submitted.value[id] = true;
}

function retry(id: string): void {
  submitted.value[id] = false;
  selected.value[id] = "";
}
</script>

<template>
  <main class="memory-sample learning-page">
    <nav class="memory-sample-top-nav" aria-label="内存管理样板单元">
      <RouterLink :to="{ name: 'exam-408', query: { courseId } }">← 返回 408 路线</RouterLink>
      <ol>
        <li v-for="number in 8" :key="number">
          <RouterLink :to="{ name: 'memory-module-sample', query: { courseId, unit: String(number) } }" :aria-current="number === 1 ? 'page' : undefined">{{ number }}</RouterLink>
        </li>
      </ol>
    </nav>
    <header class="memory-sample-header">
      <p class="route-kicker">408 原创教学样板 · 内存管理 · 单元 1／8</p>
      <h1>地址空间、重定位与保护</h1>
      <p>程序写下的地址，为什么不一定是内存里的地址？先把这件事讲明白，再谈分页和虚拟内存。</p>
      <p class="memory-sample-note">本页是待教学审核的独立样板；自测不计入阶段成绩，不替代当前正式课程。</p>
    </header>

    <div class="memory-sample-layout">
      <aside class="memory-sample-outline" aria-label="本课目录">
        <a href="#memory-problem">先看问题</a>
        <a href="#memory-mechanism">搞懂机制</a>
        <a href="#memory-diagram">看图换算</a>
        <a href="#memory-practice">自己试一试</a>
        <a href="#memory-links">接下来学什么</a>
      </aside>

      <article class="memory-sample-body">
        <section id="memory-problem">
          <h2>同一个“120”，怎么会指向不同位置？</h2>
          <p>想象你住在一栋可以整体搬家的公寓里。你告诉朋友“进门后第 120 号房”，说的是<strong>公寓内部的号码</strong>；搬家师傅需要知道整栋公寓如今从哪一号地块开始，才能找到地图上的实际位置。</p>
          <p>程序里的逻辑地址像“内部号码”，物理地址才是主存里的实际位置。进程换了住处，程序不必把每条指令里的地址挨个改掉：硬件拿当前的<strong>基址</strong>做转换。不过公寓不能随便闯邻居家，所以在转换前还得查<strong>界限</strong>。</p>
          <p>这个类比只解释基址—界限这一种简单模型。真实系统常用分页、多级页表与权限位；后面几课会换上更接近现代机器的地图。</p>
        </section>

        <section id="memory-mechanism">
          <h2>两道关：先问能不能去，再问去哪里</h2>
          <p>把逻辑地址记作 <code>x</code>，合法范围是 <code>0 ≤ x &lt; 界限</code>。只有检查通过，才计算 <code>物理地址 = 基址 + x</code>。顺序不能反过来：越界访问没有合法物理地址，不是“算出来以后再提醒一下”。</p>
          <p>例如基址 4096、界限 1000：逻辑地址 120 合法，对应物理地址 4216；逻辑地址 1200 越界，触发保护异常。别写 5296，它是一道看似会加法、实则忘了门卫的典型错题。</p>
          <p>这里还有一道常考的分辨题：<strong>重定位</strong>解决“放在哪里”，<strong>保护</strong>解决“有没有资格访问”。仅改变基址，不能代替范围与权限检查。</p>
        </section>

        <figure id="memory-diagram" class="memory-sample-figure">
          <img :src="diagramUrl" alt="逻辑地址先做界限检查，合法时与基址相加得到物理地址；越界时转向保护异常。" />
          <figcaption>地址转换的先后顺序。图中红色路线是越界反例，绝不会先抵达物理地址。</figcaption>
        </figure>

        <section id="memory-practice">
          <h2>自己试一试</h2>
          <p>先选、再看解析。这里的题是原创随堂自测，不占正式组卷机会。</p>
          <div v-for="item in questions" :key="item.id" class="memory-sample-question">
            <fieldset :disabled="submitted[item.id]">
              <legend>{{ item.prompt }}</legend>
              <label v-for="option in item.options" :key="option[0]">
                <input v-model="selected[item.id]" type="radio" :name="`memory-${item.id}`" :value="option[0]" />
                <span>{{ option[0] }}. {{ option[1] }}</span>
              </label>
            </fieldset>
            <button v-if="!submitted[item.id]" type="button" :disabled="!selected[item.id]" @click="submit(item.id)">提交这题</button>
            <div v-else class="memory-sample-feedback" role="status">
              <p>{{ selected[item.id] === item.answer ? "答对了。" : "这题还差一步。" }}正确选项是 {{ item.answer }}。</p>
              <p>{{ item.explanation }}</p>
              <button type="button" class="secondary-button" @click="retry(item.id)">重新作答</button>
            </div>
          </div>
        </section>

        <section id="memory-links">
          <h2>接下来学什么</h2>
          <p>本课的基址—界限模型要求进程占一段连续空间。下一单元看连续分配为什么会被碎片卡住，再用分页理解“明明总内存够，为什么还装不进去”怎么被改变。</p>
          <RouterLink :to="{ name: 'memory-module-sample', query: { courseId, unit: '2' } }">继续：连续分配与碎片 →</RouterLink>
        </section>
      </article>
    </div>
  </main>
</template>

<style scoped>
.memory-sample { max-width: 1120px; }
.memory-sample-top-nav { display: flex; justify-content: space-between; align-items: center; gap: 1rem; margin-bottom: 2.5rem; }
.memory-sample-top-nav ol { display: flex; flex-wrap: wrap; gap: .35rem; margin: 0; padding: 0; list-style: none; }
.memory-sample-top-nav ol a { display: grid; place-items: center; min-width: 2.3rem; min-height: 2.3rem; border: 1px solid #bed0bf; border-radius: 50%; color: #245c48; text-decoration: none; }
.memory-sample-top-nav ol a[aria-current="page"] { background: #245c48; color: white; }
.memory-sample-header { max-width: 850px; padding-bottom: 1.8rem; border-bottom: 1px solid #bfcfc3; }
.memory-sample-header h1 { font-size: clamp(2.3rem, 5vw, 4.2rem); line-height: 1.12; letter-spacing: -.04em; }
.memory-sample-header > p:not(.route-kicker) { font-size: 1.06rem; line-height: 1.8; }
.memory-sample-header .memory-sample-note { font-size: .9rem !important; color: #71543b; }
.memory-sample-layout { display: grid; grid-template-columns: 190px minmax(0, 1fr); gap: clamp(2rem, 6vw, 5.5rem); margin-top: 2.5rem; }
.memory-sample-outline { align-self: start; position: sticky; top: 1.5rem; display: grid; gap: .8rem; border-left: 2px solid #a7c4b1; padding-left: 1rem; }
.memory-sample-outline a { color: #245c48; text-decoration-thickness: 1px; text-underline-offset: 3px; }
.memory-sample-body { max-width: 740px; }
.memory-sample-body section { scroll-margin-top: 1rem; margin-bottom: 3rem; }
.memory-sample-body h2 { font-size: clamp(1.5rem, 3vw, 2rem); line-height: 1.3; margin-bottom: 1rem; }
.memory-sample-body p { font-size: 1.04rem; line-height: 1.95; margin-bottom: 1rem; }
.memory-sample-body code { padding: .15rem .35rem; background: #e4ebe3; border-radius: .3rem; white-space: normal; }
.memory-sample-figure { margin: 1rem 0 3rem; padding: 1rem; border: 1px solid #c7d8c9; border-radius: 1rem; background: #f9fbf7; }
.memory-sample-figure img { display: block; width: min(100%, 440px); height: auto; margin: auto; }
.memory-sample-figure figcaption { margin-top: .75rem; color: #526257; line-height: 1.6; }
.memory-sample-question { margin: 1.5rem 0; padding: 1.3rem 0; border-top: 1px solid #cad5ca; }
.memory-sample-question fieldset { padding: 0; margin: 0 0 1rem; border: 0; }
.memory-sample-question legend { font-weight: 700; line-height: 1.7; margin-bottom: .8rem; }
.memory-sample-question label { display: flex; align-items: flex-start; gap: .65rem; margin: .55rem 0; line-height: 1.65; cursor: pointer; }
.memory-sample-question input { margin-top: .4rem; }
.memory-sample-feedback { margin-top: 1rem; padding: 1rem 1.2rem; border-left: 3px solid #245c48; background: #edf4ed; }
.memory-sample-feedback p { margin-bottom: .6rem; }
@media (max-width: 720px) {
  .memory-sample-top-nav { align-items: flex-start; flex-direction: column; }
  .memory-sample-top-nav ol { gap: .5rem; }
  .memory-sample-layout { display: block; margin-top: 1.5rem; }
  .memory-sample-outline { position: static; display: flex; overflow-x: auto; gap: 1.1rem; padding: .75rem 0; margin-bottom: 2rem; border-left: 0; border-bottom: 1px solid #a7c4b1; white-space: nowrap; }
  .memory-sample-body p { font-size: 1rem; }
  .memory-sample-question { padding: 1rem 0; }
}
</style>
