<script setup lang="ts">
import { computed } from "vue";

defineOptions({inheritAttrs:false});
const props=defineProps<{items:readonly string[];compact?:boolean;label?:string}>();
// Preserve the full wording and wrap a continuation under the text, not the marker.
const rows=computed(()=>props.items.map(text=>{
  const separator=text.indexOf("：");
  const cut=separator>0 && separator<18 && separator<text.length-1 ? separator+1 : 0;
  return {lead:text.slice(0,cut),rest:text.slice(cut)};
}));
</script>

<template>
  <p v-if="label" class="topics-caption">{{label}}</p>
  <ul v-bind="$attrs" class="topic-lines" :aria-label="label ?? ($attrs['aria-label'] as string | undefined)"
    :class="{ 'many-topics':rows.length>1, 'compact-lines':compact }">
    <li v-for="(row,index) in rows" :key="index">
      <span class="line-copy"><strong v-if="row.lead">{{row.lead}}</strong>{{row.rest}}</span>
    </li>
  </ul>
</template>

<style scoped>
.system-fusion .topic-lines {
  display:grid; grid-template-columns:minmax(0,1fr); gap:5px;
  min-width:0; padding:0; margin:0; list-style:none; text-align:left;
  line-height:1.64; letter-spacing:normal;
}
.system-fusion .topic-lines li {
  display:block; position:relative; min-width:0; margin:0; padding:0;
  line-height:inherit; color:inherit; font-size:inherit; font-weight:inherit;
  white-space:pre-line; word-break:normal; overflow-wrap:anywhere; text-wrap:pretty;
}
.system-fusion .topic-lines.many-topics li{padding-inline-start:1em}
.topic-lines.many-topics li::before {
  content:""; position:absolute; inset-inline-start:.08em; top:.64em;
  width:.36em;height:.36em;border-radius:50%;background:currentColor;opacity:.64;
}
.system-fusion .topic-lines .line-copy{color:inherit;white-space:pre-line;font:inherit}
.system-fusion .topic-lines strong{color:inherit;font-weight:680}
.system-fusion .route-topics.many-topics .line-copy,.system-fusion .topic-lines.many-topics strong{color:#2d429b}
.system-fusion .topic-lines.many-topics .line-copy:has(strong){color:#42485e;font-weight:450}
.system-fusion .compact-lines{font-size:14px;font-weight:500;line-height:1.55;gap:6px}
.system-fusion .topics-caption{font-size:14px;font-weight:650;margin:10px 0 6px}
.system-fusion .topics-caption+.topic-lines{margin-bottom:10px}
@media(max-width:640px) {
  .system-fusion .topic-lines.many-topics{gap:8px}
  .system-fusion .topic-lines.many-topics li{padding-inline-start:.9em}
}
</style>
