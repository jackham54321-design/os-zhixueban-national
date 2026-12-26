import { afterEach, describe, expect, it, vi } from "vitest";
import type { DirectiveBinding } from "vue";

const value = (value: string, oldValue?: string) => ({ value, oldValue } as DirectiveBinding<unknown>);

afterEach(() => { vi.doUnmock("./mathText"); vi.resetModules(); });

describe("on-demand mathematical typography", () => {
  it("does not load the engine for ordinary text, URLs or literal input", async () => {
    const load = vi.fn();
    vi.doMock("./mathText", () => { load(); return {}; });
    const {mathTextDirective: directive} = await import("./mathTextDirective");
    const el = document.createElement("span");
    directive.mounted!(el, value("CPU 调度"), null!, null!);
    directive.updated!(el, value("https://example.invalid/P_i/2^15","CPU 调度"),null!,null!);
    expect(el.textContent).toBe("https://example.invalid/P_i/2^15");
    el.setAttribute("data-math-literal","");
    directive.updated!(el, value("F_FIFO","链接"),null!,null!);
    await vi.dynamicImportSettled();
    expect(load).not.toHaveBeenCalled();
    expect(el.textContent).toBe("F_FIFO");
  });
  it("retains the original notation when a chunk fails", async () => {
    vi.doMock("./mathText", () => { throw new Error("missing math chunk"); });
    const { mathTextDirective: directive } = await import("./mathTextDirective");
    const el = document.createElement("span");
    directive.mounted!(el, value("页数 2^32"), null!, null!);
    expect(el.textContent).toBe("页数 2^32");
    await vi.dynamicImportSettled();
    expect(el.textContent).toBe("页数 2^32");
    expect(el.querySelector("math")).toBeNull();
  });
  it("never replaces a newer answer or an unmounted node when a slow chunk arrives", async () => {
    const { mathTextDirective: directive, loadMathEngine } = await import("./mathTextDirective");
    const el = document.createElement("span");
    const removed = document.createElement("span");
    const live = document.createElement("span");
    for(const target of [el,removed,live]) directive.mounted!(target, value("2^12"), null!, null!);
    expect(live.textContent).toBe("2^12");
    directive.updated!(el, value("另一道题","2^12"),null!,null!);
    directive.beforeUnmount!(removed,value("2^12"),null!,null!);
    await loadMathEngine();
    expect(el.textContent).toBe("另一道题");
    expect(removed.querySelector("math")).toBeNull();
    expect(live.querySelector("msup")).not.toBeNull();
  });
});
