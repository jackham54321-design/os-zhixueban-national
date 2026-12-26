import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { JSDOM } from "jsdom";
import { afterEach, describe, expect, it } from "vitest";
import { DISK_SCENE_CONTROL, DISK_SCENE_STATE, parseDiskSceneState } from "./diskSceneBridge";

const windows = [];
afterEach(() => { for (const dom of windows) dom.window.close(); windows.length = 0; });
function lesson(name) {
  const messages = [];
  const parent = { postMessage: message => messages.push(message) };
  const html = readFileSync(resolve("src/assets/lesson-demos/per-lesson", name), "utf8");
  const dom = new JSDOM(html, { runScripts: "dangerously", pretendToBeVisual: true,
    beforeParse(window) {
      Object.defineProperty(window, "parent", { configurable: true, value: parent });
      window.matchMedia = () => ({ matches: false, addEventListener() {}, removeEventListener() {} });
      window.ResizeObserver = class { observe() {} disconnect() {} };
    } });
  windows.push(dom);
  const control = (action, source = parent, topic = "disk-rotation") => {
    dom.window.dispatchEvent(new dom.window.MessageEvent("message", {
      source, data: { type: DISK_SCENE_CONTROL, topic, action },
    }));
  };
  const latest = () => messages.filter(m => m.type === DISK_SCENE_STATE).at(-1);
  const click = selector => dom.window.document.querySelector(selector).click();
  return { dom, control, latest, click, messages };
}

describe("3D reads the actual original lesson state", () => {
  it("keeps seek controls behind the original gate and shares all four actual school routes", async () => {
    const page = lesson("final-disk-seek-guided-r1.html");
    const control = (action, source) => page.control(action, source, "disk-seek");
    expect(page.latest()).toMatchObject({ topic: "disk-seek", position: 0, visible: false });
    control("next"); expect(page.latest().position).toBe(0);
    page.click("[data-answer]"); page.click("#q-submit"); page.click("#q-show-steps");
    await Promise.resolve();
    expect(page.latest().visible).toBe(true);
    control("next", {}); expect(page.latest().position).toBe(0);
    control("next"); expect(page.latest()).toMatchObject({ position: 1, distance: 26 });
    control("previous"); expect(page.latest().position).toBe(0);
    for (const [algorithm, first, distance] of [["fcfs",98,710],["sstf",65,382],["scan",82,354],["cscan",82,405]]) {
      control(algorithm);
      expect(page.latest().path[1]).toBe(first);
      control("finish");
      expect(page.latest()).toMatchObject({ position: 8, distance });
      expect(parseDiskSceneState(page.latest(), "disk-seek")).not.toBeNull();
    }
    control("reset"); expect(page.latest().position).toBe(0);
    page.click("#q-retry"); await Promise.resolve();
    expect(page.latest().visible).toBe(false);
    control("next"); expect(page.latest().position).toBe(0);
  });
  it("does not bypass the original judgement gate or accept controls from another window", async () => {
    const page = lesson("final-disk-rotation-guided-r1.html");
    expect(page.latest()).toMatchObject({ cursor: 0, end: 66, visible: false });
    page.control("next"); expect(page.latest().cursor).toBe(0);
    page.control("optimized", {}, "disk-rotation"); expect(page.latest().layout).toBe("original");
    page.click("[data-answer]"); page.click("#q-submit"); page.click("#q-show-steps");
    await Promise.resolve();
    expect(page.latest().visible).toBe(true);
    page.control(["next"]); expect(page.latest().cursor).toBe(0);
    page.control("next", {}, "disk-rotation"); expect(page.latest().cursor).toBe(0);
    page.control("next");
    expect(page.latest()).toMatchObject({ cursor: 1, sectorUnder: 2, phase: "process", record: "A" });
    page.control("next"); page.control("next");
    expect(page.latest()).toMatchObject({ cursor: 3, sectorUnder: 4, phase: "wait", record: "B" });
    expect(parseDiskSceneState(page.latest(), "disk-rotation")).not.toBeNull();
    page.click("#q-retry"); await Promise.resolve();
    expect(page.latest().visible).toBe(false);
    page.control("next"); expect(page.latest().cursor).toBe(0);
  });
  it("shares the same optimized arrangement and final time as the original calculation", () => {
    const page = lesson("final-disk-rotation-guided-r1.html");
    page.click("[data-answer]"); page.click("#q-submit"); page.click("#q-show-steps");
    page.control("optimized");
    expect(page.latest()).toMatchObject({ end: 24, layout: "optimized", cursor: 0 });
    for (let i = 0; i < 3; i++) page.control("next");
    expect(page.latest()).toMatchObject({ cursor: 3, phase: "read", record: "B" });
    for (let i = 3; i < 24; i++) page.control("next");
    expect(page.latest()).toMatchObject({ cursor: 24, phase: "idle", record: null });
    expect(parseDiskSceneState(page.latest(), "disk-rotation")).not.toBeNull();
    expect(page.dom.window.document.getElementById("result")?.textContent).toContain("24ms");
    page.control("next"); expect(page.latest().cursor).toBe(24);
  });
  it("reads the capacity lesson surface selector without exporting a student's answers or derived results", () => {
    const page = lesson("school-file-bitmap-guided-r1.html");
    expect(page.latest()).toMatchObject({ topic: "file-bitmap", surfaces: 10, tracksPerSurface: 100, sectorsPerTrack: 16 });
    const select = page.dom.window.document.getElementById("surfaces");
    select.value = "8"; select.dispatchEvent(new page.dom.window.Event("change"));
    expect(page.latest().surfaces).toBe(8);
    expect(parseDiskSceneState(page.latest(), "file-bitmap")).not.toBeNull();
    expect(Object.keys(page.latest()).sort()).toEqual([
      "sectorBytes", "sectorsPerTrack", "surfaces", "topic", "tracksPerSurface", "type", "visible",
    ]);
  });
});
