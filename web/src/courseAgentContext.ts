import { inject, onBeforeUnmount, watchEffect, type InjectionKey, type ShallowRef } from "vue";

import type {CheckpointContext, CheckpointResult} from "./api";

export type AgentLaunchMode = "chat" | "picture" | "tools" | "coach" | "work" | "memory";
export interface AgentLaunchOptions { scan?: boolean; prompt?: string; }
export const launchAgentMode: InjectionKey<
  (courseId: string, mode: AgentLaunchMode, options?: AgentLaunchOptions) => Promise<boolean>
> = Symbol("launch-agent-mode");

export type DailyAgenda=NonNullable<import("./courseAgentApi").AgentPolicy["daily_plan"]>;
export const lessonAgenda:InjectionKey<(course:string,version:string)=>DailyAgenda|null>=Symbol("lesson-agenda");
export type LessonIntervention = {label: string; prompt: string};
export const launchLessonHelp: InjectionKey<(context:CheckpointContext, prompt:string)=>Promise<boolean>> =
  Symbol("launch-lesson-help");

export function offerAfterPractice(result:CheckpointResult, earlierMiss:boolean, fieldLabel?:string):LessonIntervention|null {
  if(result.correct===null || result.delayed_review_passed || result.independent)return null;
  if(!result.correct && fieldLabel && /^[\u4e00-\u9fffA-Za-z（）、 /()]{1,28}$/.test(fieldLabel))return {
    label:earlierMiss ? "换个例子练「"+fieldLabel+"」" : "只提示「"+fieldLabel+"」这一步",
    prompt:"我在这节课的「"+fieldLabel+"」这一步卡住了。"+(earlierMiss
      ? "换个数字更小的例子，先检查我用到的前置条件，等我回答。"
      : "请给我一个能自己检查的提示，先不要告诉我结果。")
  };
  if(!result.correct && earlierMiss)return {
    label:"换个切入点，先补前置概念",
    prompt:"这节课我又卡住了。请找一个最相关的先修概念，先给我一道能区分两个易混条件的判断题，等我回答。"
  };
  if(!result.correct)return {
    label:"只提示第一个判断条件",
    prompt:"我想自己改这节课的练习。请用一个很小的例子帮我找第一步要检查的条件，先不要给答案。"
  };
  return {
    label:"合上提示，换道题自己试",
    prompt:"我想独立检验刚才学的内容。请只换一个条件出一道新题，不给提示和答案，等我尝试。"
  };
}

export interface AgentPage {
  course_id: string;
  path_type: "beginner" | "exam_408" | "final_review";
  content_version_id?: string;
  course_path_binding_id?: string;
  point_source_id?: string;
  stage_source_id?: string;
  school_topic?: string;
  school_question_id?: string;
  school_practice_mode?: "scope" | "independent" | "variant";
  exam_question_id?: string;
  formal_assessment?: boolean;
}
export interface AgentPageContribution {
  label: string;
  page: AgentPage;
  getSharedAnswer?: () => string;
  // A read-only prompt from a displayed example. Never serialized in AgentPage.
  getExampleQuestion?: () => string | undefined;
}
export type AgentPageSlot = (AgentPageContribution & { owner: symbol }) | null;
export const courseAgentContextKey: InjectionKey<ShallowRef<AgentPageSlot>> = Symbol("course-agent-context");

export function useCourseAgentContext(read: () => AgentPageContribution | null): void {
  const slot = inject(courseAgentContextKey, null);
  const owner = Symbol("course-agent-page");
  watchEffect(() => {
    const contribution = read();
    if (slot) {
      if (contribution) slot.value = { ...contribution, owner };
      else if (slot.value?.owner === owner) slot.value = null;
    }
  });
  onBeforeUnmount(() => { if (slot?.value?.owner === owner) slot.value = null; });
}
