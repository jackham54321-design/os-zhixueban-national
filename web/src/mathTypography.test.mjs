// @vitest-environment node
import { readFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import { describe, expect, it, vi } from "vitest";
import { correctFinalHtmlProvenance, injectHtmlMath, mathTypographyPlugins } from "../mathTypography.mjs";

const root = fileURLToPath(new URL("..", import.meta.url));
const demo = root + "src/assets/lesson-demos/per-lesson/final-index-capacity.html";
function plugin(command) {
  const value = mathTypographyPlugins()[0];
  value.configResolved({ root: root.replace(/\/$/, ""), command, base: "/", env: {} });
  return value;
}

describe("math delivery for every application entry", () => {
  it("does not serve HTML in place of Vite module imports", async () => {
    const value = plugin("serve");
    let middleware;
    value.configureServer({ middlewares: { use: (handler) => { middleware = handler; } } });
    for (const query of ["?import&url&no-inline", "?url", "?raw"]) {
      const next = vi.fn();
      await middleware({ url: "/src/assets/lesson-demos/per-lesson/final-index-capacity.html" + query }, {}, next);
      expect(next).toHaveBeenCalledOnce();
    }
    expect(await value.load(demo + "?url&no-inline")).toContain("/src/assets/lesson-demos/");
  });
  it("emits sandboxed standalone HTML with its original CSP and teaching script intact", async () => {
    const original = await readFile(demo, "utf8");
    const value = plugin("build");
    const emitFile = vi.fn((_asset) => "fixture");
    expect(await value.load.call({ emitFile }, demo + "?url&no-inline")).toContain("ROLLUP_FILE_URL_fixture");
    const asset = emitFile.mock.calls[0][0];
    expect(asset.source).toContain("<script data-course-math>");
    const corrected = correctFinalHtmlProvenance(original, 'final-index-capacity.html');
    expect(asset.source.slice(0, corrected.indexOf("</body>"))).toBe(corrected.slice(0, corrected.indexOf("</body>")));
    expect(asset.source).not.toContain('<script src="');
  });
  it("inserts one presentation runtime without rewriting authored markup", () => {
    expect(injectHtmlMath("<body><p>2^32</p></body>", "run();"))
      .toBe('<body><p>2^32</p><script data-course-math>\nrun();\n</script>\n</body>');
  });
});
