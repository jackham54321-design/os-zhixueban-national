<script setup lang="ts">
import { ref } from "vue";
import { useMotionMode } from "../motionStudio";

const props=defineProps<{id:string; unit:string; count:number; total:number; terms:string[]}>();
const query=defineModel<string>({required:true});
const mode=useMotionMode();
const input=ref<HTMLInputElement>();
function clear(){
  query.value="";
  input.value?.focus();
}
</script>
<template>
  <div class="finder" :class="{vivid:mode==='immersive'}" role="search">
    <div class="finder-input">
      <svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true">
        <circle cx="10" cy="10" r="7"/><path d="M15 15l6 6"/>
      </svg>
      <input :id="props.id" v-model="query" ref="input" type="search" autocomplete="off" placeholder="搜索章节、知识点或学习目标"
        aria-label="查找课程" @keydown.esc.stop="clear" />
      <button type="button" v-if="query" class="clear" aria-label="清除搜索" @click="clear">清除</button>
    </div>
    <div class="finder-bottom">
      <div v-if="terms.length" class="finder-picks" aria-label="按主题查找" role="group">
        <button v-for="term in terms" :key="term" type="button" :aria-pressed="query===term"
          @click="query=query===term?'':term">{{term}}</button>
      </div>
      <span role="status" class="match-count" :class="{total:!query.trim()}">{{ query.trim() ? '找到 '+count : '共 '+total }} {{unit}}</span>
    </div>
    <p v-if="query.trim() && !count" class="no-match">没有匹配的课程。可以缩短关键词，或清除搜索查看全部。</p>
  </div>
</template>
<style scoped>
.finder{margin:12px 0 24px;min-width:0}
.finder-input{display:flex;align-items:center;gap:10px;min-height:52px;padding:0 13px 0 16px;background:white;border:1px solid #c4c8d6;border-radius:15px;color:#565a70}
.finder-input:focus-within{border-color:#3454de;box-shadow:0 0 0 3px #3454de1f;color:#3454de}
.finder-input svg{flex:none}
.system-fusion .finder .finder-input input[type=search]{width:0;flex:1;min-width:0;min-height:46px;background:none;padding:0;border:0;box-shadow:none;color:#222439;font:500 16px/1.4 var(--ui-font);margin:0}
.finder-input input::-webkit-search-cancel-button{display:none}
.finder-input:focus-within input:focus{outline:none}
.finder-bottom,.finder-picks{display:flex;gap:7px;align-items:center;flex-wrap:wrap}
.finder-bottom{margin:10px 0;justify-content:space-between}
.system-fusion .finder button{border:1px solid #dedfdc;box-shadow:none;border-radius:11px;padding:7px 14px;background:white;font:570 14px/1.4 var(--ui-font);color:#37394d;cursor:pointer;min-height:38px}
.system-fusion .finder .clear{padding:0 6px;color:#3048bd;border:none}
.finder .finder-picks button:hover,.finder .finder-picks button:focus-visible{border-color:#475bc0}
.finder .finder-picks button[aria-pressed=true]{color:#233bbb;background:#e5ebff;border-color:#8596e9}
.finder.vivid .finder-picks button{display:inline-flex;align-items:center;justify-content:center;gap:7px;--tag:#d7f564}
.finder.vivid .finder-picks button:nth-child(2){--tag:#ffb894}
.finder.vivid .finder-picks button:nth-child(3){--tag:#bdb0ff}
.finder.vivid .finder-picks button:nth-child(4){--tag:#8aead2}
.finder.vivid .finder-picks button:nth-child(5){--tag:#b7ceff}
.finder.vivid .finder-picks button:before{content:"";width:10px;height:10px;border-radius:3px;background:var(--tag);box-shadow:inset 0 0 0 1px #23233524}
.finder.vivid .finder-picks button[aria-pressed=true]{background:var(--tag);color:#22243a;border-color:#34344b;box-shadow:0 2px #34344b}
.finder.vivid .finder-picks button[aria-pressed=true]:before{background:#25273b}
.match-count{font-size:14px;color:#535467;white-space:nowrap}
.finder .no-match{padding:18px;background:#fff;border:1px dashed #c7c9db;border-radius:13px;line-height:1.75}
@media(prefers-reduced-motion:no-preference){
  .vivid .finder-picks button{transition:transform .18s ease,background .2s}
  .vivid .finder-picks button:hover{transform:translateY(-2px)}
  .vivid .finder-picks button[aria-pressed=true]:before{animation:turn .32s ease-out}
  .vivid .finder-input:focus-within svg{animation:scan .36s ease-out}
  @keyframes turn {from{transform:rotate(-90deg) scale(.6)}}
  @keyframes scan {50%{transform:rotate(-14deg) scale(1.12)}}
}
@media(max-width:620px){
 .finder-bottom{gap:7px}.finder-picks{gap:5px;flex:1 1 100%;flex-wrap:nowrap}
 .system-fusion .finder .finder-picks button{flex:1;min-width:0;padding:6px 2px;min-height:42px;font-size:13px;gap:4px;white-space:nowrap}
 .finder-input{padding-inline:10px;gap:7px}.match-count{font-size:13px}.match-count.total{display:none}.finder{margin-bottom:17px}
}
@media(max-width:365px){
 .finder.vivid .finder-picks button:before{width:7px;height:7px;border-radius:2px}
 .system-fusion .finder .finder-picks button{gap:3px}
}
</style>
