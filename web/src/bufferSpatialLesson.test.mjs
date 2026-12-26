import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { JSDOM } from "jsdom";
import { afterEach, describe, expect, it, vi } from "vitest";

const html = readFileSync(resolve("src/assets/lesson-demos/per-lesson/school-final-buffering-basics-guided-r1.html"), "utf8");
const windows = [];
afterEach(() => { for (const dom of windows.splice(0)) dom.window.close(); });

function lesson({ brokenAnimation = false } = {}) {
  const parent = { postMessage() {} };
  const animations = [];
  let intersection, motionChanged, reduced = false, hidden = false;
  const dom = new JSDOM(html, {
    runScripts: "dangerously", pretendToBeVisual: true,
    beforeParse(window) {
      Object.defineProperty(window, "parent", { value: parent });
      Object.defineProperty(window.document, "hidden", { get: () => hidden });
      window.matchMedia = () => ({ get matches() { return reduced; }, addEventListener(_, fn) { motionChanged = fn; } });
      window.IntersectionObserver = class { constructor(fn) { intersection = fn; } observe() {} };
      window.Element.prototype.animate = function (keyframes, timing) {
        if (brokenAnimation) throw new Error("Unsupported animation");
        const animation = { node: this, keyframes, timing, cancel: vi.fn(), onfinish: null };
        animations.push(animation);
        return animation;
      };
    },
  });
  windows.push(dom);
  const win = dom.window, doc = win.document, get = selector => doc.querySelector(selector);
  const click = selector => get(selector).click();
  const state = () => JSON.parse(get("#demo").dataset.state);
  const units = () => [...doc.querySelectorAll("#slots [data-unit]")].map(cell => Number(cell.dataset.unit));
  const view = visible => intersection([{ isIntersecting: visible }]);
  const reveal = () => { click("[data-answer]"); click("#q-submit"); click("#q-show-steps"); view(true); };
  const verify = () => {
    const snapshot = state();
    expect(units()).toEqual(snapshot.queue);
    expect(snapshot.produced).toBe(snapshot.consumed + snapshot.queue.length);
    expect(get("#occupancy").textContent).toBe(snapshot.queue.length + "/" + snapshot.capacity);
    expect(get("#slots").children).toHaveLength(snapshot.capacity);
    expect(get("[data-front]")?.dataset.unit).toBe(snapshot.queue.length ? String(snapshot.queue[0]) : undefined);
    expect(get("#send-wire").classList.contains("blocked")).toBe(snapshot.queue.length === snapshot.capacity || snapshot.produced === 6);
    expect(get("#consume-wire").classList.contains("blocked")).toBe(snapshot.queue.length === 0);
    return snapshot;
  };
  return { get, click, state, units, view, reveal, verify, animations,
    host(enabled) { win.dispatchEvent(new win.MessageEvent("message", { source: parent, data: { type: "os-course-motion", enabled } })); },
    os(value) { reduced = value; motionChanged(); },
    tab(value) { hidden = value; doc.dispatchEvent(new win.Event("visibilitychange")); },
  };
}

