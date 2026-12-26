import { A2_KP_IDS, type UnitLesson, type OsGlossaryEntry } from "./a2Schema";
import glossary from "../data/osGlossary.json";

// The original process lessons have a narrower vocabulary and identifier policy.
export const processGlossary = {
  entries: glossary.entries.filter(e => ["PC", "PCB", "I/O"].includes(e.acronym)),
  whitelist: ["CPU", "2D", "3D", "P1", "P2", "Q1", "Q2", "KP", "WebGL"]
};

// Follow reading order. Headings, controls, guided predictions and checks are not prose.
export function prose(lesson: UnitLesson) {
  const summary = lesson.sections.find(s => s.id === "summary") ?? lesson.sections.at(-1);
  const lines: string[] = [];
  for (const section of lesson.sections) {
    lines.push(...section.paragraphs, section.takeaway ?? "");
    if (section === summary) {
      for (const row of lesson.comparison_rows ?? []) lines.push(row.process, row.thread);
    }
  }
  return [...lines, ...lesson.quick_card_bullets].join("\n");
}
export function lintProse(text: string, entries: OsGlossaryEntry[], whitelist: string[], maxAcronyms: number) {
  const registry = new Map(entries.map(e => [e.acronym, e]));
  const seen = new Set<string>();
  const tokens = /(?<![A-Za-z0-9_])(?:I\/O|[A-Z]{2,})(?![A-Za-z0-9_])/g;
  for (const { 0: token, index } of text.matchAll(tokens)) {
    if (whitelist.includes(token)) continue;
    const entry = registry.get(token);
    if (!entry) throw new Error(`Unknown acronym: ${token}`);
    const tail = text.slice(index + token.length);
    if ((!seen.has(token) || /^\s*[（(]\s*[A-Za-z]/.test(tail)) && !text.startsWith(entry.firstExpansion, index))
      throw new Error(`Expected ${entry.firstExpansion}`);
    seen.add(token);
  }
  if (seen.size > maxAcronyms) throw new Error(`More than ${maxAcronyms === 3 ? "three" : maxAcronyms} acronyms`);
}

export function lintLessonProse(lesson: UnitLesson, maxAcronyms = 6): void {
  const process = A2_KP_IDS.has(lesson.kp);
  const { entries, whitelist } = process ? processGlossary : glossary;
  lintProse(prose(lesson), entries, whitelist, process ? Math.min(3, maxAcronyms) : maxAcronyms);
}
