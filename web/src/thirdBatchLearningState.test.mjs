import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { JSDOM } from "jsdom";
import { afterEach, describe, expect, it } from "vitest";

const opened = [];
afterEach(() => opened.splice(0).forEach(dom => dom.window.close()));
function lesson(name) {
  const dom = new JSDOM(readFileSync(resolve("src/assets/lesson-demos/per-lesson", name), "utf8"), {
    runScripts: "dangerously", pretendToBeVisual: true,
    beforeParse(window) {
      window.matchMedia = () => ({ matches: false, addEventListener() {}, addListener() {} });
      window.ResizeObserver = class { observe() {} disconnect() {} };
    },
  });
  opened.push(dom);
  const get = selector => dom.window.document.querySelector(selector);
  const click = selector => get(selector).click();
  const state = () => JSON.parse(get("#demo").dataset.state);
  const reveal = () => { click("[data-answer]"); click("#q-submit"); click("#q-show-steps"); };
  return { get, click, state, reveal };
}

describe("third-batch pictures preserve the original learning state", () => {
  it("retains exact high-address allocation and coalescing for all seven school events", () => {
    const page = lesson("school-final-partition-homework-guided-r1.html");
    const expected = [
      [["OS",0,126],["free",126,512]],
      [["OS",0,126],["free",126,432],["J1",432,512]],
      [["OS",0,126],["free",126,376],["J2",376,432],["J1",432,512]],
      [["OS",0,126],["free",126,256],["J3",256,376],["J2",376,432],["J1",432,512]],
      [["OS",0,126],["free",126,256],["J3",256,376],["J2",376,432],["free",432,512]],
      [["OS",0,126],["free",126,376],["J2",376,432],["free",432,512]],
      [["OS",0,126],["free",126,220],["J4",220,376],["J2",376,432],["free",432,512]],
      [["OS",0,126],["free",126,220],["J4",220,376],["J2",376,432],["J5",432,512]],
    ];
    expect(page.get("#memoryStrip").closest("[hidden]").id).toBe("model-panel");
    page.reveal();
    for (let step=0; step<expected.length; step++) {
      expect(page.state().segments).toEqual(expected[step]);
      expect(page.state().step).toBe(step);
      if (step<7) page.click("#next");
    }
    expect(page.state()).toMatchObject({ complete: true, freeKB: 94, totalKB: 512 });
    page.click("#back"); expect(page.state().segments).toEqual(expected[6]);
    page.click("#reset"); expect(page.state().segments).toEqual(expected[0]);
    page.click("#finish"); expect(page.state().segments).toEqual(expected[7]);
    page.click("#q-retry");
    expect(page.get("#memoryStrip").closest("[hidden]").id).toBe("model-panel");
    expect(page.state().step).toBe(0);
  });

  it("does not turn full/empty attempts into transfers and preserves one-unit handshaking", () => {
    const page = lesson("school-final-buffering-basics-guided-r1.html");
    page.reveal(); page.click("#consume");
    expect(page.state()).toMatchObject({ produced:0, consumed:0, queue:[], step:0, waiting:"empty" });
    page.click("#send"); page.click("#send"); page.click("#send");
    expect(page.state()).toMatchObject({ produced:4, consumed:0, queue:[1,2,3,4], step:2, waiting:"full" });
    page.click("#consume"); page.click("#send");
    expect(page.state()).toMatchObject({ produced:5, consumed:1, queue:[2,3,4,5], step:4 });
    page.click("#consume"); page.click("#send");
    expect(page.state()).toMatchObject({ produced:6, consumed:2, queue:[3,4,5,6], step:6 });
    for (let i=0; i<4; i++) page.click("#consume");
    expect(page.state()).toMatchObject({ produced:6, consumed:6, queue:[], completed:true });
    page.click('[data-mode="unbuffered"]'); page.click("#send"); page.click("#send");
    expect(page.state()).toMatchObject({ capacity:1, produced:1, consumed:0, queue:[1], step:1, waiting:"full" });
    page.click("#consume"); page.click("#send");
    expect(page.state()).toMatchObject({ produced:2, consumed:1, queue:[2], step:3 });
    page.click("#reset"); expect(page.state()).toMatchObject({ produced:0, consumed:0, queue:[] });
    page.click("#q-retry"); expect(page.get("#slots").closest("[hidden]").id).toBe("model-panel");
  });
});
