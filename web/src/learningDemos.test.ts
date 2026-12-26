import { describe, expect, it } from "vitest";
import { schedule, processTransition, translateAddress } from "./learningDemos";

describe("original demonstration reference cases", () => {
  it("separates I/O completion from CPU dispatch", () => {
    expect(processTransition("running", "slice_end", true)).toBe("ready");
    expect(processTransition("running", "wait_io", true)).toBe("blocked");
    expect(processTransition("blocked", "io_complete", true)).toBe("ready");
    expect(processTransition("ready", "dispatch", false)).toBe("ready");
    expect(processTransition("ready", "dispatch", true)).toBe("running");
  });
  it("matches independently hand-computed SJF and SRTF traces", () => {
    const jobs = [{ id: "A", arrival: 0, duration: 7 }, { id: "B", arrival: 2, duration: 4 }, { id: "C", arrival: 4, duration: 1 }];
    expect(schedule(jobs, false)).toEqual([{ id: "A", start: 0, end: 7 }, { id: "C", start: 7, end: 8 }, { id: "B", start: 8, end: 12 }]);
    expect(schedule(jobs, true)).toEqual([{ id: "A", start: 0, end: 2 }, { id: "B", start: 2, end: 4 }, { id: "C", start: 4, end: 5 }, { id: "B", start: 5, end: 7 }, { id: "A", start: 7, end: 12 }]);
    const other = [{ id: "A", arrival: 0, duration: 4 }, { id: "B", arrival: 1, duration: 1 }, { id: "C", arrival: 2, duration: 2 }];
    expect(schedule(other, true)).toEqual([{ id: "A", start: 0, end: 1 }, { id: "B", start: 1, end: 2 }, { id: "C", start: 2, end: 4 }, { id: "A", start: 4, end: 7 }]);
    expect(schedule([{ id: "A", arrival: 0, duration: 3 }, { id: "B", arrival: 0, duration: 1 }, { id: "C", arrival: 3, duration: 2 }], false)).toEqual([{ id: "B", start: 0, end: 1 }, { id: "A", start: 1, end: 4 }, { id: "C", start: 4, end: 6 }]);
  });
  it("keeps the current task on equal remaining time and skips idle gaps", () => {
    expect(schedule([{ id: "A", arrival: 0, duration: 3 }, { id: "B", arrival: 1, duration: 2 }], true)).toEqual([{ id: "A", start: 0, end: 3 }, { id: "B", start: 3, end: 5 }]);
    expect(schedule([{ id: "A", arrival: 5, duration: 1 }, { id: "B", arrival: 9, duration: 2 }], false)).toEqual([{ id: "A", start: 5, end: 6 }, { id: "B", start: 9, end: 11 }]);
  });
  it("checks paging arithmetic, boundaries, and absence", () => {
    expect(translateAddress(2500, 1024, 5, true)).toEqual({ page: 2, offset: 452, physical: 5572 });
    expect(translateAddress(8208, 4096, 7, true)).toEqual({ page: 2, offset: 16, physical: 28688 });
    expect(translateAddress(4000, 1024, 8, false)).toEqual({ page: 3, offset: 928, physical: null });
    expect(translateAddress(1024, 1024, 0, true)).toEqual({ page: 1, offset: 0, physical: 0 });
    expect(translateAddress(1537, 512, 9, true).physical).toBe(4609);
    expect(() => translateAddress(-1, 512, 9, true)).toThrow();
  });
});
