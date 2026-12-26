// This channel carries only public diagram state. The existing lesson iframe
// owns all exercise choices, calculations and timing; the 3D view is a reader.
export const DISK_SCENE_STATE = "os-agent:disk-scene-state:v1";
export const DISK_SCENE_CONTROL = "os-agent:disk-scene-control:v1";
export type DiskLessonTopic = "file-bitmap" | "disk-rotation" | "disk-seek";
export type DiskSceneAction = "request" | "next" | "previous" | "reset" | "original" | "optimized" | "finish" | "fcfs" | "sstf" | "scan" | "cscan";

interface SnapshotBase { topic: DiskLessonTopic; visible: boolean }
export interface DiskStructureSnapshot extends SnapshotBase {
  topic: "file-bitmap";
  surfaces: 8 | 10;
  tracksPerSurface: 100;
  sectorsPerTrack: 16;
  sectorBytes: 512;
}
export interface DiskRotationSnapshot extends SnapshotBase {
  topic: "disk-rotation";
  cursor: number;
  end: number;
  layout: "original" | "optimized";
  sectorUnder: number;
  phase: "idle" | "wait" | "read" | "process";
  record: string | null;
}
export interface DiskSeekSnapshot extends SnapshotBase {
  topic: "disk-seek";
  algorithm: "FCFS" | "SSTF" | "SCAN" | "CSCAN";
  position: number;
  path: number[];
  distance: number;
}
export type DiskLessonSnapshot = DiskStructureSnapshot | DiskRotationSnapshot | DiskSeekSnapshot;

function object(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}
function integer(value: unknown, low: number, high: number): value is number {
  return typeof value === "number" && Number.isInteger(value) && value >= low && value <= high;
}
export function parseDiskSceneState(value: unknown, topic: DiskLessonTopic): DiskLessonSnapshot | null {
  if (!object(value) || value.type !== DISK_SCENE_STATE || value.topic !== topic
      || typeof value.visible !== "boolean") return null;
  if (topic === "file-bitmap") {
    if ((value.surfaces !== 8 && value.surfaces !== 10) || value.tracksPerSurface !== 100
        || value.sectorsPerTrack !== 16 || value.sectorBytes !== 512) return null;
    return { topic, visible: value.visible, surfaces: value.surfaces,
      tracksPerSurface: 100, sectorsPerTrack: 16, sectorBytes: 512 };
  }
  if (topic === "disk-seek") {
    if (typeof value.algorithm !== "string" || !["FCFS", "SSTF", "SCAN", "CSCAN"].includes(value.algorithm)
        || !integer(value.position, 0, 8) || !Array.isArray(value.path) || value.path.length !== 9
        || value.path[0] !== 72 || !value.path.every(track => integer(track, 0, 220))
        || [...value.path.slice(1)].sort((a, b) => a - b).join(",") !== "14,37,65,82,98,122,124,220") return null;
    const path = value.path as number[];
    const distance = path.slice(1, value.position + 1)
      .reduce((sum, track, index) => sum + Math.abs(track - path[index]!), 0);
    if (value.distance !== distance) return null;
    return { topic, visible: value.visible, algorithm: value.algorithm as DiskSeekSnapshot["algorithm"],
      position: value.position, path: [...path], distance };
  }
  if ((value.layout !== "original" && value.layout !== "optimized")
      || value.end !== (value.layout === "original" ? 66 : 24)
      || !integer(value.cursor, 0, value.end as number)
      || value.sectorUnder !== value.cursor % 8 + 1
      || typeof value.phase !== "string" || !["idle", "wait", "read", "process"].includes(value.phase)
      || (value.cursor === value.end) !== (value.phase === "idle")
      || (value.record !== null && (typeof value.record !== "string" || !/^[A-H]$/.test(value.record)))
      || (value.cursor === value.end) !== (value.record === null)) return null;
  return { topic, visible: value.visible, layout: value.layout, cursor: value.cursor,
    end: value.end as number, sectorUnder: value.sectorUnder as number,
    phase: value.phase as DiskRotationSnapshot["phase"], record: value.record as string | null };
}

export function ownDiskFrame(root: HTMLElement | null, source: MessageEventSource | null): Window | null {
  if (!root || !source) return null;
  for (const frame of root.querySelectorAll<HTMLIFrameElement>("iframe.supplemental-html-demo")) {
    if (frame.contentWindow === source) return frame.contentWindow;
  }
  return null;
}

export function diskSceneControl(topic: DiskLessonTopic, action: DiskSceneAction) {
  return { type: DISK_SCENE_CONTROL, topic, action };
}
