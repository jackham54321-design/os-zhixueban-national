<script setup lang="ts">
import {computed} from "vue";
const props=defineProps<{edges:string[];visited:string[];items:string[]}>();
const layout=computed(()=>{
  const nodes=[...new Set(props.edges.join(""))];
  const pending=new Set(nodes),layers:string[][]=[];
  while(pending.size){
    const row=[...pending].filter(v=>!props.edges.some(([a,b])=>b===v&&pending.has(a)));
    if(!row.length)break;
    layers.push(row);
    row.forEach(n=>pending.delete(n));
  }
  const points=new Map<string,{x:number;y:number}>();
  if(!pending.size&&layers.length<=5&&layers.every(r=>r.length<=6)){
    layers.forEach((row,j)=>row.forEach((n,i)=>points.set(n,{x:340*(i+1)/(row.length+1),y:26+192*j/Math.max(1,layers.length-1)})));
  }else{
    nodes.forEach((n,i)=>{
      const a=2*Math.PI*i/nodes.length-Math.PI/2;
      points.set(n,{x:170+130*Math.cos(a),y:122+94*Math.sin(a)});
    });
  }
  const arrows=[...new Set(props.edges)].map(edge=>{
    const a=points.get(edge[0])!,b=points.get(edge[1])!;
    const dx=b.x-a.x,dy=b.y-a.y;
    const shift=props.edges.includes(edge[1]+edge[0])?5:0;
    const distance=Math.hypot(dx,dy)-19;
    return {edge,transform:'translate('+a.x+' '+a.y+') rotate('+Math.atan2(dy,dx)*180/Math.PI+')',
      path:dx||dy?'M 18 '+shift+' H '+(distance-8):'M -12 -12 C -31 -39 31 -39 12 -12',
      tip:dx||dy?'M '+distance+' '+shift+' l -10 -5 v 10 Z':'M 12 -12 l 8 -5 l -8 -4 Z'};
  });
  return {points,arrows};
});
</script>
<template>
<svg v-if="layout.points.size<=10" viewBox="0 0 340 244" role="img" aria-label="橙色为刚出队的顶点，紫色在队列中，绿色已处理">
  <g v-for="a in layout.arrows" :key="a.edge" :transform="a.transform" :color="a.edge[0]===visited.at(-1)?'#314bd2':'#85849b'">
    <path :d="a.path" fill="none" stroke="currentColor" stroke-width="2"/>
    <path :d="a.tip" fill="currentColor"/>
  </g>
  <g v-for="[n,p] in layout.points" :key="n">
    <circle :cx="p.x" :cy="p.y" r="17" :fill="n===visited.at(-1)?'#ffb48a':visited.includes(n)?'#dcf675':items.includes(n)?'#c5bcff':'white'" stroke="#47435a" stroke-width="1.6"/>
    <text :x="p.x" :y="p.y+5" text-anchor="middle" fill="#222336">{{n}}</text>
  </g>
</svg>
</template>
<style scoped>
svg{display:block;width:100%;max-height:270px;overflow:visible}
@media(prefers-reduced-motion:no-preference){circle{transition:fill .22s ease}}
</style>
