import { inject, onBeforeUnmount, type InjectionKey } from "vue";

export const appLeaveGuards: InjectionKey<Set<() => boolean>> = Symbol("app-leave-guards");

export function registerAppLeaveGuard(guard: () => boolean): void {
  const guards = inject(appLeaveGuards, null);
  guards?.add(guard);
  onBeforeUnmount(() => guards?.delete(guard));
}
