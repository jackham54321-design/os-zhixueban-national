// Public scene facts only. Original lesson HTML owns operations and learning state.
export type CourseAssetTopic = "partition-homework" | "buffering-basics" | "address-homework" | "file-linked" | "storage-hierarchy" | "process-thread" | "io-control" | "page-fault-interrupt" | "linking-modes" | "bridge";
export type CourseAssetAction = "request" | "next" | "previous" | "finish" | "reset" | "send" | "consume" | "buffered" | "unbuffered" | "paging" | "read" | "first" | "hit" | "run" | "write" | "stack" | "P1" | "P2" | "Q1" | "Q2" | "direct" | "interrupt" | "dma" | "channel" | "single" | "double" | "external" | "static" | "load" | "runtime" | "one" | "same" | "asym" | "enterSN" | "enterNS" | "exitSN" | "exitNS" | "N1" | "N2" | "N3" | "N4" | "N5";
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
export type ThreadId = "P1" | "P2" | "Q1" | "Q2";
export interface ThreadRegisters { pc: number; stack: number }
export interface ProcessThreadAssetState {
  topic: "process-thread";
  visible: boolean;
  step: number;
  selected: ThreadId;
  processes: {
    P: { shared: number; threads: { P1: ThreadRegisters; P2: ThreadRegisters } };
    Q: { shared: number; threads: { Q1: ThreadRegisters; Q2: ThreadRegisters } };
  };
}
export type IoMode = "direct" | "interrupt" | "dma" | "channel";
export interface IoControlAssetState {
  topic: "io-control";
  visible: boolean;
  mode: IoMode;
  step: number;
  totalSteps: number;
  cpuState: string;
  transferBy: null | "—" | "CPU" | "DMA控制器" | "I/O通道";
  transferred: number;
  notification: string;
  completed: boolean;
}
export type FaultMode = "single" | "double" | "external";
export type FaultPage = "A" | "B";
export interface PageFaultAssetState {
  topic: "page-fault-interrupt";
  visible: boolean;
  mode: FaultMode;
  step: number;
  totalSteps: number;
  pc: 100 | 104;
  savedPC: null | 100 | 104;
  pageFaults: number;
  processState: "运行" | "阻塞" | "就绪";
  residentPages: FaultPage[];
  retried: number;
  completed: boolean;
  cpuPhase: string;
  phase: "start" | "fault" | "io" | "ready" | "retry" | "complete" | "boundary" | "external";
  activePage: FaultPage | null;
}
export type LinkingMode = "static" | "load" | "runtime";
export type LinkingModule = "A" | "B" | "C";
export interface LinkingAssetState {
  topic: "linking-modes";
  visible: boolean;
  mode: LinkingMode;
  step: number;
  totalSteps: 2 | 3;
  linkedTargets: ("B" | "C")[];
  residentModules: LinkingModule[];
  loadedUnits: number;
  loadCounts: { A: 0 | 1; B: 0 | 1; C: 0 | 1 };
  completed: boolean;
}
export type BridgeMode = "one" | "same" | "asym";
export type BridgeDirection = "SN" | "NS";
export interface BridgeAssetState {
  topic: "bridge";
  visible: boolean;
  mode: BridgeMode;
  limit: number;
  inside: { SN: number[]; NS: number[] };
  owner: BridgeDirection | null;
  bridge: 0 | 1;
  slots: { SN: number; NS: number };
  seq: number;
  notice: string;
}
// A visual transition key only; rejection feedback does not create a new walker.
export function bridgeAssetKey(s: BridgeAssetState): string {
  return [s.mode,s.limit,s.seq,s.inside.SN.join(','),s.inside.NS.join(',')].join('|');
}
export type CourseAssetState = PartitionAssetState | BufferAssetState | PagingAssetState | LinkedAssetState | HierarchyAssetState | ProcessThreadAssetState | IoControlAssetState | PageFaultAssetState | LinkingAssetState | BridgeAssetState;
export const COURSE_ASSET_STATE = "os-agent:course-asset-state:v1";
export const COURSE_ASSET_CONTROL = "os-agent:course-asset-control:v1";

