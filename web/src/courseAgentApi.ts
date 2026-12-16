import { courseAgentRequest } from "./api";
import type { AgentPage } from "./courseAgentContext";
import type { StudyProblem, StudyToolResult } from "./studyTools";

export interface TutoringMove {
  mode:"prerequisite"|"contrast"|"transfer"|"independent"|"recall"|"quiet";
  reason:string;
  evidence?:string;
  prompt:string;
  title?:string;
  url?:string;
}
export interface TutorPractice {
  concept:string; step:number; guidance?:string;level?:"foundation"|"stretch";
  phase:"diagnose"|"transfer"|"waiting"|"recall"|"retry"|"done"|"relearn";
  key?:string; question?:string; choices?:string[]; due?:number;
}
export interface PracticeReply {
  matched:boolean;answer:string;why:string;trace:string[];contrast?:[string,string];next:TutorPractice;
}
export const practiceAnswer=(token:string,page:AgentPage,key:string,choice:number|null)=>
  courseAgentRequest<PracticeReply>(token,"memories/practice",{page,key,choice,remember:true});
export interface AgentPolicy {
  work_plan?:import("./workAccount").AccountPlan|null;
  recipient_summary?:string;
  daily_plan?:{completed:number;next_due:number|null;tasks:Array<{title:string;reason:string;minutes:number;url:string;due:boolean}>}|null;
  interpret_available?:boolean;
  practice?:TutorPractice|null;
  tutoring?: TutoringMove | null;
  enabled: boolean; consented: boolean; notice: string; notice_version: string; notice_sha256: string;
  content_version_id: string; binding_id: string; version_label: string; visibility_revision?: string;
  tools_available?: boolean;
  coach_available?: boolean;
  vision_available?: boolean;
  revisit?: {id:string;question:string} | null;
}
export interface LessonProbe { id:string;concept:string;claim:string }
export interface LessonDecision { prior:string;correct:boolean;reason:string;matched:boolean }
export interface Worksheet {
  kind:"paging"|"replacement"|"banker";
  fields:Record<string,string>;
}
export interface WorkReport {
  comparison?: {algorithm:"FIFO"|"LRU";start:number;rows:import("./coach").Row[];prefix_only:boolean};
  blocked?: {available:number[];need:number[];prefix:string[];eligible:string[]};
  mismatch:{step:number;label:string;seen:string;hint:string}|null;
  trace:StudyToolResult;
  transfer:string;
}
export const checkWorksheet = (token:string,page:AgentPage,worksheet:Worksheet,signal:AbortSignal) =>
  courseAgentRequest<WorkReport>(token,"tools/check-worksheet",{page,worksheet,confirmed:true},{signal});

export interface AgentReply {
  conditional_steps?:string[];
  worksheet?: Worksheet | import("./workTraces").TraceSheet;
  contrast?: {contrast:string;condition:string;left:string;right:string;calculation?:string;test:string};
  lesson_check?: LessonProbe;
  conversation_id: string; turn_id: string;
  paragraphs: { kind: "course" | "supplement" | "clarification"; text: string; evidence_ids: string[] }[];
  citations: { id: string; label: string; source: string; url: string; version: string; excerpt?: string }[];
  resources: { id: string; title: string; url: string; kind: string }[];
  suggestions: string[]; path_type: AgentPage["path_type"]; content_version_id: string; binding_id: string;
  memory_status: string;
  tool_result?: StudyToolResult;
  problem_suggestion?: StudyProblem;
}
export interface AgentAskPayload {
  page: AgentPage; conversation_id?: string | null; message: string; explanation: "hint" | "full";
  use_my_answer: boolean; shared_answer?: string | null; history_attempt_ids: string[];
  tool_problem?: StudyProblem;
  prepare_problem?: boolean;
  interpret_only?: boolean;
}
export interface AgentTurn { id: string; question: string; status: string; response?: AgentReply | null; excluded_from_memory?: boolean }
export interface AgentMemory { due?:number; id: string; kind: string; text: string; manual: boolean; created_at: string }
export interface AgentConversation { id: string; title: string; created_at: string }

