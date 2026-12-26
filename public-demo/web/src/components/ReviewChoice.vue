<script setup lang="ts">
import {computed,inject,ref} from "vue";
import {workAccount} from "../workAccount";
import {saveReview, type Review,type Scope,type Skill} from "../workLesson";

const props=defineProps<{scope:Scope;skill:Skill;review?:Review;correct:boolean;retried:boolean}>();
const account=inject(workAccount,null);
const notice=ref(""), busy=ref(false),local=ref(false),sent=ref(false);
const key=computed(()=>account?.plan.value?.keys[props.skill]);
const exists=computed(()=>account?.plan.value?.items.find(i=>i.skill===props.skill));
const distance=computed(()=>!props.correct||props.retried?1:[3,7,0][props.review?.stage??0]);
async function sync(){
  const original=props.review?.key;
  const ticket=original??key.value;
  if(!account||!ticket||busy.value)return;
  busy.value=true;
  try{
    await account.change(props.skill,ticket,original?(distance.value===1?"again":"pass"):"start");
    sent.value=true;
    notice.value=original&&!distance.value?"本轮结束，不再提醒。":"已同步，下次在 "+(original?distance.value:1)+" 天后。";
  }catch{notice.value="计划可能已变化。请重新打开助教，核对账号计划。"}
  finally{busy.value=false}
}
function remember(){
  const due=local.value?0:Date.now()+86400000;
  if(!saveReview(props.scope,props.skill,due)){notice.value="浏览器未能保存更改。";return}
  local.value=!!due;
  notice.value=due?"已约好，24 小时后在本机助教里见。":"已取消本机提醒。";
}
</script>
<template>
<section v-if="scope" class="choice">
  <template v-if="!sent">
    <template v-if="review?.key">
      <small>确认后只同步阶段和时间，不保存作答。{{retried?'复练答对也会先巩固一次。':''}}</small>
      <button :disabled="busy" @click="sync">{{distance?'同步进度 · '+distance+' 天后复练':'同步进度 · 结束本轮'}}</button>
    </template>
    <p v-else-if="exists">本主题已在账号计划中，可在「核对作业」管理。</p>
    <template v-else>
      <small v-if="key">账号计划只记主题、阶段和时间。独立答对后间隔延长到 3 天、7 天，答错或重练后隔天巩固。可随时取消。</small>
      <button v-if="key&&!local" :disabled="busy" @click="sync">加入账号计划 · 明天复练</button>
      <button v-if="!review||!correct||retried||local" class="plain" :disabled="busy" @click="remember">{{local?'取消这项提醒':'仅本机 · 明天再问我'}}</button>
      <small v-else>本机复练结束。</small>
    </template>
  </template>
  <p v-if="notice" role="status">{{notice}}</p>
</section>
</template>
<style scoped>
.choice{margin-top:12px;line-height:1.6;color:#41465d}
small{display:block;font-size:13px}
button{margin-top:8px;width:100%;min-height:44px;font:600 14px/1.4 var(--ui-font);padding:9px;border:1px solid #bac8ee;border-radius:12px;background:#e9edff;color:#2941ad;cursor:pointer}
.plain{background:#fff;border-color:#d9dce7;color:#444965}
</style>