export function pageFaultScene(mode:FaultMode, step:number):PageFaultAssetState {
    const phases = {single:["start","fault","io","ready","retry","complete"],
      double:["start","fault","io","ready","retry","fault","io","ready","retry","complete"],
      external:["start","boundary","external","complete"]} as const;
    if (!integer(step,0,phases[mode].length-1)) throw new RangeError("Invalid fault step");
    const phase = phases[mode][step]!;
    const pc = mode === "external" && step > 0 || phase === "complete" ? 104 : 100;
    const savedPC = mode === "external" ? (step >= 2 ? 104 : null) : step > 0 ? 100 : null;
    const pageFaults = mode === "external" ? 0 : mode === "double" && step >= 5 ? 2 : Number(step > 0);
    const residentPages: FaultPage[] = mode === "external" || step < 3 ? [] : mode === "double" && step >= 7 ? ["A","B"] : ["A"];
    const processState = phase === "io" ? "阻塞" : phase === "ready" ? "就绪" : "运行";
    const retried = mode === "external" ? 0 : mode === "double" && step >= 8 ? 2 : Number(step >= 4);
    const activePage = mode === "external" || step === 0 || phase === "complete" ? null : mode === "double" && step >= 5 ? "B" : "A";
    const cpuPhase = {start:"执行PC100",fault:"内核处理缺页异常",io:"等待外存I/O，CPU可调度别的进程",
      ready:"I/O完成通知已处理，等待调度",retry:"重新执行PC100",boundary:"PC100已完成，进入指令边界",
      external:"处理外部中断通知",complete:mode === "external" ? "返回并执行PC104" : "PC100执行成功，准备PC104"}[phase];
    return {topic:"page-fault-interrupt",visible:true,mode,step,totalSteps:phases[mode].length-1,pc,savedPC,pageFaults,
      processState,residentPages,retried,completed:phase === "complete",cpuPhase,phase,activePage};
}

// Validate the existing lesson's published facts; these do not drive its steps.
const IO_FACTS = {
  direct: [["待启动",null,0,"尚未"],["启动","—",0,"尚未"],["反复查询","—",0,"未就绪"],
    ["反复查询","—",0,"查询发现就绪"],["搬运数据","CPU",1,"查询已就绪"],
    ["搬运数据","CPU",2,"查询已就绪"],["搬运数据","CPU",3,"查询已就绪"],
    ["搬运数据","CPU",4,"查询已就绪"],["继续程序","CPU",4,"查询确认完成"]],
  interrupt: [["待启动",null,0,"尚未"],["启动","—",0,"尚未"],["做其他工作","—",0,"等待设备"],
    ["处理中断","—",0,"收到中断"],["搬运数据","CPU",1,"已收到通知"],
    ["搬运数据","CPU",2,"已收到通知"],["搬运数据","CPU",3,"已收到通知"],
    ["搬运数据","CPU",4,"已收到通知"],["做其他工作","CPU",4,"处理完成"]],
  dma: [["待启动",null,0,"尚未"],["启动","—",0,"尚未"],["做其他工作","DMA控制器",0,"等待完成"],
    ["做其他工作","DMA控制器",4,"等待完成"],["处理完成","DMA控制器",4,"完成中断"],
    ["做其他工作","DMA控制器",4,"处理完成"]],
  channel: [["待启动",null,0,"尚未"],["启动","—",0,"尚未"],["做其他工作","I/O通道",2,"进行中"],
    ["做其他工作","I/O通道",4,"进行中"],["处理完成","I/O通道",4,"完成通知"],
    ["做其他工作","I/O通道",4,"处理完成"]],
} as const;

