import { flushPromises } from "@vue/test-utils";
import { expect, it, vi } from "vitest";

// Exercise the real bootstrap. Mounting App after router.isReady() alone hides
// a first-load injection bug when afterEach executes inside app.runWithContext.
it("passes the live motion preference through the router on a direct public load", async () => {
  const scroll = vi.spyOn(window, "scrollTo").mockImplementation(() => undefined);
  document.body.innerHTML = '<div id="app"></div>';
  window.history.replaceState(null, "", "/welcome");
  await import("./main");
  await flushPromises();
  await vi.waitFor(() => expect(document.querySelector(".cpu-case")).not.toBeNull());
  const { studioEnabled } = await import("./motionStudio");
  if (studioEnabled) {
    // Wait for the lazy hero to mount even in runtimes without observer APIs.
    await vi.waitFor(() => expect(document.querySelector(".story canvas")).not.toBeNull());
  }
  const immersive = document.querySelector<HTMLButtonElement>(
    studioEnabled ? ".mode-pair button:first-child" : ".motion-control"
  )!;
  const focus = studioEnabled ? document.querySelector<HTMLButtonElement>(".mode-pair button:last-child")! : immersive;
  expect(immersive.getAttribute("aria-pressed")).toBe("true");
  document.querySelector<HTMLButtonElement>(".clock-play")!.click();
  await flushPromises();
  expect(document.querySelector(".cpu-board.live")).not.toBeNull();
  focus.click();
  await flushPromises();
  expect(immersive.getAttribute("aria-pressed")).toBe("false");
  if (studioEnabled) expect(focus.getAttribute("aria-pressed")).toBe("true");
  expect(document.querySelector(".system-fusion")?.getAttribute("data-motion")).toBe("off");
  expect(document.querySelector(".cpu-board.live")).toBeNull();
  expect(document.querySelector(".clock-play")).toBeNull();
  immersive.click();
  await flushPromises();
  expect(immersive.getAttribute("aria-pressed")).toBe("true");
  expect(document.querySelector(".clock-play")?.getAttribute("aria-label")).toBe("播放推演");
  scroll.mockRestore();
});
