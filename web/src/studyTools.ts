export type StudyProblem =
  | { kind: "paging"; address: number; page_size?: number | null; page_unit: "B" | "KB"; memory_size?: number | null; memory_unit?: "B" | "KB" | null; frame_count?: number | null; page_count?: number | null; page_table: { page: number; frame?: number | null; present?: boolean }[] }
  | { kind: "banker"; available: number[]; processes: { name: string; allocation: number[]; maximum: number[] }[]; request?: { process: string; resources: number[] } | null }
  | { kind: "replacement"; algorithm: "FIFO" | "LRU" | "OPT"; frame_count: number; references: number[] };

export interface StudyToolStep {
  title: string;
  detail: string;
  rows?: { process: string; need: number[] }[];
  values?: { page?: number; frame?: number; offset?: number; page_starts?: { page: number; frame: number; address: number }[]; reference?: number; hit?: boolean; evicted?: number | null; frames?: (number | null)[]; faults?: number; process?: string; work_before?: number[]; need?: number[]; released?: number[]; work_after?: number[] };
}
export interface StudyToolResult {
  version: string; kind: StudyProblem["kind"]; input_fingerprint: string; input: StudyProblem;
  status: "computed" | "needs_input"; outcome: string; summary: string;
  facts: Record<string, unknown>; steps: StudyToolStep[]; assumptions: string[];
}
export const studyToolNames: Record<StudyProblem["kind"], string> = {
  paging: "分页地址换算", banker: "银行家算法", replacement: "页面置换"
};

export function readInteger(text: string, label: string, maximum = 1_000_000): number {
  if (!/^\d+$/.test(text.trim())) throw new Error(`请完整填写${label}，使用非负整数。`);
  const value = Number(text.trim());
  if (!Number.isSafeInteger(value) || value > maximum) throw new Error(`${label}超出本工具范围。`);
  return value;
}
export function readVector(text: string, label: string, maximumLength: number): number[] {
  const values = text.trim().split(/[\s,，、]+/).filter(Boolean);
  if (!values.length || values.length > maximumLength) throw new Error(`请填写${label}，最多 ${maximumLength} 个数，用空格或逗号隔开。`);
  return values.map(value => readInteger(value, label));
}
