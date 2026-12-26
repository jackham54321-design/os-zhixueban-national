<script setup lang="ts">
import { useId } from 'vue'

defineProps<{ selected: number; passed: number[]; motion: boolean }>()
const emit = defineEmits<{ select: [chapter: number] }>()

const uid = `terrain-${useId()}`
const refId = (name: string) => `#${uid}-${name}`
const paint = (name: string) => `url(${refId(name)})`

const chapters = [
  { id: 1, title: '操作系统引论', label: '系统引论', model: 'terminal', point: [83, 146], compact: [55, 92], top: '#F3F8BF', front: '#D5D996', side: '#92976B' },
  { id: 2, title: '进程、线程与同步互斥', label: '进程与线程', model: 'threads', point: [245, 103], compact: [172, 76], top: '#ECE7FF', front: '#D1C8F1', side: '#9691B2' },
  { id: 3, title: '处理机调度与死锁', label: '调度与死锁', model: 'scheduler', point: [407, 145], compact: [299, 98], top: '#FFE4CF', front: '#EAC4AD', side: '#AC8F7D' },
  { id: 4, title: '存储器管理与分页', label: '存储器管理', model: 'memory', point: [582, 106], compact: [248, 197], top: '#E2EEE6', front: '#BCD0BD', side: '#85998A' },
  { id: 5, title: '虚拟存储器', label: '虚拟存储器', model: 'pages', point: [608, 278], compact: [104, 188], top: '#EBE6FF', front: '#CCC4E7', side: '#9C93AE' },
  { id: 6, title: 'I/O 设备', label: 'I/O 设备', model: 'ports', point: [437, 312], compact: [56, 302], top: '#DEFAEF', front: '#B6DECC', side: '#7EAA97' },
  { id: 7, title: '文件管理', label: '文件管理', model: 'files', point: [274, 267], compact: [176, 289], top: '#F6E7CA', front: '#DEC7A6', side: '#A9977C' },
  { id: 8, title: '磁盘与文件系统可靠性', label: '磁盘可靠性', model: 'disk', point: [98, 310], compact: [298, 307], top: '#E6ECF4', front: '#CAD1DC', side: '#929CA9' },
] as const

const desktop = {
  width: 700, height: 407,
  rails: [
    'M83 150 128 171Q133 173 138 170L206 137 206 126 245 107',
    'M245 107 294 84Q298 82 303 85L359 112 359 126 407 149',
    'M407 149 450 169Q455 171 459 169L524 138 524 129 553 115 566 118 582 110',
    'M582 110 636 135Q641 138 641 143V151L657 159Q662 162 662 167V222Q662 226 658 228L608 252V282',
    'M608 282 558 306Q553 309 548 306L528 297Q523 295 518 297L479 316 461 307 437 316',
    'M437 316 386 340Q382 342 377 339L319 311 319 293 274 271',
    'M274 271 226 248Q222 246 217 249L166 274V283L98 314',
  ],
}
const compact = {
  width: 360, height: 373,
  rails: [
    'M55 95 81 108Q85 110 89 108L125 91 125 83 147 72 155 76 172 79',
    'M172 79 196 67Q200 65 204 68L242 87 253 82 267 89 279 93 299 101',
    'M299 101 333 119Q337 121 337 126V147Q337 151 333 153L280 177 280 184 248 200',
    'M248 200 219 216Q216 217 213 216L168 196 158 201 141 193 130 198 104 191',
    'M104 191 52 217Q48 219 48 223V235L30 244Q26 246 26 250V278L56 305',
    'M56 305 83 318Q88 320 92 318L120 305 120 297 144 285 155 289 176 292',
    'M176 292 207 276Q211 274 215 277L250 294 261 289 275 297 298 310',
  ],
}
const layouts = [desktop, compact]

function nodeStyle(chapter: (typeof chapters)[number]) {
  return {
    '--dx': `${chapter.point[0] / desktop.width * 100}%`, '--dy': `${chapter.point[1] / desktop.height * 100}%`,
    '--mx': `${chapter.compact[0] / compact.width * 100}%`, '--my': `${chapter.compact[1] / compact.height * 100}%`,
    '--tile-top': chapter.top, '--tile-front': chapter.front, '--tile-side': chapter.side,
  }
}
</script>

