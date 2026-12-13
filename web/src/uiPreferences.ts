import { inject, nextTick, onBeforeUnmount, onMounted, watch, type InjectionKey, type Ref } from "vue";

export const uiOwnerKey: InjectionKey<Ref<string>> = Symbol("ui-preference-owner");
export const motionEnabledKey: InjectionKey<Readonly<Ref<boolean>>> = Symbol("ui-motion-enabled");
// Only the isolated local review entry provides this. It never grants a role.
export const layoutSampleKey: InjectionKey<boolean> = Symbol("layout-sample");
export const useLayoutSample = () => inject(layoutSampleKey, false);
const prefix = "os-agent:ui:v1:";

export function uiPreferenceKey(owner: string, name: string): string {
  return prefix + JSON.stringify([owner || "anonymous", name]);
}

export function readUiPreference(owner: string, name: string): unknown {
  try { return JSON.parse(localStorage.getItem(uiPreferenceKey(owner, name)) ?? "null"); }
  catch { return null; }
}

export function writeUiPreference(owner: string, name: string, value: boolean | number): void {
  try { localStorage.setItem(uiPreferenceKey(owner, name), JSON.stringify(value)); }
  catch { /* Appearance is optional; learning remains available. */ }
}

export function useUiOwner(): Ref<string> {
  return inject(uiOwnerKey, { value: "anonymous" } as Ref<string>);
}

export function revealUiTarget(element: HTMLElement | null): void {
  for (let parent = element?.parentElement; parent; parent = parent.parentElement) {
    if (parent instanceof HTMLDetailsElement) parent.open = true;
  }
}

// This hash only avoids storing heading/question text in preference keys.
function headingKey(text: string): string {
  let hash = 2166136261;
  for (const character of text) hash = Math.imul(hash ^ character.charCodeAt(0), 16777619);
  return (hash >>> 0).toString(36);
}

export function useDisclosurePreferences(root: Ref<HTMLElement | null>, owner: Ref<string>, page: Ref<string>): void {
  const initialized = new WeakMap<HTMLDetailsElement, string>();
  const defaults = new WeakMap<HTMLDetailsElement, boolean>();
  const activated = new WeakSet<HTMLDetailsElement>();
  let observer: MutationObserver | undefined;
  let active = true;
  const selector = "details[data-fold-section], details[data-ui-key], details.learning-context-details, details.knowledge-point-aliases, details.fusion-chapter";
  const key = (element: HTMLDetailsElement): string => {
    const version = element.closest<HTMLElement>("[data-ui-version]")?.dataset.uiVersion ?? "";
    const course = element.closest<HTMLElement>("[data-course-id]")?.dataset.courseId ?? "";
    const label = (element.dataset.uiKey ?? element.id) || element.dataset.foldSection || headingKey(element.querySelector(":scope > summary")?.textContent?.trim() ?? "");
    return JSON.stringify([page.value, course, version, element.dataset.foldSection ?? element.id, headingKey(label)]);
  };
  function restore(): void {
    if (!active) return;
    root.value?.querySelectorAll<HTMLDetailsElement>(selector).forEach(element => {
      if (element.hasAttribute("data-ui-transient")) return;
      const storageKey = key(element);
      const scopeKey = owner.value + storageKey;
      if (initialized.get(element) === scopeKey) return;
      if (!defaults.has(element)) defaults.set(element, element.open);
      initialized.set(element, scopeKey);
      const saved = readUiPreference(owner.value, storageKey);
      element.open = typeof saved === "boolean" ? saved : defaults.get(element)!;
    });
    // A validation failure must never remain hidden in auxiliary content.
    root.value?.querySelectorAll<HTMLElement>('[role="alert"]').forEach(element => {
      if (element.textContent?.trim()) revealUiTarget(element);
    });
  }
  function activate(event: Event): void {
    const summary = (event.target as Element | null)?.closest("summary");
    const element = summary?.parentElement;
    if (element instanceof HTMLDetailsElement && element.matches(selector)) activated.add(element);
  }
  function toggled(event: Event): void {
    const element = event.target;
    if (!(element instanceof HTMLDetailsElement) || !activated.has(element)) return;
    activated.delete(element);
    if (element.hasAttribute("data-ui-transient")) return;
    writeUiPreference(owner.value, key(element), element.open);
  }
  onMounted(() => {
    root.value?.addEventListener("click", activate, true);
    root.value?.addEventListener("toggle", toggled, true);
    observer = new MutationObserver(records => {
      for (const record of records) {
        if (record.attributeName === "data-ui-transient" && record.target instanceof HTMLDetailsElement && !record.target.hasAttribute("data-ui-transient")) initialized.delete(record.target);
      }
      void nextTick(restore);
    });
    if (root.value) observer.observe(root.value, { childList: true, subtree: true, attributes: true, attributeFilter: ["data-ui-transient", "data-ui-version", "data-course-id", "data-ui-key"] });
    restore();
  });
  watch([owner, page], () => { void nextTick(restore); });
  onBeforeUnmount(() => {
    active = false;
    observer?.disconnect();
    root.value?.removeEventListener("click", activate, true);
    root.value?.removeEventListener("toggle", toggled, true);
  });
}
