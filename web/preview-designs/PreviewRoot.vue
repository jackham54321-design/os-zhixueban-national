<script setup lang="ts">
import {computed,onMounted,onUnmounted,ref} from 'vue';
import App from './App.vue';
import CPlus from './CPlus.vue';
const hash=ref(location.hash);
const parts=computed(()=>hash.value.replace(/^#\/?/,'').split('/'));
const plus=computed(()=>parts.value[0]==='cplus');
const comparing=computed(()=>plus.value||parts.value[0]==='c');
const target=computed(()=>parts.value.slice(1).join('/')||'home');
function changed(){hash.value=location.hash}
onMounted(()=>window.addEventListener('hashchange',changed));
onUnmounted(()=>window.removeEventListener('hashchange',changed));
</script>
<template>
 <nav v-if="comparing" class="compare-toolbar" aria-label="原C与C+对照">
  <a href="#/">全部初稿</a><span>同一页面，切换比较</span>
  <div><a :href="`#/c/${target}`" :aria-current="!plus?'page':undefined">原C</a><a :href="`#/cplus/${target}`" :aria-current="plus?'page':undefined">C+ 融合稿</a></div>
 </nav>
 <CPlus v-if="plus"/><App v-else/>
</template>
