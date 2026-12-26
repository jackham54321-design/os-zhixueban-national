export const KNOWLEDGE_POINT_RENDERED_EVENT =
  "os-agent:knowledge-point-rendered";

interface KnowledgePointRenderedDetail {
  fullPath: string;
}

export function revealKnowledgePointHash(hash: string): { el: HTMLElement; top?: number } | null {
  let target: HTMLElement | null;
  try {
    const id = decodeURIComponent(hash.slice(1));
    target = hash ? document.getElementById(id) ?? (id === "exam408-content-title" ? document.getElementById("fusion-lesson-body") : null) : null;
  } catch { return null; }
  if (!target) return null;
  revealUiTarget(target);
  const toolbar = target.closest(".fusion-reader")?.querySelector(".exam408-reading-tools");
  const toolbarHeight = toolbar?.getBoundingClientRect().height ?? 0;
  // Vue Router uses an explicit offset for deep links, unlike scrollIntoView.
  const toolbarTop = toolbar && getComputedStyle(toolbar).position === "sticky"
    ? Math.max(0, Number.parseFloat(getComputedStyle(toolbar).top) || 0) : 0;
  const top = Math.max(
    Number.parseFloat(getComputedStyle(target).scrollMarginTop) || 0,
    toolbarHeight > 0 ? toolbarTop + toolbarHeight + 24 : 0,
    hash.startsWith("#past-exam-") ? 128 : 0
  );
  target.focus({ preventScroll: true });
  return top ? { el: target, top } : { el: target };
}

export function scrollToKnowledgePointHash(hash: string): void {
  const position = revealKnowledgePointHash(hash);
  if (position) window.scrollTo({ left: 0, top: window.scrollY + position.el.getBoundingClientRect().top - (position.top ?? 0), behavior: "auto" });
}

export function notifyKnowledgePointRendered(fullPath: string): void {
  if (typeof window === "undefined") return;
  window.dispatchEvent(
    new CustomEvent<KnowledgePointRenderedDetail>(
      KNOWLEDGE_POINT_RENDERED_EVENT,
      { detail: { fullPath } }
    )
  );
}

export function waitForKnowledgePointRendered(
  fullPath: string,
  timeoutMs = 5_000
): Promise<void> {
  if (typeof window === "undefined") return Promise.resolve();
  return new Promise((resolve) => {
    let settled = false;
    const finish = (): void => {
      if (settled) return;
      settled = true;
      window.clearTimeout(timeoutId);
      window.removeEventListener(KNOWLEDGE_POINT_RENDERED_EVENT, onRendered);
      resolve();
    };
    const onRendered = (event: Event): void => {
      if (
        event instanceof CustomEvent &&
        event.detail?.fullPath === fullPath
      ) {
        finish();
      }
    };
    const timeoutId = window.setTimeout(finish, timeoutMs);
    window.addEventListener(KNOWLEDGE_POINT_RENDERED_EVENT, onRendered);
  });
}
import { revealUiTarget } from "./uiPreferences";

