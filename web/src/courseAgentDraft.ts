import type { AgentAskPayload } from "./courseAgentApi";
import type { AgentPage } from "./courseAgentContext";

export interface AgentDraft {
  text: string; conversationId: string | null;
  pending?: { id: string; payload: AgentAskPayload };
  receipt?: { id: string; page: AgentPage };
}
const prefix = "os-course-agent-draft-v1:";
const key = (owner: string, course: string) => prefix + encodeURIComponent(owner) + ":" + encodeURIComponent(course);
export function readAgentDraft(owner: string, course: string): AgentDraft {
  try {
    const raw = JSON.parse(localStorage.getItem(key(owner, course)) ?? "null") as AgentDraft | null;
    if (!raw || typeof raw.text !== "string" || raw.text.length > 2000) return { text: "", conversationId: null };
    const pending = raw.pending && typeof raw.pending.id === "string" && /^gqa:[a-f0-9-]{36}$/.test(raw.pending.id)
      && raw.pending.payload?.page?.course_id === course && !raw.pending.payload.use_my_answer
      && !raw.pending.payload.shared_answer && !raw.pending.payload.history_attempt_ids?.length
      ? raw.pending : undefined;
    const receipt = raw.receipt && /^gqa:[a-f0-9-]{36}$/.test(raw.receipt.id)
      && raw.receipt.page?.course_id === course ? raw.receipt : undefined;
    return { text: raw.text, conversationId: typeof raw.conversationId === "string" ? raw.conversationId : null, pending, receipt };
  } catch { return { text: "", conversationId: null }; }
}
export function writeAgentDraft(owner: string, course: string, draft: AgentDraft): boolean {
  if (!owner || owner === "anonymous" || !course) return false;
  // Personal answer bodies never get a second persistent copy in the agent's draft cache.
  const pending = draft.pending?.payload.use_my_answer ? undefined : draft.pending;
  try { localStorage.setItem(key(owner, course), JSON.stringify({ ...draft, pending })); return true; }
  catch { return false; }
}
