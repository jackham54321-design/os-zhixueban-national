// Explicit public whitelist. Original examples only; no protected course exports.
export const learningDemos = [
  { slug: "process-states", title: "等CPU，还是等I/O？", topic: "进程状态", minutes: 6,
    lead: "游戏还没轮到运行，和游戏正在等硬盘读完，是同一种“等”吗？",
    takeaway: "能区分就绪与阻塞，并根据事件判断下一状态。",
    point: "KP-02-041", stage: "STG-02-1", source: "cpu-intro" },
  { slug: "cpu-scheduling", title: "短作业来了，要不要换人？", topic: "CPU调度", minutes: 8,
    lead: "长任务已经开始，短任务刚到。先做完，还是立刻切换？",
    takeaway: "能区分非抢占与抢占，亲手排出一条调度时间线。",
    point: "KP-03-007", stage: "STG-03-2", source: "cpu-sched" },
  { slug: "paging-address", title: "程序地址怎样找到内存？", topic: "分页地址转换", minutes: 8,
    lead: "地址2500并不一定就在物理内存的2500处。它怎样找到自己的位置？",
    takeaway: "能拆出页号与偏移，查页表，独立算出物理地址。",
    point: "KP-04-021", stage: "STG-04-2", source: "vm-paging" },
] as const;
export type DemoSlug = typeof learningDemos[number]["slug"];
export type ProcessState = "running" | "ready" | "blocked";
export type ProcessEvent = "slice_end" | "wait_io" | "io_complete" | "dispatch";
export const stateLabels: Record<ProcessState, string> = { running: "运行", ready: "就绪", blocked: "阻塞" };
export function processTransition(state: ProcessState, event: ProcessEvent, cpuFree: boolean): ProcessState {
  if (state === "running" && event === "slice_end") return "ready";
  if (state === "running" && event === "wait_io") return "blocked";
  if (state === "blocked" && event === "io_complete") return "ready";
  if (state === "ready" && event === "dispatch" && cpuFree) return "running";
  return state;
}
export const processCases: Array<{ title: string; initial: ProcessState; event: ProcessEvent; explanation: string }> = [
  { title: "游戏用完时间片，仍有指令能执行", initial: "running", event: "slice_end",
    explanation: "只差CPU，没有等待其他事件，所以运行转为就绪。" },
  { title: "编辑器发起读取，必须等待磁盘返回", initial: "running", event: "wait_io",
    explanation: "缺少I/O结果，即使给CPU也不能继续这一步，所以转为阻塞。" },
  { title: "下载进程等到数据，I/O已经完成", initial: "blocked", event: "io_complete",
    explanation: "等待的事件已经发生，先转为就绪；获得CPU调度后才转为运行。" },
];
export interface Job { id: string; arrival: number; duration: number }
export interface Segment { id: string; start: number; end: number }
export const schedulingCases: Array<{ title: string; jobs: Job[]; probe: number }> = [
  { title: "长任务先到，两个短任务随后到", jobs: [{ id: "A", arrival: 0, duration: 7 }, { id: "B", arrival: 2, duration: 4 }, { id: "C", arrival: 4, duration: 1 }], probe: 2 },
  { title: "短任务插入正在执行的任务", jobs: [{ id: "A", arrival: 0, duration: 4 }, { id: "B", arrival: 1, duration: 1 }, { id: "C", arrival: 2, duration: 2 }], probe: 1 },
  { title: "两个任务同时到，先比较服务需求", jobs: [{ id: "A", arrival: 0, duration: 3 }, { id: "B", arrival: 0, duration: 1 }, { id: "C", arrival: 3, duration: 2 }], probe: 0 },
];
export function schedule(jobs: Job[], preemptive: boolean): Segment[] {
  if (!jobs.length || jobs.some(job => !Number.isInteger(job.arrival) || job.arrival < 0 || !Number.isInteger(job.duration) || job.duration < 1 || job.duration > 100) || new Set(jobs.map(job => job.id)).size !== jobs.length) throw new Error("invalid jobs");
  const remaining = new Map(jobs.map(job => [job.id, job.duration]));
  const trace: Segment[] = [];
  let time = 0;
  let active: Job | undefined;
  while ([...remaining.values()].some(value => value > 0)) {
    const ready = jobs.filter(job => job.arrival <= time && remaining.get(job.id)! > 0);
    ready.sort((a, b) => remaining.get(a.id)! - remaining.get(b.id)! || a.arrival - b.arrival || a.id.localeCompare(b.id));
    if (!active || preemptive) {
      const shortest = ready[0];
      // Equal remaining work does not cause a gratuitous preemption.
      if (!active || (shortest && remaining.get(shortest.id)! < remaining.get(active.id)!)) active = shortest;
    }
    if (!active) { time = Math.min(...jobs.filter(job => job.arrival > time).map(job => job.arrival)); continue; }
    const last = trace.at(-1);
    if (last?.id === active.id && last.end === time) last.end += 1;
    else trace.push({ id: active.id, start: time, end: time + 1 });
    remaining.set(active.id, remaining.get(active.id)! - 1);
    time += 1;
    if (remaining.get(active.id) === 0) active = undefined;
  }
  return trace;
}
export const pagingCases = [
  { title: "1 KiB页面，地址2500", address: 2500, pageSize: 1024, frame: 5 },
  { title: "4 KiB页面，地址8208", address: 8208, pageSize: 4096, frame: 7 },
  { title: "页表项的存在位改变", address: 4000, pageSize: 1024, frame: 8 },
];
export function translateAddress(address: number, pageSize: number, frame: number, present: boolean): { page: number; offset: number; physical: number | null } {
  if (![address, pageSize, frame].every(Number.isSafeInteger) || address < 0 || pageSize < 1 || frame < 0 || !Number.isSafeInteger(frame * pageSize + address % pageSize)) throw new Error("invalid address model");
  return { page: Math.floor(address / pageSize), offset: address % pageSize,
    physical: present ? frame * pageSize + address % pageSize : null };
}
