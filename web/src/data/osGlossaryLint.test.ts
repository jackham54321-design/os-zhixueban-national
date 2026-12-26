import { describe, expect, it } from "vitest";
import { processUnit } from "../a2/a2ProcessUnit";
import { lintProse, processGlossary as glossary, prose } from "../a2/glossaryLint";

function lint(text: string, entries = glossary.entries) {
  lintProse(text, entries, glossary.whitelist, 3);
}

describe("A2 prose glossary", () => {
  it.each(processUnit.lessons)("$kp expands its first mentions", lesson => lint(prose(lesson)));
  it("keeps each expansion consistent with the registry", () => {
    for (const e of glossary.entries) expect(e.firstExpansion).toBe(`${e.acronym}（${e.english}，${e.chinese}）`);
  });
  it("recognizes exact tokens next to Chinese and ignores identifiers", () => {
    lint("P1.pc P2 Q1 Q2 KP-02-039 WebGL 2D/3D CPU。" + glossary.entries.map(e => e.firstExpansion).join("和"));
  });
  it.each(["见RAM。", "AB", "ABCDE", "I/O", "PCB（Process control Block，进程控制块）",
    "PC 后面才写 PC（Program Counter，程序计数器）", "PCB（Process Control Block，进程控制块）和PC",
    "PC（Program Counter，程序计数器）又叫PC（Program Countr，程序计数器）"])("rejects %s", text => {
    expect(() => lint(text)).toThrow();
  });
  it("caps distinct entries even as the glossary grows", () => {
    const entries = [...glossary.entries, { acronym: "OS", english: "Operating System", chinese: "操作系统", firstExpansion: "OS（Operating System，操作系统）" }];
    expect(() => lint(entries.map(e => e.firstExpansion).join("，"), entries)).toThrow("three");
  });
});