<template>
  <div class="chapter-terrain" role="group" aria-label="八章课程知识地图" :class="{ 'can-move': motion }">
    <svg class="terrain-library" width="0" height="0" aria-hidden="true" focusable="false" xmlns="http://www.w3.org/2000/svg">
      <defs>
        <linearGradient :id="`${uid}-ivory`" x2=".3" y2="1" gradientUnits="objectBoundingBox">
          <stop stop-color="#FFFFED"/><stop offset=".46" stop-color="#F6F2D9"/><stop offset="1" stop-color="#DAD8B7"/>
        </linearGradient>
        <linearGradient :id="`${uid}-steel`" x1="0" y1="0" x2="1" y2=".8">
          <stop stop-color="#FCFFFC"/><stop offset=".23" stop-color="#ACB7BB"/><stop offset=".48" stop-color="#EDF3F5"/><stop offset=".7" stop-color="#A9B2BA"/><stop offset="1" stop-color="#697A83"/>
        </linearGradient>
        <linearGradient :id="`${uid}-glass`" x2=".7" y2="1"><stop stop-color="#0F2826"/><stop offset=".54" stop-color="#27453B"/><stop offset="1" stop-color="#416954"/></linearGradient>
        <linearGradient :id="`${uid}-mint`" x2="1" y2=".8"><stop stop-color="#B5FFCC"/><stop offset=".58" stop-color="#65E6BB"/><stop offset="1" stop-color="#2DA783"/></linearGradient>
        <linearGradient :id="`${uid}-plum`" x2=".8" y2="1"><stop stop-color="#ECE4FF"/><stop offset=".53" stop-color="#BAB0FF"/><stop offset="1" stop-color="#8878E0"/></linearGradient>
        <linearGradient :id="`${uid}-apricot`" x2=".72" y2="1"><stop stop-color="#FFDEB1"/><stop offset=".48" stop-color="#FFAA83"/><stop offset="1" stop-color="#E67F55"/></linearGradient>
        <linearGradient :id="`${uid}-gold`" x2="1" y2=".7"><stop stop-color="#FFF3A3"/><stop offset=".45" stop-color="#E6B34F"/><stop offset=".75" stop-color="#FFE28A"/><stop offset="1" stop-color="#B9802B"/></linearGradient>
        <linearGradient :id="`${uid}-platter`" x1=".12" y1="0" x2=".82" y2="1"><stop stop-color="#EFF7FF"/><stop offset=".22" stop-color="#9FAEBB"/><stop offset=".42" stop-color="#F5FAEE"/><stop offset=".56" stop-color="#B2C4DF"/><stop offset=".72" stop-color="#ECEDFF"/><stop offset="1" stop-color="#8996A1"/></linearGradient>
        <radialGradient :id="`${uid}-ground-shadow`"><stop stop-color="#465144" stop-opacity=".38"/><stop offset=".48" stop-color="#596052" stop-opacity=".19"/><stop offset="1" stop-color="#596052" stop-opacity="0"/></radialGradient>
        <radialGradient :id="`${uid}-halo`"><stop stop-color="#9EAEFF" stop-opacity=".65"/><stop offset="1" stop-color="#A0B1FF" stop-opacity="0"/></radialGradient>
        <pattern :id="`${uid}-grid`" width="38" height="19" patternUnits="userSpaceOnUse"><path d="m0 0 38 19M38 0 0 19" fill="none" stroke="#A8AE98" stroke-width=".55" opacity=".35"/><circle cx="19" cy="9.5" r=".82" fill="#A2AD94" opacity=".42"/></pattern>

        <g :id="`${uid}-platform`" stroke-linejoin="round">
          <path d="M-45 3-2-17Q0-18 3-17L46 4 46 10 3 31Q0 32-3 31L-45 11Z" fill="#62675B"/>
          <path d="M-42 9-2 28Q0 29 2 28L44 8" fill="none" stroke="#F6F5DC" stroke-width="1.1" opacity=".65"/>
          <path d="M-48-3 0 17V28L-46 7Q-48 6-48 3Z" fill="var(--tile-front)" stroke="#6F7563" stroke-width=".8"/>
          <path d="M0 17 48-3V3Q48 6 45 7L2 28 0 28Z" fill="var(--tile-side)" stroke="#61695F" stroke-width=".8"/>
          <path d="M-47-5-4-25Q0-27 4-25L47-5Q50-3 47-1L4 20Q0 22-4 20L-47-1Q-50-3-47-5Z" fill="var(--tile-top)" stroke="#717865" stroke-width=".95"/>
          <path d="M-44-4-3-23Q0-24 3-23L43-4" fill="none" stroke="#FFFFF8" stroke-width="1.5"/>
          <path d="M-45 .4-3 20Q0 21.4 3 20L45 .4" fill="none" stroke="#FFFFF6" stroke-width="1.5" opacity=".85"/>
          <path d="m-39 6 10 4.8m2.4 1.1 2.8 1.3m46.8 2 11-5.2" fill="none" stroke="#637267" stroke-width="1.5" stroke-linecap="round" opacity=".6"/>
          <path d="m-20 12 8 3.8" fill="none" stroke="#FFFFF0" stroke-linecap="round" opacity=".7"/>
          <g fill="#697766"><ellipse cx="-38" cy="-3" rx="1.65" ry=".85"/><ellipse cx="37" cy="-3" rx="1.65" ry=".85"/><ellipse cx="0" cy="15.5" rx="1.65" ry=".85"/></g>
        </g>

        <!-- A cast terminal shell with a recessed phosphor display and separate keyboard. -->
        <g :id="`${uid}-terminal`" stroke-linejoin="round" stroke-linecap="round">
          <ellipse cx="1" cy="-1" rx="29" ry="8" :fill="paint('ground-shadow')"/>
          <path d="M-9-10 7-17 20-11 20-7 5 0-9-6Z" fill="#6C7466" stroke="#485046"/>
          <path d="m-5-13 14-5 5 3v6L3-4l-8-4Z" fill="#B9C0A2"/>
          <path d="M-25-49-9-57Q-7-58-4-56L22-44Q24-43 24-40V-15L9-7-25-23Z" :fill="paint('ivory')" stroke="#545B4A" stroke-width="1.2"/>
          <path d="m7-34 16-8v26L9-8 7-11Z" fill="#A8AD8E" stroke="#697259" stroke-width="1"/>
          <path d="m10-33 10-5m-10 8 10-5m-10 8 8-4" fill="none" stroke="#6B795F" stroke-width="1.35"/>
          <g transform="matrix(1 .46 0 1 -25 -49)">
            <rect x="0" y="0" width="34" height="27" rx="3" :fill="paint('ivory')" stroke="#656E58"/>
            <rect x="3.3" y="3" width="26" height="16.8" rx="2.8" fill="#9EA38A"/>
            <rect x="4.5" y="4.2" width="23.8" height="14.2" rx="2.2" :fill="paint('glass')" stroke="#50604B"/>
            <path d="m8 8 3 2.5-3 2.2m6 .4h5" fill="none" stroke="#D9F45C" stroke-width="1.7"/>
            <path d="M6.8 6.2h12" stroke="#85AA83" stroke-width=".7" opacity=".65"/>
            <rect x="22.8" y="22.4" width="5.2" height="1.35" rx=".6" fill="#839077"/><circle cx="30.3" cy="23" r=".95" fill="#BDD745"/>
          </g>
          <path d="m-25-13 23 10 12-6-23-10Z" fill="#EFF0D4" stroke="#626C58"/><path d="m-25-13 23 10 12-6v3L-2 0-25-10Z" fill="#A8B191" stroke="#65725D" stroke-width=".7"/>
          <path d="m-19-13 16 7m-13-8 15 7m-7 0 5 2" fill="none" stroke="#778471" stroke-width="1.1" stroke-dasharray="1.7 1.3"/>
        </g>

        <!-- Raised execution boards share a bus and a three-lamp semaphore. -->
        <g :id="`${uid}-thread-card`" stroke-linejoin="round">
          <path d="M0 0 4-2 24 7 20 9Z" fill="#F2ECFF" stroke="#5D5679" stroke-width=".7"/><path d="m20 9 4-2v17l-4 2Z" fill="#7262A9" stroke="#51476D" stroke-width=".8"/>
          <g transform="matrix(1 .45 0 1 0 0)"><rect width="20" height="17" rx="1.3" :fill="paint('plum')" stroke="#5B5279"/><path d="M3 4h11M3 7h6m3 0h4" stroke="#FAF6FF" stroke-width="1.3"/><path d="M3 12h5l2-2h6" fill="none" stroke="#655885"/><path d="M4 17v3m3-3v3m3-3v3m3-3v3m3-3v3" stroke="#A68443" stroke-width="1.2"/></g>
        </g>
        <g :id="`${uid}-threads`" stroke-linejoin="round" stroke-linecap="round">
          <ellipse cx="1" cy="-2" rx="32" ry="8" :fill="paint('ground-shadow')"/>
          <path d="m-30-9 32-15 28 13v6L-2 10-30-3Z" fill="#7B8492" stroke="#526070"/><path d="m-30-9 32-15 28 13L-2 4Z" fill="#DCE3EC" stroke="#747F85"/>
          <path d="m-24-8 19 9 7-3m-20-9 14 6 9-4 9 4m-6-10 11 5" fill="none" stroke="#526DD3" stroke-width="1.6"/>
          <use :href="refId('thread-card')" transform="translate(-8 -50)"/><use :href="refId('thread-card')" transform="translate(-18 -39)"/><use :href="refId('thread-card')" transform="translate(-27 -28)"/>
          <path d="m13-17 13-6 4 2v5l-13 7-4-2Z" fill="#9AA5A2" stroke="#59635E"/>
          <path d="m15-36 4-2 8 4v20l-4 2-8-4Z" fill="#353E46" stroke="#4E5B62"/><path d="m23-32 4-2v20l-4 2Z" fill="#74838A"/>
          <g transform="matrix(1 .44 0 1 16 -34)"><circle cx="3" cy="3" r="1.75" fill="#FFAA83"/><circle cx="3" cy="8" r="1.75" fill="#D9F45C"/><circle cx="3" cy="13" r="1.75" fill="#65E6BB"/></g>
        </g>

        <g :id="`${uid}-scheduler`" stroke-linecap="round" stroke-linejoin="round">
          <ellipse cx="1" cy="-2" rx="31" ry="8" :fill="paint('ground-shadow')"/>
          <path d="m-27-7 26-13 27 12v6L0 10-27-2Z" fill="#AE7963" stroke="#6C574E"/><path d="m-27-7 26-13 27 12L0 4Z" fill="#F8CCA5" stroke="#95735E"/>
          <path d="m-19-11 8-4v-8l9 4v11l-9 4Z" fill="#826B59" stroke="#635746"/>
          <path d="M-11-49Q-4-55 3-51L16-45Q26-39 25-26Q25-13 17-9L9-5-7-15Z" :fill="paint('apricot')" stroke="#865F50" stroke-width="1.2"/>
          <g transform="matrix(1 .44 -.03 1 -8 -30)">
            <ellipse cx="2" cy="0" rx="19" ry="22" fill="#C67959" stroke="#805845"/><ellipse cx="1" cy="-1" rx="18.3" ry="21" :fill="paint('apricot')" stroke="#F9D5AE"/>
            <ellipse cx="1" cy="-1" rx="14.6" ry="17.2" fill="#404943"/><ellipse cx="1" cy="-1" rx="13.2" ry="15.7" fill="#FCF5CE"/>
            <path d="M1-14v2m10 11H9M1 12v-2m-10-11h2M8-10 7-9m-13-1 1 1m13 16L7 6m-13 1 1-1" stroke="#6F7161" stroke-width="1.3"/>
            <path d="M1-1v-9m0 9 7 2" fill="none" stroke="#384EB3" stroke-width="2.2"/><circle cx="1" cy="-1" r="1.9" fill="#EF9B66"/>
          </g>
          <path d="m13-5 6-3m-9 6 3-1.5m7-8 3-1.5" stroke="#D9F45C" stroke-width="2"/>
        </g>

        <g :id="`${uid}-dimm`" stroke-linejoin="round">
          <path d="M0 0 3-1.7 39 15l-3 1.5Z" fill="#B9F9BE" stroke="#3E6A59" stroke-width=".7"/><path d="m36 16.5 3-1.5v18l-3 2Z" fill="#3C826B"/>
          <g transform="matrix(1 .46 0 1 0 0)"><path d="M0 1Q0 0 1 0h34l1 1v16H0Z" :fill="paint('mint')" stroke="#365F4E"/>
            <path d="M1 16h15v3H1zm18 0h16v3H19z" :fill="paint('gold')"/><path d="M3 17.6h11m7 0h12" stroke="#9E7422" stroke-width="1.5" stroke-dasharray=".7 1.35"/>
            <g fill="#384845" stroke="#233C38" stroke-width=".6"><rect x="3" y="4" width="7" height="8.2" rx=".7"/><rect x="13" y="4" width="7" height="8.2" rx=".7"/><rect x="23" y="4" width="7" height="8.2" rx=".7"/></g>
            <path d="M4 5.4h4m6 0h4m6 0h4" stroke="#8FA69E" stroke-width=".8"/><path d="M3 14h8l2-1h5m13-7h2v6h-2" fill="none" stroke="#DAF1A7" stroke-width=".7"/><circle cx="32.7" cy="2.8" r=".8" fill="#F5D773"/>
          </g>
        </g>
        <g :id="`${uid}-memory`" stroke-linejoin="round">
          <ellipse cx="1" cy="-2" rx="33" ry="8" :fill="paint('ground-shadow')"/>
          <path d="m-31-8 21-10 39 18-21 11-39-18Z" fill="#A6B5A7" stroke="#63786A"/><path d="m-29-8 19-9 36 17-19 9Z" fill="#D2E4C9"/>
          <use :href="refId('dimm')" transform="translate(-8 -49)"/><path d="m-12-26 40 18" stroke="#53645B" stroke-width="3.2"/>
          <use :href="refId('dimm')" transform="translate(-19 -39)"/><path d="m-22-17 40 18" stroke="#53645B" stroke-width="3.2"/>
          <use :href="refId('dimm')" transform="translate(-30 -29)"/>
          <path d="m-32-11 5 2v6l-5-2Zm34 16 6 2V1L2-2Z" fill="#E5E3C5" stroke="#6D7C68" stroke-width=".8"/>
        </g>

        <g :id="`${uid}-page`" stroke-linejoin="round"><path d="M-27-3 0-16 29-3v4L2 14-27 1Z" fill="#8577BE" stroke="#5F5881"/><path d="M-27-3 0-16 29-3 2 10Z" :fill="paint('plum')" stroke="#766A9B"/><path d="m-24-3 24-11 25 11" fill="none" stroke="#F9F4FF" stroke-width="1.1"/><path d="m8 8 15-7" stroke="#E1D9FF" stroke-width="1.3"/></g>
        <g :id="`${uid}-pages`" stroke-linejoin="round" stroke-linecap="round">
          <ellipse cx="2" cy="0" rx="33" ry="9" :fill="paint('ground-shadow')"/>
          <use :href="refId('page')" transform="translate(-3 -5)"/><use :href="refId('page')" transform="translate(1 -12)"/><use :href="refId('page')" transform="translate(4 -19)"/>
          <path d="M-22-22v-5m44 5v-6M3-7v-7" stroke="#7E79B6" stroke-width="1" stroke-dasharray="1.5 2"/>
          <use :href="refId('page')" transform="translate(-2 -33)"/>
          <g transform="matrix(1 .46 -1 .46 -3 -46)"><rect width="23" height="22" rx=".85" fill="#E5E2FF" stroke="#8981C1"/><path d="M7.5 0v22M15.5 0v22M0 7h23M0 14.5h23" fill="none" stroke="#9C96C9" stroke-width=".8"/><rect x="8" y="7.6" width="7" height="6.3" rx=".5" fill="#3855FF"/><rect x=".8" y=".8" width="6" height="5.6" fill="#D9F45C"/></g>
          <path d="m-23-31 6 2.8" stroke="#F8F2FF" stroke-width="1.4"/>
        </g>

        <g :id="`${uid}-ports`" stroke-linejoin="round" stroke-linecap="round">
          <ellipse cx="0" cy="-2" rx="34" ry="8" :fill="paint('ground-shadow')"/>
          <path d="M2-22C0-35 8-43 17-42c8 1 13 11 10 17-2 6 1 9 7 7" fill="none" stroke="#43534F" stroke-width="5"/><path d="M2-23C1-35 8-41 17-41c7 1 11 9 9 15" fill="none" stroke="#91A398" stroke-width="1.3"/>
          <path d="m29-20 5-3 5 2v5l-5 3-5-2Z" fill="#556965" stroke="#42524F"/><path d="m34-23 5-3 4 2v4l-5 3v-4Z" :fill="paint('steel')" stroke="#74817C" stroke-width=".8"/>
          <path d="M-32-25-9-36Q-7-37-5-36L22-24Q25-22 25-20v16L4 7-32-9Z" :fill="paint('mint')" stroke="#486E61" stroke-width="1.2"/>
          <path d="m3-7 21-11v14L3 7Z" fill="#599D85" stroke="#486E61" stroke-width=".9"/><path d="m7-4 12-6m-12 9 12-6" stroke="#2F7763" stroke-width="1.5"/>
          <g transform="matrix(1 .45 0 1 -32 -25)"><rect width="36" height="16" rx="2" fill="#D5F3DB" stroke="#59796A"/>
            <rect x="3.2" y="4.2" width="13.4" height="7" rx="1.2" fill="#A7B7B0" stroke="#647B70"/><rect x="4.3" y="5.2" width="11.1" height="4.8" rx=".65" fill="#344F5C"/><path d="M6 8.6h7.5" stroke="#6888FF" stroke-width="1.8"/>
            <rect x="20" y="4.2" width="12.5" height="7" rx="2.9" fill="#99ACA2" stroke="#647B70"/><rect x="21.2" y="5.7" width="10" height="3.9" rx="1.8" fill="#3C514B"/><path d="M23 7.9h6" stroke="#B4D2BC" stroke-width=".8"/>
          </g><path d="m-18-25 10-5 8 4-10 5Z" fill="#CEF9C5" stroke="#7DA68C" stroke-width=".7"/><ellipse cx="8" cy="-23" rx="2.8" ry="1.3" fill="#D9F45C"/>
        </g>

        <g :id="`${uid}-files`" stroke-linejoin="round" stroke-linecap="round">
          <ellipse cx="1" cy="-2" rx="33" ry="8" :fill="paint('ground-shadow')"/>
          <path d="M-27-37-20-41-13-38-11-43-3-47 23-35Q25-34 25-32l-3 28-16 9-29-14Z" fill="#DFA15C" stroke="#886341"/>
          <path d="m-26-37 9-5 8 4 2-5 5-3 25 12-15 7Z" :fill="paint('gold')" stroke="#997247" stroke-width=".8"/>
          <path d="m-18-35 27 12 14-7-27-13Z" fill="#916642"/>
          <path d="m-16-37 24 10 9-4 3 1-2 21-12 6-25-11Z" fill="#DAE1F4" stroke="#79859A" stroke-width=".8"/><path d="m-18-32 8-4 24 11-2 21-8 4-24-12Z" fill="#E3FADE" stroke="#819E8A" stroke-width=".8"/>
          <path d="m-21-29 9-4 23 10-2 21-9 4-22-12Z" fill="#FFFAE7" stroke="#A59E81" stroke-width=".8"/>
          <path d="m-29-30 9-4 6 3 2 4 19 8 7-3-5 26-7 5-27-13Z" fill="#F5BD70" stroke="#93734F" stroke-width="1.1"/>
          <path d="m-29-30 8-3 7 3 2 4 19 8-6 25-27-13Z" :fill="paint('apricot')" stroke="#9B6A48" stroke-width=".9"/><path d="m-26-27 6-2 5 2 2 4 15 7" fill="none" stroke="#FFE5BC" stroke-width="1.3"/>
          <path d="m11-15 9-5-4 14-8 8Z" fill="#B7804D" stroke="#94643E" stroke-width=".7"/><g transform="matrix(1 .45 -.16 1 -22 -18)"><rect width="12" height="5.5" rx="1" fill="#FFF2C5" stroke="#B38962" stroke-width=".65"/><path d="M2 2.8h7.5" stroke="#9E8F70" stroke-width=".8"/></g>
        </g>

        <g :id="`${uid}-disk`" stroke-linejoin="round" stroke-linecap="round">
          <ellipse cx="1" cy="-2" rx="34" ry="8" :fill="paint('ground-shadow')"/>
          <path d="M-33-16-6-31Q-3-32 0-31L31-16Q34-14 33-11l-1 10L4 13Q1 14-2 12L-32-2Q-34-3-34-5Z" fill="#6E7C82" stroke="#4A575F" stroke-width="1.2"/>
          <path d="M-33-17-6-31Q-3-33 0-31L31-17Q35-15 31-13L4 1Q1 3-2 1L-33-13Q-36-15-33-17Z" :fill="paint('steel')" stroke="#627178"/>
          <path d="M-28-16-4-28 27-15 1-2Z" fill="#50606A" stroke="#DEE4E8"/>
          <ellipse cx="-1" cy="-18" rx="20.4" ry="10" fill="#84929E" stroke="#46545F"/><ellipse cx="-1" cy="-20" rx="20.3" ry="10" :fill="paint('platter')" stroke="#DDE6E8" stroke-width=".8"/>
          <g fill="none" stroke="#8594A4" stroke-width=".65" opacity=".75"><ellipse cx="-1" cy="-20" rx="17.5" ry="8.4"/><ellipse cx="-1" cy="-20" rx="13.7" ry="6.4"/></g>
          <path d="m-1-20 8-9q3 1 5 2Zm-1 0-9 9q-3-1-5-2Z" fill="#FCFCF1" opacity=".67"/><ellipse cx="-1" cy="-20" rx="5.3" ry="2.7" fill="#607686" stroke="#E5EDF0"/><ellipse cx="-1" cy="-20.6" rx="2" ry="1" fill="#BFCBCA"/>
          <path d="m11-8 5-3 6 2v3l-6 3-6-2Z" fill="#778A9A" stroke="#415765"/><path d="m15-7-12-9-3-.8 1-1.7 5 .5 13 8Z" :fill="paint('gold')" stroke="#776644" stroke-width=".8"/><ellipse cx="16.3" cy="-8" rx="3.1" ry="1.7" fill="#DCE3E0" stroke="#647780" stroke-width=".7"/>
          <path d="m-29-7 7 3m3 1.4 6 2.7" stroke="#B4C0C8" stroke-width="1.3"/><path d="m7 6 13-6v3L7 9Z" fill="#303F47"/><path d="m10 6 7-3" stroke="#DAB66A" stroke-width="1.5" stroke-dasharray="1 1"/>
          <g fill="#E7EEF0" stroke="#758189" stroke-width=".5"><ellipse cx="-29" cy="-15" rx="1.4" ry=".7"/><ellipse cx="1" cy="-3.6" rx="1.4" ry=".7"/><ellipse cx="27" cy="-15" rx="1.4" ry=".7"/></g>
        </g>
      </defs>
    </svg>

    <div class="terrain-stage">
      <svg v-for="(layout, index) in layouts" :key="layout.width" class="terrain-floor" :class="index ? 'floor-compact' : 'floor-wide'" :viewBox="`0 0 ${layout.width} ${layout.height}`" aria-hidden="true" focusable="false">
        <rect width="100%" height="100%" :fill="paint('grid')"/>
        <g fill="none" stroke-linecap="round" stroke-linejoin="round">
          <g v-for="(rail, i) in layout.rails" :key="rail">
            <path :d="rail" stroke="#777E6C" opacity=".16" stroke-width="6.8" transform="translate(0 2)"/>
            <path :d="rail" :stroke="passed.includes(i + 1) && passed.includes(i + 2) ? '#66826F' : '#8B9082'" stroke-width="4.4"/>
            <path :d="rail" :stroke="passed.includes(i + 1) && passed.includes(i + 2) ? '#AEEDBA' : '#F7F6E8'" stroke-width="2.25"/>
            <path v-if="motion && (selected===i+1 || selected===i+2)" :key="selected"
              :d="rail" class="rail-pulse" :class="{reverse:selected===i+1}"
              stroke="#3855ff" stroke-width="3.6" pathLength="100" stroke-dasharray="12 100"/>
          </g>
        </g>
      </svg>

      <button v-for="chapter in chapters" :key="chapter.id" class="terrain-key" type="button" :class="{ 'is-selected': selected === chapter.id, 'is-passed': passed.includes(chapter.id) }" :style="nodeStyle(chapter)" :aria-label="`第 ${chapter.id} 章，${chapter.title}${passed.includes(chapter.id) ? '，已完成' : ''}`" :aria-pressed="selected === chapter.id" @click="emit('select', chapter.id)">
        <svg class="key-drawing" viewBox="-58 -70 116 105" aria-hidden="true" focusable="false">
          <ellipse cx="2" cy="15" rx="54" ry="20" :fill="paint('ground-shadow')"/>
          <ellipse class="selection-glow" cx="0" cy="9" rx="58" ry="23" :fill="paint('halo')"/>
          <path class="selection-ring" d="M-51-1-3-24Q0-25 3-24L51-1Q55 1 51 3L3 27Q0 28-3 27L-51 3Q-55 1-51-1Z" fill="none" stroke="#3855FF" stroke-width="1.8"/>
          <g class="keycap"><use :href="refId('platform')"/><use :href="refId(chapter.model)"/></g>
        </svg>
        <span class="terrain-label"><span class="chapter-number">{{ String(chapter.id).padStart(2, '0') }}</span><span>{{ chapter.label }}</span><svg v-if="passed.includes(chapter.id)" class="passed-check" viewBox="0 0 12 12" aria-hidden="true"><circle cx="6" cy="6" r="5.5" fill="#BDF4C9"/><path d="m3.2 6 1.7 1.7 3.7-3.6" fill="none" stroke="#285641" stroke-width="1.35" stroke-linecap="round" stroke-linejoin="round"/></svg></span>
      </button>
    </div>
  </div>
