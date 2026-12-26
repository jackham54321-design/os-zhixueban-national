import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { JSDOM } from "jsdom";
import { describe, expect, it } from "vitest";

const html = readFileSync(resolve("src/assets/lesson-demos/per-lesson/school-final-partition-homework-guided-r1.html"), "utf8");

describe("original partition exercise address geometry", () => {
  it("keeps all seven operations aligned to a fixed 512 KB scale and highlights only the changed interval", () => {
    const dom = new JSDOM(html, {
      runScripts: "dangerously", pretendToBeVisual: true,
      beforeParse(window) { window.matchMedia = () => ({ matches: false, addEventListener() {} }); },
    });
    try {
      const doc = dom.window.document;
      const click = selector => doc.querySelector(selector).click();
      const model = () => JSON.parse(doc.querySelector("#demo").dataset.state);
      const chart = doc.querySelector("#memoryStrip");
      expect(chart.closest("[hidden]").id).toBe("model-panel");
      click("[data-answer]"); click("#q-submit"); click("#q-show-steps");
      expect(chart.closest("[hidden]")).toBeNull();
      const totals = [386, 306, 250, 130, 210, 330, 174, 94];
      const changed = [null, [432, 512], [376, 432], [256, 376], [432, 512], [256, 376], [220, 376], [432, 512]];
      const numbers = (node, start, end) => [Number(node.dataset[start]), Number(node.dataset[end])];
      let fixedJ2;
      for (let step = 0; step <= 7; step++) {
        if (step) click("#next");
        const state = model();
        const blocks = [...chart.querySelectorAll(".partition-block")];
        const segments = blocks.map(node => [node.dataset.kind, ...numbers(node, "start", "end")]);
        expect(segments).toEqual([...state.segments].reverse());
        expect(state.freeKB).toBe(totals[step]);
        const faces = blocks.map(node => node.querySelector(".block-face"));
        const top = Number(faces[0].getAttribute("y"));
        const height = faces.reduce((sum, face) => sum + Number(face.getAttribute("height")), 0);
        expect(height).toBeCloseTo(230);
        segments.forEach(([, start, end], i) => {
          expect(Number(faces[i].getAttribute("height")) / height).toBeCloseTo((end - start) / 512, 10);
          expect((Number(faces[i].getAttribute("y")) - top) / height).toBeCloseTo((512 - end) / 512, 10);
          if (i) expect(end).toBe(segments[i - 1][1]);
        });
        if (step >= 2) {
          const j2 = chart.querySelector('[data-kind="J2"] .block-face');
          expect(numbers(j2.parentNode, "start", "end")).toEqual([376, 432]);
          const location = [j2.getAttribute("y"), j2.getAttribute("height")];
          if (!fixedJ2) fixedJ2 = location;
          expect(location).toEqual(fixedJ2);
        }
        const marker = chart.querySelector(".change-bracket");
        expect(marker ? numbers(marker, "start", "end") : null).toEqual(changed[step]);
        if (step === 5) {
          expect(segments.slice(0, 3)).toEqual([["free", 432, 512], ["J2", 376, 432], ["free", 126, 376]]);
          expect([...chart.querySelectorAll(".joined-boundary")].map(line => Number(line.dataset.oldAddress))).toEqual([256]);
        }
        if (step === 6) {
          expect(segments).toContainEqual(["J4", 220, 376]);
          expect(numbers(chart.querySelector(".skipped"), "start", "end")).toEqual([432, 512]);
          expect(chart.querySelector(".skip-reason").textContent).toBe("80 < 156 KB");
          expect(chart.querySelector(".joined-boundary")).toBeNull();
        }
      }
      click("#back"); expect(model().step).toBe(6);
      click("#finish"); expect(model().free).toEqual([[126, 220]]);
      click("#motion-toggle"); expect(model().motionEnabled).toBe(false);
      click("#reset"); expect(chart.querySelector(".change-bracket")).toBeNull();
      click("#q-retry"); expect(chart.closest("[hidden]").id).toBe("model-panel");
    } finally { dom.window.close(); }
  });
});
