import { describe, expect, it } from "vitest";
import {
  THREAD_IDS, applyProcessThreadAction, createInitialProcessThreadState, guidedPredictionAction,
  isValidProcessThreadState, resetProcessThreadState, selectThread
} from "./processThreadEngine";

describe("process/thread transitions", () => {
  it("shares untouched branches and changes only one counter per action", () => {
    let state = createInitialProcessThreadState();
    for (const id of THREAD_IDS) {
      const selected = selectThread(state, id);
      expect(selected).toEqual({ ...state, selected: id });
      expect(selected.processes).toBe(state.processes);
      state = selected;
      for (const action of ["run", "stack", "write", "run"] as const) {
        const before = structuredClone(state);
        const next = applyProcessThreadAction(state, action);
        const owner = id === "P1" || id === "P2" ? "P" : "Q";
        const other = owner === "P" ? "Q" : "P";
        expect(next.processes[other]).toBe(state.processes[other]);
        const expected = structuredClone(before);
        expected.step++;
        const thread = id === "P1" || id === "P2" ? expected.processes.P.threads[id] : expected.processes.Q.threads[id];
        if (action === "write") expected.processes[owner].shared++;
        else thread[action === "run" ? "pc" : "stack"]++;
        for (const [key, value] of Object.entries(state.processes[owner].threads)) {
          if (key !== id || action === "write") expect(Reflect.get(next.processes[owner].threads, key)).toBe(value);
        }
        expect(state).toEqual(before);
        expect(next).toEqual(expected);
        expect(isValidProcessThreadState(next)).toBe(true);
        state = next;
      }
    }
    expect(state.step).toBe(16);
    expect(isValidProcessThreadState({ ...state, step: 17 })).toBe(false);
    const reset = resetProcessThreadState();
    expect(reset).toEqual(createInitialProcessThreadState());
    expect(reset.processes.P.threads.P1).not.toBe(resetProcessThreadState().processes.P.threads.P1);
    expect(reset.step).toBe(0);
    expect(reset.selected).toBe("P1");
  });

  it("maps the three reviewed predictions in order", () => {
    expect(["pred_shared_boundary", "pred_pc_independence", "pred_stack_ownership"].map(guidedPredictionAction))
      .toEqual(["write", "run", "stack"]);
    expect(() => guidedPredictionAction("unknown")).toThrow();
  });
});
