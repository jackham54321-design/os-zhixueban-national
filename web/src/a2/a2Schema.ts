import { processTransition, type ProcessState, type ProcessEvent } from "../learningDemos";
import type { ThreadId } from "../courseAssetBridge";
import {
  applyProcessThreadAction, createInitialProcessThreadState, selectThread, THREAD_IDS,
  type ProcessThreadAction
} from "../visuals/processThreadEngine";

export type A2Kp = "KP-02-039" | "KP-02-040" | "KP-02-041" | "KP-02-043";
export const A2_KP_IDS: ReadonlySet<string> = new Set<A2Kp>(["KP-02-039", "KP-02-040", "KP-02-041", "KP-02-043"]);

export interface OsGlossaryEntry {
  acronym: string;
  english: string;
  chinese: string;
  firstExpansion: string;
}
export interface BoardCell { id: string; group: string; label: string; gloss?: string }
export interface VerdictItem { text: string; holds: boolean; why: string; misconception?: string }
export interface CausalOption { text: string; causal: boolean; whyNot?: string; misconception?: string }
export interface ZeroTypingScenario {
  id: string;
  title: string;
  prompt: string;
  board?: {
    instruction: string;
    cells: BoardCell[];
    expected: string[] | { engine: "process-states" | "process-thread"; input: unknown };
    cellMisconception?: Record<string, string>;
  };
  verdicts: VerdictItem[];
  cause: { stem: string; options: CausalOption[] };
}
export type Board = NonNullable<ZeroTypingScenario["board"]>;
export interface ZeroTypingCheckConfig {
  schema: 1;
  kp: A2Kp;
  lessonTitle: string;
  misconceptions: Record<string, { belief: string }>;
  scenarios: ZeroTypingScenario[];
}
export interface StateInput { initial: ProcessState; event: ProcessEvent; cpuFree: boolean }
export interface ThreadStep { thread: ThreadId; action: ProcessThreadAction }
export interface GuidedPrediction {
  id: string;
  prompt: string;
  options: { id: string; label: string }[];
  feedback_by_option: Record<string, string>;
  demo: { engine: "process-states"; input: StateInput } |
    { engine: "process-thread"; input: ThreadStep; correct_option_id: string } |
    { engine: "predict-choice"; correct_option_id: string };
}
export interface A2Lesson {
  kp: A2Kp;
  title: string;
  sections: { id: string; label: string; heading: string; paragraphs: string[]; takeaway?: string }[];
  guided_predictions: GuidedPrediction[];
  comparison_rows?: { dimension: string; left_label?: string; right_label?: string; process: string; thread: string; basis: "observed" | "stated" }[];
  quick_card_bullets: string[];
  zero_typing_check: ZeroTypingCheckConfig;
}
export interface StepperVisualBox { title: string; value: string; active: boolean }
export interface StepperVisualStep { label: string; status: string; boxes: StepperVisualBox[] }
export interface CompareVisualAction { label: string; status: string; items: StepperVisualBox[] }
export type UnitVisualSpec =
  | { section_id: string; caption: string; kind: "stepper"; steps: StepperVisualStep[] }
  | { section_id: string; caption: string; kind: "compare"; actions: CompareVisualAction[] };

export interface UnitCheckConfig extends Omit<ZeroTypingCheckConfig, "kp"> { kp: string }
export interface UnitLesson extends Omit<A2Lesson, "kp" | "zero_typing_check"> {
  kp: string;
  visual?: UnitVisualSpec;
  zero_typing_check: UnitCheckConfig;
}
export interface A2ProcessUnitData { schema: 1; lessons: A2Lesson[] }
export interface CheckResult<K extends string = A2Kp> { kp: K; scenarioId: string; correct: boolean; confident: boolean }

