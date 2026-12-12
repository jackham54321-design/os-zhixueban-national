import { inject, onBeforeUnmount, watchEffect, type InjectionKey, type ShallowRef } from "vue";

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
