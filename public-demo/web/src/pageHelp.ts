import { inject, onBeforeUnmount, watch, type InjectionKey, type Ref } from "vue";

export interface PageHelpEntry { title: string; text: string }
export const pageHelpKey: InjectionKey<Ref<Map<symbol, PageHelpEntry[]>>> = Symbol("page-help");

export function usePageHelp(entries: Ref<PageHelpEntry[]>): boolean {
  const registry = inject(pageHelpKey, null);
  if (!registry) return false;
  const key = Symbol("page-help-entry");
  watch(entries, value => { registry.value.set(key, value); }, { immediate: true });
  onBeforeUnmount(() => { registry.value.delete(key); });
  return true;
}
