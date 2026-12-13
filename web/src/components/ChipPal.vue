<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, useId, watch } from 'vue'

const props = defineProps<{ mode: 'focus' | 'fresh' | 'immersive' }>()
const uid = 'chip-pal-' + useId()
const paint = (name: string) => 'url(#' + uid + '-' + name + ')'
const reduceMotion = ref(false)
const animated = computed(() => props.mode !== 'focus' && !reduceMotion.value)
const look = ref({ x: 0, y: 0 })
const greeting = ref(0)
const reacting = ref(false)
const messages = ['CPU 向你眨了眨眼。', 'CPU 笑着向你打招呼。']
let media: MediaQueryList | undefined
let target = { x: 0, y: 0 }
let frame = 0
let release: ReturnType<typeof setTimeout> | undefined

function follow(x: number, y: number) {
  if (!animated.value) return
  target = { x, y }
  if (!frame) frame = window.requestAnimationFrame(turn)
}
function turn() {
  const dx = target.x - look.value.x
  const dy = target.y - look.value.y
  if (Math.abs(dx) + Math.abs(dy) < .015) {
    look.value = { ...target }
    frame = 0
    return
  }
  look.value = { x: look.value.x + dx * .23, y: look.value.y + dy * .23 }
  frame = window.requestAnimationFrame(turn)
}
function pointer(event: PointerEvent) {
  if (!animated.value || event.pointerType === 'touch') return
  const bounds = (event.currentTarget as HTMLElement).getBoundingClientRect()
  if (bounds.width && bounds.height)
    follow(2 * (event.clientX - bounds.left) / bounds.width - 1,
           2 * (event.clientY - bounds.top) / bounds.height - 1)
}
function greet() {
  greeting.value++
  reacting.value = true
  clearTimeout(release)
  release = setTimeout(() => { reacting.value = false }, 1050)
}
function syncMotion() { reduceMotion.value = Boolean(media?.matches) }
function rest() {
  if (frame) window.cancelAnimationFrame(frame)
  frame = 0
  target = { x: 0, y: 0 }
  look.value = target
}
watch(animated, enabled => { if (!enabled) rest() })
onMounted(() => {
  media = window.matchMedia?.('(prefers-reduced-motion: reduce)')
  syncMotion()
  media?.addEventListener('change', syncMotion)
})
onBeforeUnmount(() => {
  rest()
  clearTimeout(release)
  media?.removeEventListener('change', syncMotion)
})

// Rounded cross sections of a solid package. Each bevel changes both its
// footprint and its height. The face, pins and their silhouettes share a camera.
type Point = [number, number]
type Vertex = [number, number, number]
function section(half: number, radius: number, height: number): Vertex[] {
  const points: Vertex[] = []
  const centers: Point[] = [[1, -1], [1, 1], [-1, 1], [-1, -1]]
  centers.forEach(([cx, cy], corner) => {
    for (let step = 0; step <= 8; step++) {
      const angle = ((corner - 1) + step / 8) * Math.PI / 2
      points.push([cx * (half - radius) + radius * Math.cos(angle),
                   cy * (half - radius) + radius * Math.sin(angle), height])
    }
  })
  return points
}
const layers = [
  section(48, 13, -15), section(52, 16, -10), section(52, 16, -4),
  section(49, 15, -2), section(49, 15, 3), section(48, 15, 10), section(44.5, 13, 14),
]
function hull(points: Point[]) {
  const ordered = points.sort((a, b) => a[0] - b[0] || a[1] - b[1])
  function half(seq: Point[]) {
    const edge: Point[] = []
    for (const p of seq) {
      while (edge.length > 1) {
        const a = edge[edge.length - 2]!, b = edge[edge.length - 1]!
        if ((b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0]) > 0) break
        edge.pop()
      }
      edge.push(p)
    }
    edge.pop()
    return edge
  }
  return [...half(ordered), ...half(ordered.reverse())]
}
function path(points: Point[], closed = true) {
  return 'M' + points.map(([x, y]) => x.toFixed(2) + ',' + y.toFixed(2)).join('L') + (closed ? 'Z' : '')
}
const sides: Point[] = [[1, 0], [0, 1], [-1, 0], [0, -1]]
const pins = sides.flatMap(([sx, sy]) => [-28.5, -9.5, 9.5, 28.5].map(offset => {
  const vertex = (d: number, t: number, z: number): Vertex =>
    [sx * d - sy * (offset + t), sy * d + sx * (offset + t), z]
  // A formed gull-wing lead comes out of the substrate and bends down to its foot.
  const profile = [[47, -5], [53, -5], [57.7, -10], [63, -10], [63, -13], [56, -13], [51, -8], [47, -8]]
  const edges = [-2.55, 2.55].map(t => profile.map(([d, z]) => vertex(d!, t, z!)))
  return { solid: edges.flat(), top: [0, 1, 2].map(i => [edges[0]![i]!, edges[1]![i]!, edges[1]![i + 1]!, edges[0]![i + 1]!]) }
}))

