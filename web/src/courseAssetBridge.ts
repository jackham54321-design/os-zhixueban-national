// Public scene facts only. Original lesson HTML owns operations and learning state.
export type CourseAssetTopic = "partition-homework" | "buffering-basics" | "address-homework" | "file-linked" | "storage-hierarchy";
export type CourseAssetAction = "request" | "next" | "previous" | "finish" | "reset" | "send" | "consume" | "buffered" | "unbuffered" | "paging" | "read" | "first" | "hit";
export interface PartitionAssetState {
  topic: "partition-homework";
  visible: boolean;
  step: number;
  segments: { kind: "OS" | "free" | "J1" | "J2" | "J3" | "J4" | "J5"; start: number; end: number }[];
}
export interface BufferAssetState {
  topic: "buffering-basics";
  visible: boolean;
  step: number;
  mode: "buffered" | "unbuffered";
  produced: number;
  consumed: number;
  queue: number[];
  capacity: 1 | 4;
  waiting: "full" | "empty" | "all_sent" | "complete" | null;
  lastAction: "send" | "consume" | null;
}
export interface PagingAssetState {
  topic: "address-homework";
  visible: boolean;
  mode: "paging" | "segment";
  step: number;
  pageSize: number;
  pageTable: number[];
  paging: { logical: number; page: number; offset: number; frame: number; physical: number } | null;
  result: number | null;
}
export interface LinkedAssetState {
  topic: "file-linked";
  visible: boolean;
  chain: number[];
  blockSize: number;
  offset: number;
  targetLogical: number;
  byteInBlock: number;
  traceIndex: number;
  currentPhysical: number | null;
  diskReads: number;
  targetRead: boolean;
  tableResident: boolean;
}
export type StorageLevel = "register" | "cache" | "memory" | "disk";
export interface HierarchyAssetState {
  topic: "storage-hierarchy";
  visible: boolean;
  mode: "first" | "hit";
  step: number;
  selectedLevel: StorageLevel;
  residentLevels: StorageLevel[];
  route: StorageLevel[];
  cpuReady: boolean;
}
export type CourseAssetState = PartitionAssetState | BufferAssetState | PagingAssetState | LinkedAssetState | HierarchyAssetState;
export const COURSE_ASSET_STATE = "os-agent:course-asset-state:v1";
export const COURSE_ASSET_CONTROL = "os-agent:course-asset-control:v1";

