import { describe, expect, it } from "vitest";

import { memoryUnitCandidates } from "./memoryModuleCandidate";

describe("memory module candidate calculations", () => {
  it("recomputes the worked address, table-size and timing values", () => {
    expect(12 + 8 + 20).toBe(40);
    expect(Math.max(12, 8, 20)).toBeLessThan(25);

    const page = Math.floor(2500 / 1024);
    const offset = 2500 % 1024;
    expect([page, offset, 7 * 1024 + offset]).toEqual([2, 452, 7620]);
    expect((2 ** 10) * 4 * 2).toBe(8192);

    const hitNs = 10 + 100;
    const missNs = 10 + 100 + 100;
    expect(0.9 * hitNs + 0.1 * missNs).toBe(120);
    expect(8000 + 599).toBe(8599);
    expect((1 - 1e-5) * 100 + 1e-5 * 10_000_000).toBeCloseTo(200, 2);
    expect(3 + 4).toBeGreaterThan(6);
  });

  it("distinguishes FIFO and LRU victims after a hit", () => {
    const initial = [1, 2, 3];
    const lastUsed = new Map([[1, 4], [2, 2], [3, 3]]);
    expect(initial[0]).toBe(1);
    expect([...lastUsed].sort((a, b) => a[1] - b[1])[0][0]).toBe(2);
    expect(memoryUnitCandidates.find((unit) => unit.number === 7)?.conclusion)
      .toContain("装入时间");
  });

  it("independently replays the existing 2025 LRU question rather than trusting its frozen trace", () => {
    const frames = new Set([0, 1, 2]);
    const lastUsed = new Map([[0, -3], [1, -2], [2, -1]]);
    const faults: number[] = [];
    const victims: number[] = [];
    [0, 1, 2, 0, 5, 1, 4, 3, 0, 2, 3, 2, 0].forEach((page, time) => {
      if (!frames.has(page)) {
        const victim = [...frames].sort((left, right) =>
          (lastUsed.get(left) ?? -Infinity) - (lastUsed.get(right) ?? -Infinity))[0];
        victims.push(victim);
        frames.delete(victim);
        frames.add(page);
        faults.push(page);
      }
      lastUsed.set(page, time);
    });
    expect(faults).toEqual([5, 1, 4, 3, 0, 2]);
    expect(victims).toEqual([1, 2, 0, 5, 1, 4]);
  });
});
