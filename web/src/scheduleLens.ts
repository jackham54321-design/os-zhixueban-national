import type { Job, Segment } from "./learningDemos";

// Interpret the runner chosen by schedule(). The view never chooses a job itself.
export type CpuMode = "SJF" | "SRTF";
export function isCpuLesson(id: unknown): boolean {
  return id === "KP-03-007" || id === "OS408-SC-KP-02";
}
export interface TaskSnapshot extends Job {
  left: number;
  state: "未到达" | "等待" | "运行" | "完成";
}

export function atTime(trace: Segment[], time: number) {
  return trace.find(s => s.start <= time && time < s.end);
}

export function atTick(jobs: Job[], trace: Segment[], time: number): TaskSnapshot[] {
  const running = atTime(trace, time)?.id;
  return jobs.map(job => {
    const spent = trace.reduce((sum, s) => s.id === job.id
      ? sum + Math.max(0, Math.min(s.end, time) - s.start) : sum, 0);
    const left = job.duration - spent;
    return { ...job, left, state: job.arrival > time ? "未到达" :
      left === 0 ? "完成" : job.id === running ? "运行" : "等待" };
  });
}

export function decisionTicks(jobs: Job[], ...traces: Segment[][]): number[] {
  const points = [0, ...jobs.map(j => j.arrival), ...traces.flatMap(trace => trace.map(s => s.end))];
  return [...new Set(points)].sort((a, b) => a - b);
}

export function explainTick(tasks: TaskSnapshot[], trace: Segment[], time: number, mode: CpuMode) {
  const active = tasks.find(t => t.state === "运行");
  const ready = tasks.filter(t => t.state === "等待");
  const previous = atTime(trace, time - 1)?.id;
  const last = tasks.find(t => t.id === previous);
  const arriving = tasks.filter(t => t.arrival === time);
  const first = arriving.map(t => t.id).join("、");
  if (!active) {
    return tasks.some(t => t.state === "未到达") ? "CPU 空闲，等待下一个任务到达。" : "所有任务均已完成。";
  }
  const id = active.id;
  if (last && last.left && last.id !== id) {
    return id + " 只需 " + active.left + "，比 " + last.id + " 剩余的 " + last.left + " 短，抢占 " + last.id + "。";
  }
  if (id === previous) {
    if (arriving.length) {
      if (mode === "SJF") return first + " 到达。" + id + " 还剩 " + active.left + "，不抢占，等它完成再选。";
      const same = arriving.some(t => t.left === active.left);
      return first + " 到达，" + (same ? "剩余时间相同" : "剩余时间更长") + "，" + id + " 继续运行。";
    }
    return id + " 继续运行，还剩 " + active.left + "。" +
      (ready.length ? ready.map(t => t.id).join("、") + " 正在等待。" : "没有其他任务在等待。");
  }
  const cause = last ? last.id + " 完成。" : "";
  if (!ready.length) return cause + (last ? "只剩 " : "此时只有 ") + id + " 可运行，" + id + " 还需 " + active.left + "。";
  const others = ready.map(t => t.id + "（" + t.left + "）").join("、");
  if (ready.some(t => t.left === active.left)) {
    return cause + "最短时间相同，先到者优先，同时到达按编号选 " + id + "。";
  }
  return cause + "与 " + others + " 相比，" + id + " 只需 " + active.left + "，先运行。";
}
