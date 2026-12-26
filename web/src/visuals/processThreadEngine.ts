import { COURSE_ASSET_STATE, parseCourseAssetState, type ProcessThreadAssetState, type ThreadId } from "../courseAssetBridge";

export const THREAD_IDS: readonly ThreadId[] = ["P1", "P2", "Q1", "Q2"];
export type ProcessThreadAction = "write" | "run" | "stack";

export function createInitialProcessThreadState(): ProcessThreadAssetState {
  return {
    topic: "process-thread", visible: true, step: 0, selected: "P1",
    processes: {
      P: { shared: 0, threads: { P1: { pc: 0, stack: 0 }, P2: { pc: 0, stack: 0 } } },
      Q: { shared: 0, threads: { Q1: { pc: 0, stack: 0 }, Q2: { pc: 0, stack: 0 } } }
    }
  };
}

export function resetProcessThreadState(): ProcessThreadAssetState {
  return createInitialProcessThreadState();
}

export function selectThread(state: ProcessThreadAssetState, thread: ThreadId): ProcessThreadAssetState {
  return { ...state, selected: thread };
}

function increment(state: ProcessThreadAssetState, field: "pc" | "stack" | "shared"): ProcessThreadAssetState {
  const { selected, processes } = state;
  const owner = selected === "P1" || selected === "P2" ? "P" : "Q";
  const process = processes[owner];
  const thread = selected === "P1" || selected === "P2"
    ? processes.P.threads[selected] : processes.Q.threads[selected];
  const updated = field === "shared"
    ? { ...process, shared: process.shared + 1 }
    : { ...process, threads: { ...process.threads, [selected]: { ...thread, [field]: thread[field] + 1 } } };
  return { ...state, step: state.step + 1, processes: { ...processes, [owner]: updated } };
}

export const stepExecution = (state: ProcessThreadAssetState) => increment(state, "pc");
export const writeSharedData = (state: ProcessThreadAssetState) => increment(state, "shared");
export const pushLocalStack = (state: ProcessThreadAssetState) => increment(state, "stack");

export function isValidProcessThreadState(state: ProcessThreadAssetState): boolean {
  // The bridge checks the sum of all ten counters as well as integer bounds.
  return parseCourseAssetState({ ...state, type: COURSE_ASSET_STATE }, "process-thread") !== null;
}

export function applyProcessThreadAction(state: ProcessThreadAssetState, action: ProcessThreadAction): ProcessThreadAssetState {
  return { write: writeSharedData, run: stepExecution, stack: pushLocalStack }[action](state);
}

export function guidedPredictionAction(predictionId: string): ProcessThreadAction {
  switch (predictionId) {
    case "pred_shared_boundary": return "write";
    case "pred_pc_independence": return "run";
    case "pred_stack_ownership": return "stack";
    default: throw new RangeError("Unknown prediction");
  }
}
