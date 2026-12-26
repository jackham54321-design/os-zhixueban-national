import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { JSDOM } from "jsdom";
import { afterEach, describe, expect, it } from "vitest";

const html = readFileSync(resolve("src/assets/lesson-demos/per-lesson/school-final-address-homework-guided-r1.html"), "utf8");
const opened = [];
afterEach(() => { for (const dom of opened.splice(0)) dom.window.close(); });

function openLesson(reduced = false) {
  const parent = { postMessage() {} };
  const dom = new JSDOM(html, {
    runScripts: "dangerously", pretendToBeVisual: true,
    beforeParse(window) {
      Object.defineProperty(window, "parent", { configurable: true, value: parent });
      window.matchMedia = () => ({ matches: reduced, addEventListener() {} });
    },
  });
  opened.push(dom);
  const doc = dom.window.document;
  const get = selector => doc.querySelector(selector);
  const click = selector => get(selector).click();
  const state = () => JSON.parse(get("#demo").dataset.state);
  const reveal = () => { click("[data-answer]"); click("#q-submit"); click("#q-show-steps"); };
  const motion = enabled => dom.window.dispatchEvent(new dom.window.MessageEvent("message", {
    source: parent, data: { type: "os-course-motion", enabled },
  }));
  return { get, click, state, reveal, motion };
}

describe("paging spatial diagram follows the original guided problem", () => {
  it("preserves the judgment gate and reveals the original mapping and identical, linearly scaled offsets step by step", () => {
    const { get, click, state, reveal } = openLesson();
    const figure = get("#paging-spatial");
    expect(figure.closest("[hidden]").id).toBe("model-panel");
    click("#q-show-steps");
    expect(figure.closest("[hidden]").id).toBe("model-panel");
    reveal();
    expect(figure.closest("[hidden]")).toBeNull();
    expect(figure.querySelectorAll("[data-logic-page]")).toHaveLength(4);
    expect(figure.querySelectorAll("[data-physical-frame]")).toHaveLength(16);
    expect([...figure.querySelectorAll("[data-map-page]")].map(node => Number(node.dataset.mapFrame))).toEqual(state().pageTable);
    const logical = get('[data-offset-for="logical"]'), physical = get('[data-offset-for="physical"]');
    expect(logical.hasAttribute("hidden")).toBe(true);
    expect(physical.hasAttribute("hidden")).toBe(true);
    click("#next");
    expect(state().step).toBe(1);
    expect(logical.hasAttribute("hidden")).toBe(true);
    click("#next");
    expect(get('[data-logic-page="1"]').classList.contains("active")).toBe(true);
    expect(logical.hasAttribute("hidden")).toBe(false);
    expect(physical.hasAttribute("hidden")).toBe(true);
    expect(figure.textContent).not.toContain("16434");
    click("#next");
    expect(get('[data-physical-frame="4"]').classList.contains("active")).toBe(true);
    expect(get('[data-map-page="1"]').classList.contains("active")).toBe(true);
    for (const [marker, cell] of [[logical, '[data-logic-page="1"]'], [physical, '[data-physical-frame="4"]']]) {
      const face = get(cell + " rect");
      const x = Number(marker.querySelector("line").getAttribute("x1"));
      const fraction = (x - Number(face.getAttribute("x"))) / Number(face.getAttribute("width"));
      expect(fraction).toBeCloseTo(50 / 4096, 10);
      expect(marker.hasAttribute("hidden")).toBe(false);
      expect(marker.textContent).toBe("50B");
    }
    expect(get("#paging-spatial-result").hidden).toBe(true);
    expect(figure.textContent).not.toContain("16434");
    click("#next");
    expect(get("#paging-spatial-result").textContent).toBe("逻辑地址 4146 B → 物理地址 16434 B");
    expect(get("#physicalAddress").textContent).toBe("16434 B");
    click("#back");
    expect(get("#paging-spatial-result").textContent).toBe("");
    click("#reset");
    expect(get("#paging-wires .active")).toBeNull();
    expect(logical.hasAttribute("hidden")).toBe(true);
    expect(state().result).toBeNull();
  });

  it("reuses complete, reset, topic and quiz changes, including host and OS motion preferences", () => {
    const { get, click, reveal, state, motion } = openLesson();
    reveal(); motion(false); click("#complete");
    expect(get("html").classList.contains("no-motion")).toBe(true);
    expect(state()).toMatchObject({ mode: "paging", step: 4, result: 16434, motionEnabled: false });
    click('[data-mode="segment"]');
    expect(get("#paging-spatial").closest("[hidden]").id).toBe("pagingPart");
    expect(get("#paging-spatial-result").hidden).toBe(true);
    click('#model-panel [data-case="1"]'); click("#complete");
    expect(state()).toMatchObject({ mode: "segment", result: null, error: "offset_out_of_bounds" });
    click('[data-mode="paging"]');
    expect(state()).toMatchObject({ mode: "paging", step: 0, result: null });
    click("#complete"); click("#q-retry");
    expect(get("#paging-spatial").closest("[hidden]").id).toBe("model-panel");
    expect(get("#paging-spatial-result").textContent).toBe("");
    const reduced = openLesson(true);
    reduced.motion(true); reduced.reveal(); reduced.click("#complete");
    expect(reduced.get("html").classList.contains("no-motion")).toBe(true);
    expect(reduced.state()).toMatchObject({ result: 16434, motionEnabled: false });
  });
});
