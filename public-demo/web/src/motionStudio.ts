import { computed, inject, ref } from "vue";
import { motionEnabledKey } from "./uiPreferences";

export const studioEnabled = import.meta.env.VITE_OS_MOTION_STUDIO === "true";
export type MotionMode = "focus" | "immersive";
export function useMotionMode() {
  const enabled = inject(motionEnabledKey, ref(true));
  return computed<MotionMode>(() => enabled.value ? "immersive" : "focus");
}