function record(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}
function integer(value: unknown, low: number, high: number): value is number {
  return typeof value === "number" && Number.isSafeInteger(value) && value >= low && value <= high;
}
export function parseCourseAssetState(value: unknown, topic: CourseAssetTopic): CourseAssetState | null {
  if (!record(value) || value.type !== COURSE_ASSET_STATE || value.topic !== topic || typeof value.visible !== "boolean") return null;
  if (topic === "file-linked") {
    const chain = [5, 7, 14, 4, 10];
    if (value.blockSize !== 512 || !Array.isArray(value.chain) || value.chain.length !== chain.length
        || value.chain.some((block, i) => block !== chain[i]) || !integer(value.offset, 0, 2559)
        || value.targetLogical !== Math.floor(value.offset / 512) || value.byteInBlock !== value.offset % 512
        || !integer(value.traceIndex, -1, Math.floor(value.offset / 512)) || typeof value.targetRead !== "boolean"
        || typeof value.tableResident !== "boolean" || !integer(value.diskReads, 0, 2)
        || value.currentPhysical !== (value.traceIndex < 0 ? null : chain[value.traceIndex])
        || (value.targetRead && value.traceIndex !== value.targetLogical)
        || value.diskReads !== Number(value.traceIndex >= 0 && !value.tableResident) + Number(value.targetRead)) return null;
    return { topic, visible: value.visible, chain, blockSize: 512, offset: value.offset,
      targetLogical: value.targetLogical as number, byteInBlock: value.byteInBlock as number,
      traceIndex: value.traceIndex, currentPhysical: value.currentPhysical as number | null,
      diskReads: value.diskReads, targetRead: value.targetRead, tableResident: value.tableResident };
  }
  if (topic === "storage-hierarchy") {
    if (value.mode !== "first" && value.mode !== "hit") return null;
    const route: StorageLevel[] = value.mode === "first" ? ["disk", "memory", "cache", "register"] : ["cache", "register"];
    if (!integer(value.step, 0, route.length - 1) || !Array.isArray(value.route) || value.route.length !== route.length
        || value.route.some((level, i) => level !== route[i]) || !["register", "cache", "memory", "disk"].includes(value.selectedLevel as string)
        || !Array.isArray(value.residentLevels)) return null;
    const expected = [...new Set<StorageLevel>([...(value.mode === "first" ? ["disk" as const] : ["disk", "memory", "cache"] as StorageLevel[]), ...route.slice(1, value.step + 1)])];
    if (value.residentLevels.length !== expected.length || new Set(value.residentLevels).size !== expected.length
        || value.residentLevels.some(level => !expected.includes(level)) || value.cpuReady !== expected.includes("register")) return null;
    return { topic, visible: value.visible, mode: value.mode, step: value.step, selectedLevel: value.selectedLevel as StorageLevel,
      residentLevels: [...value.residentLevels] as StorageLevel[], route, cpuReady: value.cpuReady as boolean };
  }
  if (topic === "address-homework") {
    if ((value.mode !== "paging" && value.mode !== "segment") || !integer(value.step, 0, value.mode === "paging" ? 4 : 3)
        || value.pageSize !== 4096 || !Array.isArray(value.pageTable) || value.pageTable.length !== 4
        || !value.pageTable.every(frame => integer(frame, 0, 15)) || new Set(value.pageTable).size !== 4) return null;
    if (value.mode === "segment") {
      return value.paging === null && value.result === null
        ? { topic, visible: value.visible, mode: value.mode, step: value.step, pageSize: value.pageSize, pageTable: [...value.pageTable], paging: null, result: null } : null;
    }
    const p = value.paging;
    if (!record(p) || !integer(p.logical, 0, 16383) || !integer(p.page, 0, 3) || !integer(p.offset, 0, 4095)
        || !integer(p.frame, 0, 15) || !integer(p.physical, 0, 65535)
        || p.page !== Math.floor(p.logical / 4096) || p.offset !== p.logical % 4096
        || p.frame !== value.pageTable[p.page] || p.physical !== p.frame * 4096 + p.offset
        || value.result !== (value.step === 4 ? p.physical : null)) return null;
    return { topic, visible: value.visible, mode: value.mode, step: value.step, pageSize: value.pageSize,
      pageTable: [...value.pageTable], paging: { logical: p.logical, page: p.page, offset: p.offset, frame: p.frame, physical: p.physical as number }, result: value.result as number | null };
  }
  if (topic === "partition-homework") {
    if (!integer(value.step, 0, 7) || !Array.isArray(value.segments) || value.segments.length < 2 || value.segments.length > 10) return null;
    const segments: PartitionAssetState["segments"] = [];
    for (const raw of value.segments) {
      if (!record(raw) || typeof raw.kind !== "string" || !["OS", "free", "J1", "J2", "J3", "J4", "J5"].includes(raw.kind)
          || !integer(raw.start, 0, 511) || !integer(raw.end, 1, 512) || raw.start >= raw.end) return null;
      const previous = segments.at(-1);
      if (raw.start !== (previous?.end ?? 0) || (!previous && (raw.kind !== "OS" || raw.end !== 126))
          || (previous && raw.kind === "OS")) return null;
      segments.push({ kind: raw.kind as PartitionAssetState["segments"][number]["kind"], start: raw.start, end: raw.end });
    }
    if (segments.at(-1)?.end !== 512) return null;
    return { topic, visible: value.visible, step: value.step, segments };
  }
  if ((value.mode !== "buffered" && value.mode !== "unbuffered") || !integer(value.step, 0, 12)
      || !integer(value.capacity, 1, 4)
      || value.capacity !== (value.mode === "buffered" ? 4 : 1)
      || !integer(value.produced, 0, 6) || !integer(value.consumed, 0, 6)
      || !Array.isArray(value.queue) || value.queue.length > value.capacity
      || value.produced !== value.consumed + value.queue.length
      || (value.waiting !== null && (typeof value.waiting !== "string" || !["full","empty","all_sent","complete"].includes(value.waiting)))
      || (value.lastAction !== null && value.lastAction !== "send" && value.lastAction !== "consume")) return null;
  const consumed = value.consumed;
  if (!value.queue.every((unit, index) => unit === consumed + index + 1)) return null;
  return { topic, visible: value.visible, step: value.step, mode: value.mode, capacity: value.capacity as 1 | 4,
    produced: value.produced, consumed, queue: [...value.queue], waiting: value.waiting as BufferAssetState["waiting"],
    lastAction: value.lastAction as BufferAssetState["lastAction"] };
}

export function ownCourseAssetFrame(root: HTMLElement | null, source: MessageEventSource | null): Window | null {
  if (!root || !source) return null;
  for (const frame of root.querySelectorAll<HTMLIFrameElement>("iframe.supplemental-html-demo")) {
    if (frame.contentWindow === source) return frame.contentWindow;
  }
  return null;
}