// Deliberately flat: no scenario, answer objects, free-form notes or checkpoint data.
export interface HelpRequestPayload {
  lessonTitle: string;
  prompt: string;
  pickedLabels: string[];
  actualLabels: string[];
  belief: string;
}
export function buildMisconceptionPrompt({ lessonTitle, prompt, pickedLabels, actualLabels, belief }: HelpRequestPayload): string {
  return [
    `我在「${lessonTitle}」的情景“${prompt}”里判断错了。`,
    `我的预测：${pickedLabels.join("、") || "未选中任何项"}；模拟结果：${actualLabels.join("、") || "无模拟结果"}。`,
    `我原来的想法是：${belief}`,
    "请先用一个生活类比指出这个想法卡在哪一步，再问我一个小问题让我自己改正，先不要直接给结论。"
  ].join("\n");
}

function stateResult(input: unknown): string[] {
  const { initial, event, cpuFree } = input as StateInput;
  if (!["running", "blocked", "ready"].includes(initial) ||
      !["slice_end", "dispatch", "wait_io", "io_complete"].includes(event) || typeof cpuFree !== "boolean")
    throw new Error("Invalid process-states input");
  switch (processTransition(initial, event, cpuFree)) {
    case "running": return ["state_running", "cpu_occupied"];
    case "ready": return ["state_ready"];
    case "blocked": return ["state_blocked", "waiting_event"];
  }
}

function changedCells(input: unknown): string[] {
  const sequence = input as ThreadStep | { steps: ThreadStep[] };
  const steps = "steps" in sequence ? sequence.steps : [sequence];
  let state = createInitialProcessThreadState();
  for (const { thread, action } of steps) {
    if (!THREAD_IDS.includes(thread) || !["write", "stack", "run"].includes(action))
      throw new Error("Invalid process-thread step");
    if ((thread === "Q1" || thread === "Q2") && action !== "write")
      throw new Error("Unsupported Q thread private board step");
    state = applyProcessThreadAction(selectThread(state, thread), action);
  }
  const { P, Q } = state.processes;
  const cells = {
    "P.shared": P.shared, "P1.pc": P.threads.P1.pc, "P1.stack": P.threads.P1.stack,
    "P2.pc": P.threads.P2.pc, "P2.stack": P.threads.P2.stack, "Q.shared": Q.shared
  };
  return Object.entries(cells).filter(([, count]) => count !== 0).map(([key]) => key).sort();
}

export function resolveBoardExpected({ expected }: Board): string[] {
  if (Array.isArray(expected)) return [...expected];
  if (expected.engine === "process-states") return stateResult(expected.input);
  if (expected.engine === "process-thread") return changedCells(expected.input);
  throw new Error("Unknown board engine");
}

export function validateZeroTypingCheck(check: ZeroTypingCheckConfig): void {
  if (!A2_KP_IDS.has(check.kp)) throw new Error("Invalid check");
  validateCheck(check);
}

function validateCheck(check: UnitCheckConfig): void {
  if (check.schema !== 1 || !check.scenarios.length) throw new Error("Invalid check");
  for (const [key, entry] of Object.entries(check.misconceptions)) {
    if (!entry.belief?.trim()) throw new Error(`Empty belief: ${key}`);
  }
  for (const { id, board, verdicts, cause } of check.scenarios) {
    if (board) {
      const ids = new Set(board.cells.map(cell => cell.id));
      if (ids.size !== board.cells.length || [...resolveBoardExpected(board), ...Object.keys(board.cellMisconception ?? {})]
        .some(key => !ids.has(key))) throw new Error(`${id}: invalid board cells`);
    }
    if (verdicts.length < 3 || verdicts.length > 4 || !verdicts.some(v => v.holds === true) ||
        !verdicts.some(v => v.holds === false) || verdicts.some(v => typeof v.holds !== "boolean"))
      throw new Error(`${id}: invalid verdict mix`);
    const { options } = cause;
    if (options.length < 3 || options.length > 4 || options.filter(o => o.causal === true).length !== 1 ||
        options.some(o => typeof o.causal !== "boolean" || (!o.causal && !o.whyNot?.trim())))
      throw new Error(`${id}: invalid causal options`);
    const keys = [...verdicts, ...options].map(item => item.misconception).concat(Object.values(board?.cellMisconception ?? {}));
    for (const key of keys) {
      if (key !== undefined && !Object.hasOwn(check.misconceptions, key)) throw new Error(`${id}: unknown misconception ${key}`);
    }
  }
}