const model = computed(() => {
  const yaw = -.40 + look.value.x * .16, pitch = .36 - look.value.y * .13, roll = -.16
  const [cy, sy, cp, sp, cr, sr] = [Math.cos(yaw), Math.sin(yaw), Math.cos(pitch), Math.sin(pitch), Math.cos(roll), Math.sin(roll)]
  const ax = cr * cy - sr * sp * sy, ay = sr * cy + cr * sp * sy
  const bx = -sr * cp, by = cr * cp
  const zx = cr * sy + sr * sp * cy, zy = sr * sy - cr * sp * cy
  const project = ([x, y, z]: Vertex): Point => [100 + ax * x + bx * y + zx * z, 82 + ay * x + by * y + zy * z]
  const rings = layers.map(ring => ring.map(project))
  const cheek = project([0, 0, 14.05])
  return {
    bands: rings.slice(1).map((ring, i) => path(hull([...rings[i]!, ...ring]))),
    pins: pins.map(pin => ({ outline: path(hull(pin.solid.map(project))), top: pin.top.map(face => path(face.map(project))) })),
    face: 'matrix(' + [ax, ay, bx, by, ...cheek].join(' ') + ')',
  }
})
const bandPaint = ['bottom', 'substrate', 'lip', 'side', 'shell', 'bevel']
</script>

<template>
  <button class="chip-pal" type="button" :class="{ animated, reacting, immersive: mode === 'immersive' }"
    aria-label="和 CPU 打个招呼" @pointermove="pointer" @pointerleave="follow(0, 0)" @click="greet">
    <svg viewBox="0 0 200 172" aria-hidden="true" focusable="false">
      <defs>
        <linearGradient :id="uid + '-bottom'" x2=".8" y2="1" gradientUnits="objectBoundingBox">
          <stop stop-color="#7d7b94"/><stop offset=".55" stop-color="#373849"/><stop offset="1" stop-color="#252738"/>
        </linearGradient>
        <linearGradient :id="uid + '-substrate'" x2="1" y2=".7"><stop stop-color="#9194a4"/><stop offset=".42" stop-color="#51546a"/><stop offset="1" stop-color="#38384e"/></linearGradient>
        <linearGradient :id="uid + '-lip'" x2="1" y2="1"><stop stop-color="#b5b6ae"/><stop offset=".48" stop-color="#727677"/><stop offset="1" stop-color="#515560"/></linearGradient>
        <linearGradient :id="uid + '-side'" x2=".9" y2="1"><stop stop-color="#d7e69a"/><stop offset=".54" stop-color="#8d9e49"/><stop offset="1" stop-color="#576237"/></linearGradient>
        <linearGradient :id="uid + '-shell'" x2=".85" y2="1"><stop stop-color="#eaf792"/><stop offset=".51" stop-color="#bbd253"/><stop offset="1" stop-color="#889d36"/></linearGradient>
        <linearGradient :id="uid + '-bevel'" x2=".75" y2="1"><stop stop-color="#fcffc9"/><stop offset=".30" stop-color="#e9f981"/><stop offset=".79" stop-color="#c4de51"/><stop offset="1" stop-color="#aabe43"/></linearGradient>
        <linearGradient :id="uid + '-face'" x2=".7" y2="1"><stop stop-color="#efffa0"/><stop offset=".38" stop-color="#e2f87b"/><stop offset=".72" stop-color="#d9f45c"/><stop offset="1" stop-color="#cde953"/></linearGradient>
        <linearGradient :id="uid + '-steel'" x2=".8" y2="1"><stop stop-color="#f2f3eb"/><stop offset=".53" stop-color="#c5c9d2"/><stop offset="1" stop-color="#8c90a0"/></linearGradient>
        <linearGradient :id="uid + '-eye'" x2=".8" y2="1"><stop stop-color="#505447"/><stop offset=".35" stop-color="#383b34"/><stop offset="1" stop-color="#212630"/></linearGradient>
        <linearGradient :id="uid + '-orbit'" x2=".95" y2=".35"><stop stop-color="#c1aef3"/><stop offset=".35" stop-color="#e4d9fa"/><stop offset=".80" stop-color="#d7c9f8"/><stop offset="1" stop-color="#b3a0eb"/></linearGradient>
        <radialGradient :id="uid + '-shadow'"><stop stop-color="#666447" stop-opacity=".29"/><stop offset=".55" stop-color="#797555" stop-opacity=".13"/><stop offset="1" stop-color="#8e896c" stop-opacity="0"/></radialGradient>
      </defs>
      <ellipse cx="103" cy="144" rx="57" ry="11" :fill="paint('shadow')" transform="rotate(-5 103 144)"/>
      <g class="orbit" fill="none">
        <ellipse cx="99" cy="88" rx="85" ry="28" transform="rotate(-22 99 88)" :stroke="paint('orbit')" stroke-width="3.3"/>
        <circle cx="23.8" cy="118.9" r="3.6" fill="#c6b4f2"/>
      </g>
      <g class="traveller">
        <g class="hello">
          <g v-for="(pin, i) in model.pins" :key="i" stroke-linejoin="round">
            <path :d="pin.outline" fill="#6d7184" stroke="#565a6a" stroke-width=".7"/>
            <path v-for="(facet, f) in pin.top" :key="f" :d="facet" :fill="f === 1 ? '#9094a2' : paint('steel')"/>
          </g>
          <path v-for="(band, i) in model.bands" :key="i" :d="band" :fill="paint(bandPaint[i]!)"/>
          <g :transform="model.face">
            <rect x="-44.5" y="-44.5" width="89" height="89" rx="13" :fill="paint('face')"/>
            <path d="M-42-22v-7q0-13 13-13h34" fill="none" stroke="#fdffd7" stroke-width="1.7" stroke-opacity=".87" stroke-linecap="round"/>
            <circle cx="-32" cy="-32" r="2.1" fill="#a5bd48"/>
            <circle cx="-32.35" cy="-32.55" r=".85" fill="#edfba0"/>
            <g class="cheeks" fill="#f0a567" opacity=".64">
              <ellipse cx="-25.5" cy="2" rx="4.5" ry="2.0"/><ellipse cx="25.5" cy="2" rx="4.5" ry="2.0"/>
            </g>
            <g v-for="(x, eye) in [-14.5, 14.5]" :key="x" :transform="'translate(' + (x + look.x * 1.3) + ' ' + (-10 + look.y) + ')'">
              <g class="eye" :class="{ wink: reacting && (eye === 0 || greeting % 2 === 0) }">
                <ellipse cy="1.1" rx="6.4" ry="8.2" fill="#c4d854"/>
                <ellipse rx="6.0" ry="8.1" :fill="paint('eye')"/>
                <ellipse cx="-1.6" cy="-3.2" rx="1.8" ry="2.0" fill="#fffef3"/>
                <circle cx="2.0" cy="2.5" r=".75" fill="#c5d0ac"/>
              </g>
            </g>
            <path d="M-6.8 5.2q6.8 8.0 13.6 0" fill="none" stroke="#384135" stroke-width="2.8" stroke-linecap="round"/>
            <text x="0" y="30" text-anchor="middle" fill="#4c572c" font-family="ui-rounded, system-ui, sans-serif" font-size="15" font-weight="850" letter-spacing="1">CPU</text>
          </g>
        </g>
      </g>
      <g class="star" fill="#5266eb">
        <path d="M167 15q.8 8.5 7.6 9.4-6.8 1.2-7.6 9.5-1.1-8.3-7.6-9.5 6.7-.9 7.6-9.4Z"/>
        <circle cx="177" cy="15" r="1.7" fill="#9eacff"/>
      </g>
    </svg>
    <span class="sr" role="status">{{ greeting ? messages[(greeting - 1) % messages.length] : '' }}</span>
  </button>
