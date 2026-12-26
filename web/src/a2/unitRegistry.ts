import { shallowRef, watch } from "vue";
import { processUnit } from "./a2ProcessUnit";
import type { UnitLesson } from "./a2Schema";

// Inverted from lesson_checks.json anchors. The three exam-only anchors keep their source IDs.
export const OS408_TO_CANONICAL_KP: Readonly<Record<string, string>> = {
  "OS408-OV-KP-01": "KP-01-029",
  "OS408-OV-KP-02": "KP-01-036",
  "OS408-OV-KP-03": "KP-04-005",
  "OS408-OV-KP-04": "OS408-OV-KP-04",
  "OS408-OV-KP-05": "OS408-OV-KP-05",
  "OS408-PT-KP-01": "KP-02-039",
  "OS408-PT-KP-02": "KP-02-040",
  "OS408-PT-KP-03": "KP-02-041",
  "OS408-PT-KP-04": "KP-02-010",
  "OS408-PT-KP-05": "KP-02-026",
  "OS408-PT-KP-06": "KP-02-043",
  "OS408-SC-KP-01": "KP-03-003",
  "OS408-SC-KP-02": "KP-03-007",
  "OS408-SC-KP-03": "KP-03-011",
  "OS408-SC-KP-04": "OS408-SC-KP-04",
  "OS408-SD-KP-01": "KP-02-016",
  "OS408-SD-KP-02": "KP-02-019",
  "OS408-SD-KP-03": "KP-02-021",
  "OS408-SD-KP-04": "KP-02-023",
  "OS408-SD-KP-05": "KP-02-046",
  "OS408-SD-KP-06": "KP-03-045",
  "OS408-SD-KP-07": "KP-03-050",
  "OS408-MM-KP-01": "KP-04-008",
  "OS408-MM-KP-02": "KP-04-038",
  "OS408-MM-KP-03": "KP-04-023",
  "OS408-MM-KP-04": "KP-04-027",
  "OS408-MM-KP-05": "KP-05-024",
  "OS408-MM-KP-06": "KP-05-015",
  "OS408-FS-KP-01": "KP-07-026",
  "OS408-FS-KP-02": "KP-07-031",
  "OS408-FS-KP-03": "KP-07-029",
  "OS408-FS-KP-04": "KP-07-018",
  "OS408-FS-KP-05": "KP-07-032",
  "OS408-FS-KP-06": "KP-08-020",
  "OS408-IO-KP-01": "KP-06-005",
  "OS408-IO-KP-02": "KP-06-016",
  "OS408-IO-KP-03": "KP-06-035",
  "OS408-IO-KP-04": "KP-06-025",
  "OS408-IO-KP-05": "KP-06-024",
  "OS408-ST-KP-01": "KP-08-025",
  "OS408-ST-KP-02": "KP-08-014",
  "OS408-ST-KP-03": "KP-06-003"
};

export const ESSENTIAL_TO_CANONICAL_KP: Readonly<Record<string, string>> = {
  "os-functions": "KP-01-029",
  "process-program": "KP-02-039",
  "critical-section": "KP-02-046",
  "deadlock-basics": "KP-03-046",
  "static-allocation": "KP-03-046",
  "paging-tradeoffs": "KP-04-019",
  "process-states": "KP-02-041",
  "process-thread": "KP-02-043",
  "io-control": "KP-06-016",
  "os-characteristics": "KP-01-012",
  "concurrent-execution": "KP-01-012",
  "buffering-basics": "KP-06-025",
  "paging-segmentation": "KP-04-027",
  "locality-principle": "KP-05-023",
  "page-fault-interrupt": "KP-05-024",
  "mailbox-types": "KP-02-026",
  "scheduling-levels": "KP-03-002",
  "linking-modes": "KP-04-005",
  "hrrn-basics": "KP-03-007",
  "storage-hierarchy": "KP-05-023",
  "partition-algorithms": "KP-04-011",
  "deadlock-handling": "KP-03-033",
  "pcb-basics": "KP-02-040",
  "system-call-basics": "KP-01-030",
  "file-basics": "KP-07-026"
};

const chapters = import.meta.glob<{ lessons: UnitLesson[] }>("../data/units/*.json", { import: "default" });
const catalog = new Map<string, UnitLesson>(processUnit.lessons.map(lesson => [lesson.kp, lesson]));
const bundles = new Map<string, Promise<void>>();

function canonical(id: string) {
  return Object.hasOwn(OS408_TO_CANONICAL_KP, id) ? OS408_TO_CANONICAL_KP[id] : id;
}

export function getSyncUnitLesson(id: string): UnitLesson | undefined {
  return catalog.get(canonical(id));
}

export function hasUnifiedCatalogEntry(id: string): boolean {
  return !!getSyncUnitLesson(id);
}

export async function loadUnitLesson(id: string): Promise<UnitLesson | undefined> {
  const kp = canonical(id);
  if (catalog.has(kp)) return catalog.get(kp);
  const chapter = /^KP-(0[1-8])-\d{3}$/.exec(kp)?.[1];
  const name = chapter ? `ch${chapter}` : Object.hasOwn(OS408_TO_CANONICAL_KP, kp) ? "os408Extra" : undefined;
  if (!name) return;
  if (!bundles.has(name)) {
    const load = chapters[`../data/units/${name}.json`];
    bundles.set(name, load().then(({ lessons }) => {
      for (const lesson of lessons) {
        if (!catalog.has(lesson.kp)) catalog.set(lesson.kp, lesson);
      }
    }).catch(error => {
      bundles.delete(name);
      throw error;
    }));
  }
  await bundles.get(name);
  return catalog.get(kp);
}

// Invalidate pending imports on navigation or unmount, including A → B → A transitions.
export function useUnitLesson(source: () => string | undefined) {
  const lesson = shallowRef<UnitLesson>();
  watch(source, (id, _, onCleanup) => {
    lesson.value = id ? getSyncUnitLesson(id) : undefined;
    if (!id || lesson.value) return;
    let current = true;
    onCleanup(() => { current = false; });
    loadUnitLesson(id).then(result => {
      if (current) lesson.value = result;
    }).catch(() => { /* Leave the original teaching blocks available on chunk failure. */ });
  }, { immediate: true, flush: "sync" });
  return lesson;
}
