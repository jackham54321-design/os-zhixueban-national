export interface ReaderCheckpointResponse {
  selected: string;
  reflection: string;
  submitted: boolean;
  hintsUsed?: number;
  explanationViewed?: boolean;
  clientEventId?: string;
  updatedAt?: number;
}

const prefix = "os-agent-reader-formative-v1:";
const ownerKey = prefix + "session";

function sessionOwner(): string | null {
  try {
    const stored = sessionStorage.getItem(ownerKey);
    if (stored && /^[a-f0-9-]{36}$/.test(stored)) return stored;
    const owner = crypto.randomUUID();
    sessionStorage.setItem(ownerKey, owner);
    return owner;
  } catch { return null; }
}

function key(scope: string, sourceId: string): string | null {
  const owner = sessionOwner();
  return owner ? prefix + owner + ":" + encodeURIComponent(scope) + ":" + encodeURIComponent(sourceId) : null;
}

export function readReaderCheckpoint(scope: string, sourceId: string, fingerprint: string): ReaderCheckpointResponse | undefined {
  try {
    const storageKey = key(scope, sourceId);
    if (!storageKey) return undefined;
    const raw = sessionStorage.getItem(storageKey);
    if (!raw || raw.length > 50000) return undefined;
    const saved: unknown = JSON.parse(raw);
    if (!saved || typeof saved !== "object") return undefined;
    const item = saved as Record<string, unknown>;
    if (item.fingerprint !== fingerprint || !item.response || typeof item.response !== "object") return undefined;
    const response = item.response as Record<string, unknown>;
    if (typeof response.selected !== "string" || response.selected.length > 32 || typeof response.reflection !== "string" || response.reflection.length > 3000 || typeof response.submitted !== "boolean") return undefined;
    return { selected: response.selected, reflection: response.reflection, submitted: response.submitted,
      ...(typeof response.hintsUsed === "number" ? { hintsUsed: Math.max(0, Math.min(20, response.hintsUsed)) } : {}),
      ...(typeof response.explanationViewed === "boolean" ? { explanationViewed: response.explanationViewed } : {}),
      ...(typeof response.updatedAt === "number" && Number.isFinite(response.updatedAt) ? { updatedAt: response.updatedAt } : {}),
      ...(typeof response.clientEventId === "string" && /^checkpoint:[0-9a-f-]{36}$/.test(response.clientEventId) ? { clientEventId: response.clientEventId } : {}) };
  } catch { return undefined; }
}

export function saveReaderCheckpoint(scope: string, sourceId: string, fingerprint: string, response: ReaderCheckpointResponse): boolean {
  try {
    const storageKey = key(scope, sourceId);
    if (!storageKey) return false;
    sessionStorage.setItem(storageKey, JSON.stringify({ fingerprint, response: { ...response, reflection: response.reflection.slice(0, 3000) } }));
    return true;
  } catch { return false; }
}

export function clearReaderCheckpointSession(): void {
  try {
    const keys = Array.from({ length: sessionStorage.length }, (_, index) => sessionStorage.key(index));
    for (const storageKey of keys) {
      if (storageKey?.startsWith(prefix) || storageKey?.startsWith("os408-past-exam:") || storageKey?.startsWith("os-agent:practice-draft:")) sessionStorage.removeItem(storageKey);
    }
  } catch { /* Storage failure never blocks logout. */ }
}
