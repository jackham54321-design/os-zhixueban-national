interface SessionRequest {
  token: string;
  userId: string;
  expired: boolean;
}

let active: SessionRequest | null = null;
let rotatedFrom = "";
const listeners = new Set<() => void>();

export function bindAuthenticatedSession(token: string, userId: string): void {
  if (active?.token === token && active.userId === userId && !active.expired) return;
  rotatedFrom = active?.userId === userId ? active.token : "";
  active = { token, userId, expired: false };
}

export function clearAuthenticatedSession(): void {
  active = null;
  rotatedFrom = "";
}

export function captureSessionRequest(token: string): SessionRequest | null {
  return active?.token === token ? active : null;
}

export function expireSessionRequest(request: SessionRequest | null): void {
  if (!request || request !== active || request.expired) return;
  request.expired = true;
  for (const listener of listeners) listener();
}

export function onSessionExpired(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function isSameUserTokenRotation(previous: string, next: string): boolean {
  return Boolean(previous && previous !== next && active?.token === next && rotatedFrom === previous);
}