const nonempty = (value: unknown): value is string => typeof value === "string" && !!value.trim();
function uniqueIds(items: { id: string }[]) {
  return items.every(item => nonempty(item.id)) && new Set(items.map(item => item.id)).size === items.length;
}

export function validateUnitLesson(lesson: UnitLesson): void {
  const { kp, title, sections, visual, guided_predictions, quick_card_bullets, zero_typing_check: check } = lesson;
  if (!/^(?:KP-\d{2}-\d{3}|OS408-[A-Z]{2}-KP-\d{2})$/.test(kp) || !nonempty(title))
    throw new Error("Invalid lesson identity");
  if (!Array.isArray(sections) || sections.length < 3 || sections.length > 4 || !uniqueIds(sections) ||
      sections.some(s => !nonempty(s.label) || !nonempty(s.heading) || !Array.isArray(s.paragraphs) ||
        !s.paragraphs.length || !s.paragraphs.every(nonempty) || (s.takeaway !== undefined && !nonempty(s.takeaway))))
    throw new Error(`${kp}: invalid sections`);

  if (!visual && !A2_KP_IDS.has(kp)) throw new Error(`${kp}: missing visual`);
  if (visual) {
    const frames = visual.kind === "stepper" ? visual.steps : visual.kind === "compare" ? visual.actions : undefined;
    if (!sections.some(s => s.id === visual.section_id) || !nonempty(visual.caption) ||
        !Array.isArray(frames) || !frames.length) throw new Error(`${kp}: invalid visual`);
    for (const frame of frames) {
      const boxes = visual.kind === "stepper" && "boxes" in frame ? frame.boxes :
        visual.kind === "compare" && "items" in frame ? frame.items : undefined;
      if (!nonempty(frame.label) || !nonempty(frame.status) || !Array.isArray(boxes) || !boxes.length ||
          boxes.some(box => !nonempty(box.title) || !nonempty(box.value) || typeof box.active !== "boolean"))
        throw new Error(`${kp}: invalid visual frame`);
    }
  }
  if (!Array.isArray(guided_predictions) || !uniqueIds(guided_predictions))
    throw new Error(`${kp}: invalid guided predictions`);
  for (const { id, prompt, demo, options, feedback_by_option } of guided_predictions) {
    if (!nonempty(prompt) || !Array.isArray(options) || options.length < 2 || !uniqueIds(options) ||
        options.some(o => !nonempty(o.label) || !nonempty(feedback_by_option?.[o.id])))
      throw new Error(`${kp}: invalid prediction ${id}`);
    let correct: string;
    if (demo.engine === "process-states") correct = stateResult(demo.input)[0].slice("state_".length);
    else if (demo.engine === "process-thread" || demo.engine === "predict-choice") {
      if (demo.engine === "process-thread") changedCells(demo.input);
      correct = demo.correct_option_id;
    } else throw new Error(`${kp}: unknown prediction engine`);
    if (!options.some(o => o.id === correct)) throw new Error(`${kp}: missing correct option for ${id}`);
  }
  if (!Array.isArray(quick_card_bullets) || !quick_card_bullets.length || !quick_card_bullets.every(nonempty))
    throw new Error(`${kp}: invalid quick card`);
  if (check.kp !== kp || check.lessonTitle !== title || !uniqueIds(check.scenarios))
    throw new Error(`${kp}: invalid lesson check`);
  validateCheck(check);
}