</template>

<style scoped>
.chapter-terrain { position: relative; width: 100%; min-width: 0; container: chapter-terrain / inline-size; isolation: isolate; }
.terrain-library { position: absolute; pointer-events: none; overflow: hidden; }
.terrain-stage { position: relative; width: 100%; aspect-ratio: 700 / 407; background: radial-gradient(ellipse at 51% 48%, #fffef7 8%, #faf9f4 78%); }
.terrain-floor { position: absolute; inset: 0; display: block; width: 100%; height: 100%; pointer-events: none; }
.floor-compact { display: none; }
.terrain-key { appearance: none; box-sizing: border-box; margin: 0; border: 0; padding: 0; background: transparent; box-shadow: none; border-radius: 10px; color: #33392e; position: absolute; left: var(--dx); top: var(--dy); width: 19%; height: auto; aspect-ratio: 116 / 105; transform: translate(-50%, -66.6667%); cursor: pointer; user-select: none; touch-action: manipulation; -webkit-tap-highlight-color: transparent; }
.key-drawing { display: block; height: auto; width: 100%; overflow: visible; }
.selection-ring, .selection-glow { opacity: 0; }
.terrain-key.is-selected .selection-ring, .terrain-key:focus-visible .selection-ring { opacity: 1; }
.terrain-key.is-selected .selection-glow { opacity: .68; }
.can-move .terrain-key.is-selected .keycap { transform: translateY(-6px); }
.terrain-key:focus { outline: none; }
.terrain-key:focus-visible .terrain-label { outline: 2px solid #3855ff; outline-offset: 3px; }
.terrain-label { position: absolute; left: 50%; top: 99%; transform: translateX(-50%); display: inline-flex; align-items: center; justify-content: center; gap: 5px; border: 1px solid transparent; padding: 2px 5px 3px; border-radius: 6px; color: #33392e; background: rgb(250 249 244 / 91%); font-family: system-ui, -apple-system, 'PingFang SC', 'Microsoft YaHei', sans-serif; font-size: clamp(11px, 1.85cqw, 14px); line-height: 1.1; font-weight: 650; letter-spacing: 0; white-space: nowrap; }
.chapter-number { color: #60705d; font-family: ui-monospace, 'SFMono-Regular', Menlo, monospace; font-size: .91em; font-weight: 700; font-variant-numeric: tabular-nums; }
.terrain-key.is-selected .terrain-label { color: #fff; background: #3855ed; border-color: #2e46c9; }
.terrain-key.is-selected .chapter-number { color: #e5edff; }
.passed-check { flex: none; width: 12px; height: 12px; }
@media (hover: hover) and (pointer: fine) {
  .can-move .terrain-key:hover .keycap { transform: translateY(-4px); }
  .can-move .terrain-key.is-selected:hover .keycap { transform: translateY(-7px); }
  .terrain-key:hover .terrain-label { border-color: #9da58e; }
}
@media (prefers-reduced-motion: no-preference) {
  .rail-pulse { animation: trace-to-chapter 1.1s ease-in-out 2 both; }
  .rail-pulse.reverse { animation-direction: reverse; }
  @keyframes trace-to-chapter {
    0% { stroke-dashoffset: 12; opacity: 0; }
    25%,75% { opacity: 1; }
    100% { stroke-dashoffset: -100; opacity: 0; }
  }
  .can-move .keycap { transition: transform .24s cubic-bezier(.2,.8,.32,1); }
  .can-move .selection-ring, .can-move .selection-glow { transition: opacity .2s; }
}
@container chapter-terrain (max-width: 520px) {
  .terrain-stage { aspect-ratio: 360 / 373; }
  .floor-wide { display: none; }
  .floor-compact { display: block; }
  .terrain-key { left: var(--mx); top: var(--my); width: 28.8%; }
  .terrain-label { gap: 3px; font-size: clamp(10px, 3.25cqw, 13px); padding: 1px 3px 2px; }
  .passed-check { width: 10px; height: 10px; }
}
</style>