function record(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}
function integer(value: unknown, low: number, high: number): value is number {
  return typeof value === "number" && Number.isSafeInteger(value) && value >= low && value <= high;
}
export function parseCourseAssetState(value: unknown, topic: CourseAssetTopic): CourseAssetState | null {
  if (!record(value) || value.type !== COURSE_ASSET_STATE || value.topic !== topic || typeof value.visible !== "boolean") return null;
  if (topic === "bridge") {
    const mode=value.mode;
    if (mode !== "one" && mode !== "same" && mode !== "asym" || !integer(value.limit,1,5)
      || !integer(value.seq,0,Number.MAX_SAFE_INTEGER) || !record(value.inside) || !record(value.slots)
      || typeof value.notice !== "string" || value.notice.length > 600) return null;
    const inside=value.inside,slots=value.slots,seq=value.seq,limit=value.limit;
    if (!Array.isArray(inside.SN) || !Array.isArray(inside.NS)
      || [...inside.SN,...inside.NS].some(id=>!integer(id,1,seq))) return null;
    const sn=inside.SN as number[],ns=inside.NS as number[],total=sn.length+ns.length;
    const capSN=mode === "one" ? 1 : limit,capNS=mode === "same" ? limit : 1;
    if (sn.length>capSN || ns.length>capNS || sn.length && ns.length
      || new Set([...sn,...ns]).size !== total || value.owner !== (sn.length ? "SN" : ns.length ? "NS" : null)
      || value.bridge !== (total ? 0 : 1) || slots.SN !== capSN-sn.length || slots.NS !== capNS-ns.length
      || sn.some((id,i)=>i>0 && id<=sn[i-1]!) || ns.some((id,i)=>i>0 && id<=ns[i-1]!)) return null;
    return {topic,visible:value.visible,mode,limit,inside:{SN:[...sn],NS:[...ns]},owner:value.owner as BridgeDirection|null,
      bridge:total?0:1,slots:{SN:capSN-sn.length,NS:capNS-ns.length},seq,notice:value.notice};
  }
  if (topic === "linking-modes") {
    const mode=value.mode;
    if (mode !== "static" && mode !== "load" && mode !== "runtime") return null;
    const totalSteps=mode === "load" ? 2 : 3;
    if (!integer(value.step,0,totalSteps) || value.totalSteps !== totalSteps || !record(value.loadCounts)) return null;
    const step=value.step;
    const counts=value.loadCounts;
    const linkedTargets: ("B"|"C")[] = step === 0 || mode === "runtime" && step === 1 ? [] : mode === "runtime" ? ["B"] : ["B","C"];
    const residentModules: LinkingModule[] = step === 0 || mode === "static" && step === 1 ? [] : mode === "runtime" ? step === 1 ? ["A"] : ["A","B"] : ["A","B","C"];
    const loadedUnits=residentModules.length === 0 ? 0 : mode === "runtime" ? step === 1 ? 4 : 7 : 9;
    const loadCounts={A:Number(residentModules.includes("A")) as 0|1,B:Number(residentModules.includes("B")) as 0|1,C:Number(residentModules.includes("C")) as 0|1};
    if (!Array.isArray(value.linkedTargets) || value.linkedTargets.length !== linkedTargets.length
      || value.linkedTargets.some((m,i)=>m !== linkedTargets[i]) || !Array.isArray(value.residentModules)
      || value.residentModules.length !== residentModules.length || value.residentModules.some((m,i)=>m !== residentModules[i])
      || value.loadedUnits !== loadedUnits || value.completed !== (step === totalSteps)
      || (["A","B","C"] as const).some(m=>counts[m] !== loadCounts[m])) return null;
    return {topic,visible:value.visible,mode,step,totalSteps,linkedTargets,residentModules,loadedUnits,loadCounts,completed:step === totalSteps};
  }
  if (topic === "page-fault-interrupt") {
    const mode = value.mode;
    if (mode !== "single" && mode !== "double" && mode !== "external") return null;
    if (!integer(value.step,0,9)) return null;
    const end = mode==="single"?5:mode==="double"?9:3;
    if (value.step>end || value.totalSteps!==end) return null;
    const scene=pageFaultScene(mode,value.step);
    const {phase,pc,savedPC,pageFaults,processState,retried,activePage,cpuPhase,residentPages}=scene;
    if (value.phase !== phase || value.pc !== pc || value.savedPC !== savedPC || value.pageFaults !== pageFaults
      || value.processState !== processState || value.retried !== retried || value.activePage !== activePage
      || value.cpuPhase !== cpuPhase || value.completed !== (phase === "complete") || !Array.isArray(value.residentPages)
      || value.residentPages.length !== residentPages.length || value.residentPages.some((p,i)=>p !== residentPages[i])) return null;
    return {...scene,visible:value.visible};
  }
  if (topic === "process-thread") {
    const ids = ["P1", "P2", "Q1", "Q2"] as const;
    if (!ids.includes(value.selected as ThreadId) || !integer(value.step,0,Number.MAX_SAFE_INTEGER)
      || !record(value.processes)) return null;
    const parsed = {} as ProcessThreadAssetState["processes"];
    let total = 0;
    for (const process of ["P", "Q"] as const) {
      const p = value.processes[process];
      if (!record(p) || !integer(p.shared,0,Number.MAX_SAFE_INTEGER) || !record(p.threads)) return null;
      const threads: Record<string,ThreadRegisters> = {};
      for (const id of ids.filter(id => id.startsWith(process))) {
        const t = p.threads[id];
        if (!record(t) || !integer(t.pc,0,Number.MAX_SAFE_INTEGER) || !integer(t.stack,0,Number.MAX_SAFE_INTEGER)) return null;
        threads[id] = {pc:t.pc,stack:t.stack}; total += t.pc + t.stack;
      }
      total += p.shared;
      Object.assign(parsed,{[process]:{shared:p.shared,threads}});
    }
    if (!Number.isSafeInteger(total) || total !== value.step) return null;
    return {topic,visible:value.visible,step:value.step,selected:value.selected as ThreadId,processes:parsed};
  }
  if (topic === "io-control") {
    const mode = value.mode;
    if (mode !== "direct" && mode !== "interrupt" && mode !== "dma" && mode !== "channel") return null;
    const facts = IO_FACTS[mode];
    if (!integer(value.step,0,facts.length-1) || value.totalSteps !== facts.length-1
      || value.completed !== (value.step === facts.length-1)) return null;
    const [cpuState,transferBy,transferred,notification] = facts[value.step]!;
    if (value.cpuState !== cpuState || value.transferBy !== transferBy || value.transferred !== transferred
      || value.notification !== notification) return null;
    return {topic,visible:value.visible,mode,step:value.step,totalSteps:facts.length-1,
      cpuState,transferBy,transferred,notification,completed:value.step === facts.length-1};
  }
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
