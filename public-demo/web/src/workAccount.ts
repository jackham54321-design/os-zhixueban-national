import type { ComputedRef, InjectionKey } from "vue";
import type { Review, Skill } from "./workLesson";

export type AccountPlan={keys:Partial<Record<Skill,string>>;items:Review[]};
type Action="start"|"cancel"|"pass"|"again";
export const workAccount:InjectionKey<{
  plan:ComputedRef<AccountPlan|null>;
  change:(skill:Skill,key:string,action:Action)=>Promise<void>;
}>=Symbol("work-account");
export function mergeReviews(local:Review[],plan?:AccountPlan|null):Review[]{
  const account=(plan?.items??[]).map(r=>({...r,key:plan?.keys[r.skill]}));
  return [...account,...local.filter(item=>!account.some(other=>other.skill===item.skill))]
    .sort((a,b)=>a.due-b.due);
}
