<script setup lang="ts">
import {ref, watchEffect} from "vue";
import {paintRace,remaining} from "../cpuRace";
import "../cpuRace.css";
import type {Job} from "../learningDemos";

const props=defineProps<{jobs:Job[];preemptive:boolean;time:number;reveal:boolean}>();
const graph=ref<HTMLElement>();
watchEffect(()=>{
  const host=graph.value;
  if(!host)return;
  host.replaceChildren();
  host.classList.remove("race");
  if(props.reveal)paintRace(host,props.jobs,props.preemptive,props.time);
  else remaining(host,props.jobs,props.time,props.preemptive);
});
</script>
<template><div ref="graph" /></template>