</template>

<style scoped>
.chip-pal { display: block; position: relative; width: 100%; height: 100%; min-width: 0; min-height: 0; max-width: 100%; aspect-ratio: 185 / 165; padding: 0; margin: 0; border: 0; box-shadow: none; border-radius: 18%; background: transparent; cursor: pointer; -webkit-tap-highlight-color: transparent; }
.chip-pal svg { display: block; width: 100%; height: 100%; max-width: 100%; overflow: hidden; }
.chip-pal:focus-visible { outline: 2px solid #5066df; outline-offset: -3px; }
.sr { position: absolute; width: 1px; height: 1px; padding: 0; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }
.eye { transform-box: fill-box; transform-origin: center; }
.eye.wink { transform: scaleY(.18); }
.reacting .cheeks { opacity: .95; }
.reacting .star { fill: #8065e5; }
@media (prefers-reduced-motion: no-preference) {
  .animated .traveller { animation: drift 6.6s ease-in-out infinite; }
  .animated .eye:not(.wink) { animation: blink 5.9s linear infinite; }
  .animated.reacting .hello { transform-origin: 50% 51%; animation: hop .52s cubic-bezier(.34,.08,.26,1); }
  .animated.immersive .star { transform-origin: 167px 24px; animation: sparkle 4.6s ease-in-out infinite; }
  .animated.immersive .orbit { transform-origin: 99px 88px; animation: orbit 8.4s ease-in-out infinite; }
}
@keyframes drift { 0%,100% { transform: translateY(0); } 50% { transform: translateY(-2.3px); } }
@keyframes blink { 0%,71%,74.6%,100% { transform: scaleY(1); } 72.6% { transform: scaleY(.12); } }
@keyframes hop { 0%,100% { transform: translateY(0) rotate(0); } 35% { transform: translateY(-5px) rotate(-3deg); } 72% { transform: translateY(1px) rotate(1deg); } }
@keyframes sparkle { 0%,70%,100% { transform: scale(1); } 85% { transform: scale(1.18) rotate(8deg); } }
@keyframes orbit { 0%,100% { transform: rotate(0); } 50% { transform: rotate(3deg); } }
</style>
