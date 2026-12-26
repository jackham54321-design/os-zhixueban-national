import { describe, it, expect } from "vitest";
import { externalizeDiagram, publicProvenance, diagramCsp, redactLocalSourcePaths } from "./productionArtifacts.mjs";

describe("production diagrams", () => {
  it("moves exact scripts and CSS in order and preloads the existing math style", () => {
    const parts = [];
    const html = externalizeDiagram('<head><meta http-equiv="Content-Security-Policy" content="script-src unsafe-inline"><style>.a{color:red}</style></head><body style="color:blue"><script>one();</script><script data-course-math>two();</script></body>',
      (source, ext) => { parts.push([source, ext]); return `assets/${parts.length}.${ext}`; }, "assets/math.css");
    expect(parts).toEqual([[".a{color:red}", "css"], ["one();", "js"], ["two();", "js"]]);
    expect(html).toContain('id="course-math-styles"');
    expect(html).toContain('<script data-course-math src="/assets/3.js"></script>');
    expect(html).not.toMatch(/<style>|<script>one/);
    expect(html).not.toContain("http-equiv");
    expect(html).toContain('style="color:blue"');
    expect(diagramCsp).toContain("style-src-elem https://os.uplinkwolf.cn");
    expect(diagramCsp).not.toContain("script-src 'self' 'unsafe-inline'");
  });
  it("rejects external scripts or inline handlers instead of silently changing behavior", () => {
    const emit = () => "assets/a.js";
    expect(() => externalizeDiagram('<script src="https://untrusted.test/x"></script>', emit, "math.css")).toThrow();
    expect(() => externalizeDiagram('<button onclick="go()">go</button>', emit, "math.css")).toThrow();
  });
  it("removes private source paths while retaining filenames and question locators", () => {
    expect(publicProvenance({ source: "teacher.docx", locator: "题18，段32", path: "/Users/a/private/x.docx", nested: ["/Users/a/private/y.pptx"] }))
      .toEqual({ source: "teacher.docx", locator: "题18，段32", path: "", nested: ["y.pptx"] });
    expect(redactLocalSourcePaths('const DATA={"path":"/Users/example/private/a.docx","answer":"A"}; step();'))
      .toBe('const DATA={"path":"","answer":"A"}; step();');
  });
});
