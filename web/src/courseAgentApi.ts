import { courseAgentRequest } from "./api";
import type { AgentPage } from "./courseAgentContext";
import type { StudyProblem, StudyToolResult } from "./studyTools";

export interface AgentPolicy {
  enabled: boolean; consented: boolean; notice: string; notice_version: string; notice_sha256: string;
  content_version_id: string; binding_id: string; version_label: string; visibility_revision?: string;
  tools_available?: boolean;
  coach_available?: boolean;
}
export interface AgentReply {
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
}
export interface AgentTurn { id: string; question: string; status: string; response?: AgentReply | null; excluded_from_memory?: boolean }
export interface AgentMemory { id: string; kind: string; text: string; manual: boolean; created_at: string }
export interface AgentConversation { id: string; title: string; created_at: string }

export const agentCourses = (token: string) =>
  courseAgentRequest<{ items: { id: string; title: string }[] }>(token, "courses", {});

export const agentPolicy = (token: string, page: AgentPage, signal?: AbortSignal) =>
  courseAgentRequest<AgentPolicy>(token, "context", { page }, { signal });
export const agentConsent = (token: string, page: AgentPage, notice_sha256: string, granted: boolean) =>
  courseAgentRequest<{ consented: boolean }>(token, "consent", { page, notice_sha256, granted });
export const agentAsk = (token: string, payload: AgentAskPayload, requestId: string, signal?: AbortSignal) =>
  courseAgentRequest<AgentReply>(token, "ask", payload, { requestId, signal });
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