export const agentCourses = (token: string) =>
  courseAgentRequest<{ items: { id: string; title: string }[] }>(token, "courses", {});

export const agentPolicy = (token: string, page: AgentPage, signal?: AbortSignal) =>
  courseAgentRequest<AgentPolicy>(token, "context", { page }, { signal });
export const agentConsent = (token: string, page: AgentPage, notice_sha256: string, granted: boolean) =>
  courseAgentRequest<{ consented: boolean }>(token, "consent", { page, notice_sha256, granted });
export const agentAsk = (token: string, payload: AgentAskPayload, requestId: string, signal?: AbortSignal) =>
  courseAgentRequest<AgentReply>(token, "ask", payload, { requestId, signal });
export async function askPicture(token:string, page:AgentPage, message:string, picture:import("./agentPicture").Picture, requestId:string, signal:AbortSignal,scan=false){
  const input=new TextEncoder().encode(`${picture.width}:${picture.height}:${picture.raster}:${scan?"scan-steps-v1:":""}${message}`);
  const digest=Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256",input)),v=>v.toString(16).padStart(2,"0")).join("");
  const {ticket}=await courseAgentRequest<{ticket:string}>(token,"confirm-image",{page,digest,confirm_once:true},{requestId,signal});
  if(!ticket || signal.aborted)throw Error("Image confirmation unavailable");
  return courseAgentRequest<AgentReply>(token,"ask-image",{page,message,picture,...(scan?{scan_steps:true}:{}),image_consent:"bailian-image-once-v1"},{requestId,signal,imageTicket:ticket});
}
export const checkLesson = (token:string,page:AgentPage,turn_id:string,prediction:boolean|null) =>
  courseAgentRequest<LessonDecision>(token,"tools/check-lesson",{page,turn_id,prediction});
export const scheduleRevisit = (token:string,page:AgentPage,turn_id:string,prediction:boolean|null) =>
  courseAgentRequest<{id:string;due:number}>(token,"memories/revisit",{page,turn_id,prediction,remember:true});
export const changeWorkPlan=(token:string,page:AgentPage,skill:string,key:string,action:string)=>
  courseAgentRequest<AgentPolicy>(token,"memories/work-review",{page,skill,key,action,remember:true});
export const agentSolveProblem = (token: string, page: AgentPage, problem: StudyProblem, signal?: AbortSignal) =>
  courseAgentRequest<StudyToolResult>(token, "tools/solve", { page, problem }, { signal });
export const agentRequestStatus = (token: string, page: AgentPage, id: string) =>
  courseAgentRequest<{ status: string; conversation_id?: string; turn?: AgentTurn }>(token, `requests/${encodeURIComponent(id.replace(/^gqa:/, ''))}/read`, { page });
export const agentConversations = (token: string, page: AgentPage, offset = 0) =>
  courseAgentRequest<{ items: AgentConversation[]; next_offset?: number | null }>(token, "conversations/list", { page, offset });
export const agentConversation = (token: string, page: AgentPage, id: string, offset = 0) =>
  courseAgentRequest<{ id: string; title: string; turns: AgentTurn[]; next_offset?: number | null }>(token, `conversations/${encodeURIComponent(id)}/read`, { page, offset });
export const agentMemories = (token: string, page: AgentPage, offset = 0) =>
  courseAgentRequest<{ items: AgentMemory[]; next_offset?: number | null }>(token, "memories/list", { page, offset });
export const agentEditMemory = (token: string, page: AgentPage, id: string, text: string) =>
  courseAgentRequest<{ replacement_id: string }>(token, `memories/${encodeURIComponent(id)}`, { page, text }, { method: "PATCH" });
export const agentForgetMemory = (token: string, page: AgentPage, id: string) =>
  courseAgentRequest(token, `memories/${encodeURIComponent(id)}/forget`, { page });
export const agentForgetConversation = (token: string, page: AgentPage, id: string) =>
  courseAgentRequest(token, `conversations/${encodeURIComponent(id)}/forget`, { page });
export const agentAnswerHistory = (token: string, page: AgentPage) =>
  courseAgentRequest<{ items: { id: string; question: string; attempted_at: string }[] }>(token, "answer-history", { page });
