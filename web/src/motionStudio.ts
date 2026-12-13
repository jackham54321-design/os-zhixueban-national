import { computed, inject, ref, type InjectionKey, type Ref } from "vue";
import { motionEnabledKey } from "./uiPreferences";

export const studioEnabled = import.meta.env.VITE_OS_MOTION_STUDIO === "true";
export type MotionMode = "fresh" | "focus" | "immersive";
export const studioModeKey: InjectionKey<Readonly<Ref<MotionMode>>> = Symbol("studio-motion");
export function useMotionMode() {
  const enabled = inject(motionEnabledKey, ref(true));
  return inject(studioModeKey, computed<MotionMode>(() => enabled.value ? "fresh" : "focus"));
}