describe("original buffer exercise queue and transfer cues", () => {
  it("shows the actual FIFO, pulses accepted operations only, and frees exactly one position per consume", () => {
    const p = lesson(), flow = p.get("#buffer-flow");
    expect(flow.closest("[hidden]").id).toBe("model-panel");
    p.reveal(); expect(flow.closest("[hidden]")).toBeNull();
    expect(p.verify()).toMatchObject({ queue: [], step: 0, waiting: null });
    p.click("#consume");
    expect(p.verify()).toMatchObject({ waiting: "empty", step: 0 });
    expect(p.get("#consume-wire").classList.contains("blocked")).toBe(true);
    expect(p.animations).toHaveLength(0);
    p.click("#send");
    expect(p.verify().queue).toEqual([1, 2]);
    expect(flow.dataset.transfer).toBe("send");
    expect([...p.get("#slots").querySelectorAll('[data-change="arrived"]')].map(cell => +cell.dataset.unit)).toEqual([1, 2]);
    const first = [...p.animations]; p.click("#send");
    expect(first.every(animation => animation.cancel.mock.calls.length === 1)).toBe(true);
    expect(p.verify().queue).toEqual([1, 2, 3, 4]);
    const fullCount = p.animations.length; p.click("#send");
    expect(p.verify()).toMatchObject({ waiting: "full", produced: 4, consumed: 0, step: 2 });
    expect(p.get("#send-wire").classList.contains("blocked")).toBe(true);
    expect(p.animations).toHaveLength(fullCount);
    expect(flow.dataset.transfer).toBeUndefined();
    expect(p.get("#slots [data-change]")).toBeNull();
    p.click("#consume");
    expect(p.verify().queue).toEqual([2, 3, 4]);
    expect(p.get('[data-change="vacated"]').textContent).toBe("空");
    expect(flow.dataset.transfer).toBe("consume");
    const latestPulse = p.animations[fullCount];
    expect(latestPulse.timing.duration).toBeLessThan(600);
    latestPulse.onfinish();
    expect(flow.dataset.transfer).toBeUndefined();
    p.click("#send"); expect(p.verify().queue).toEqual([2, 3, 4, 5]);
    p.click("#consume"); p.click("#send"); expect(p.verify().queue).toEqual([3, 4, 5, 6]);
    for (let n = 3; n <= 6; n++) {
      p.click("#consume");
      expect(p.verify().consumed).toBe(n);
    }
    expect(p.state()).toMatchObject({ completed: true, produced: 6, consumed: 6, queue: [] });
  });

  it("resets old effects and data in both directions, and gives an unbuffered handoff exactly one pending unit", () => {
    const p = lesson(), flow = p.get("#buffer-flow");
    p.reveal(); p.click("#send"); p.click('[data-mode="unbuffered"]');
    expect(p.verify()).toMatchObject({ produced: 0, consumed: 0, capacity: 1, queue: [] });
    expect(flow.dataset.transfer).toBeUndefined();
    for (let unit = 1; unit <= 6; unit++) {
      p.click("#send"); expect(p.verify().queue).toEqual([unit]);
      if (unit < 6) {
        const count = p.animations.length;
        p.click("#send");
        expect(p.animations).toHaveLength(count);
        expect(p.verify()).toMatchObject({ waiting: "full", produced: unit, consumed: unit - 1 });
      }
      p.click("#consume"); expect(p.verify().queue).toEqual([]);
    }
    expect(p.state().completed).toBe(true);
    p.click("#reset");
    expect(p.verify()).toMatchObject({ mode: "unbuffered", step: 0, queue: [], events: [] });
    expect(p.get("#slots [data-change]")).toBeNull();
    p.click("#send"); p.click('[data-mode="buffered"]');
    expect(p.verify()).toMatchObject({ mode: "buffered", capacity: 4, step: 0, queue: [] });
    expect(p.animations.every(animation => animation.cancel.mock.calls.length === 1)).toBe(true);
  });

  it("cancels on motion or visibility changes and resumes from current state without replay", async () => {
    const p = lesson(), flow = p.get("#buffer-flow");
    p.reveal(); p.click("#send"); expect(flow.dataset.transfer).toBe("send");
    p.host(false); await Promise.resolve();
    expect(flow.dataset.transfer).toBeUndefined();
    const first = p.animations.length;
    p.click("#consume"); expect(p.animations).toHaveLength(first);
    p.host(true); p.os(true); await Promise.resolve();
    p.click("#send"); expect(p.animations).toHaveLength(first);
    p.os(false); await Promise.resolve();
    p.click("#consume"); expect(flow.dataset.transfer).toBe("consume");
    p.view(false); expect(flow.dataset.transfer).toBeUndefined();
    const count = p.animations.length;
    p.click("#send"); expect(p.animations).toHaveLength(count);
    p.view(true); expect(flow.dataset.transfer).toBeUndefined();
    p.click("#consume"); expect(flow.dataset.transfer).toBe("consume");
    p.tab(true); expect(flow.dataset.transfer).toBeUndefined();
    p.tab(false); expect(flow.dataset.transfer).toBeUndefined();
    p.click("#q-retry"); expect(p.verify()).toMatchObject({ queue: [], step: 0, events: [] });
    const broken = lesson({ brokenAnimation: true });
    broken.reveal(); broken.click("#send");
    expect(broken.verify().queue).toEqual([1, 2]);
    expect(broken.get("#buffer-flow").dataset.transfer).toBeUndefined();
  });
});
