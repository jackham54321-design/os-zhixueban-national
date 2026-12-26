<script setup lang="ts">
import { computed } from "vue";

const props = withDefaults(defineProps<{ text: string | null | undefined; tables?: boolean }>(), { tables: false });
type TextBlock = { kind: "paragraph" | "ordered" | "unordered" | "code"; lines: string[]; start?: number };
type TableBlock = { kind: "table"; headers: string[]; rows: string[][] };
type Block = TextBlock | TableBlock;

function cells(line: string): string[] | null {
  const result: string[] = [];
  let cell = "", code = false;
  for (let index = 0; index < line.length; index++) {
    const char = line[index];
    if (char === "\\" && (line[index + 1] === "|" || line[index + 1] === "\\")) {
      cell += line[++index];
    } else if (char === "`") {
      code = !code; cell += char;
    } else if (char === "|" && !code) {
      result.push(cell.trim()); cell = "";
    } else cell += char;
  }
  if (code || !result.length) return null;
  result.push(cell.trim());
  if (!result[0]) result.shift();
  if (!result[result.length - 1]) result.pop();
  return result.length >= 2 ? result : null;
}

function tableAt(lines: string[], start: number): { block: TableBlock; end: number } | null {
  const headers = cells(lines[start]);
  const next = cells(lines[start + 1] ?? "");
  if (!headers || !next || headers.some(cell => !cell) || next.length !== headers.length) return null;
  const separator = (row: string[]) => row.every(cell => /^:?-{3,}:?$/.test(cell));
  if (separator(headers)) return null;
  const ruled = separator(next);
  // Old generated step tables have no Markdown rule. Recognize only a consistent
  // numbered grid, not arbitrary prose, code pipes, or partially aligned rows.
  if (!ruled && (headers.length < 3 || /^\d+$/.test(headers[0]) || !/^\d+$/.test(next[0]))) return null;
  const rows: string[][] = [];
  let end = start + (ruled ? 2 : 1);
  for (; end < lines.length; end++) {
    const row = cells(lines[end]);
    if (!row) break;
    if (row.length !== headers.length || separator(row)) return null;
    if (!ruled && (!/^\d+$/.test(row[0]) || (rows.length > 0 && Number(row[0]) !== Number(rows[rows.length - 1][0]) + 1))) return null;
    rows.push(row);
  }
  return rows.length >= (ruled ? 1 : 2) ? { block: { kind: "table", headers, rows }, end } : null;
}

// Deliberately limited formatting: every model-authored string remains escaped Vue text.
const blocks = computed(() => {
  const result: Block[] = [];
  let current: TextBlock | null = null;
  let code = false;
  const lines = (props.text ?? "").replace(/\r\n?/g, "\n").split("\n");
  for (let index = 0; index < lines.length; index++) {
    const line = lines[index];
    if (/^\s*```/.test(line)) {
      code = !code;
      current = code ? { kind: "code", lines: [] } : null;
      if (current) result.push(current);
      continue;
    }
    if (code && current) { current.lines.push(line); continue; }
    const table = props.tables ? tableAt(lines, index) : null;
    if (table) { result.push(table.block); current = null; index = table.end - 1; continue; }
    if (!line.trim()) { current = null; continue; }
    const item = line.match(/^\s*(?:(\d+)[.)]|([-*]))\s+(.+)$/);
    if (item) {
      const kind = item[1] ? "ordered" : "unordered";
      if (!current || current.kind !== kind) {
        current = { kind, lines: [], start: item[1] ? Number(item[1]) : undefined }; result.push(current);
      }
      current.lines.push(item[3]);
    } else if (current && (current.kind === "ordered" || current.kind === "unordered")
      && /^\s+/.test(line)) {
      current.lines[current.lines.length - 1] += "\n" + line.trim();
    } else {
      if (!current || current.kind !== "paragraph") {
        current = { kind: "paragraph", lines: [] }; result.push(current);
      }
      current.lines.push(line);
    }
  }
  return result;
});

function inline(text: string) {
  return text.split(/(\*\*[^*\n]+\*\*|`[^`\n]+`)/g).filter(Boolean).map((part) => {
    if (part.startsWith("**") && part.endsWith("**")) {
      return { tag: "strong", text: part.slice(2, -2) };
    }
    if (part.startsWith("`") && part.endsWith("`")) {
      return { tag: "code", text: part.slice(1, -1) };
    }
    return { tag: "span", text: part };
  });
}
</script>

<template>
  <div class="qa-formatted-text">
    <template v-for="(block, index) in blocks" :key="index">
      <div v-if="block.kind === 'table'" class="qa-table-scroll" role="region" aria-label="回答表格，可横向滚动" tabindex="0">
        <table>
          <thead><tr><th v-for="(cell, column) in block.headers" :key="column" scope="col"><component v-for="(part, partIndex) in inline(cell)" :is="part.tag" :key="partIndex">{{ part.text }}</component></th></tr></thead>
          <tbody><tr v-for="(row, rowIndex) in block.rows" :key="rowIndex"><td v-for="(cell, column) in row" :key="column"><component v-for="(part, partIndex) in inline(cell)" :is="part.tag" :key="partIndex">{{ part.text }}</component></td></tr></tbody>
        </table>
      </div>
      <pre v-else-if="block.kind === 'code'"><code>{{ block.lines.join('\n') }}</code></pre>
      <component
        :is="block.kind === 'ordered' ? 'ol' : 'ul'"
        :start="block.kind === 'ordered' ? block.start : undefined"
        v-else-if="block.kind === 'ordered' || block.kind === 'unordered'"
      >
        <li v-for="(line, lineIndex) in block.lines" :key="lineIndex">
          <component v-for="(part, partIndex) in inline(line)" :is="part.tag" :key="partIndex">{{ part.text }}</component>
        </li>
      </component>
      <p v-else>
        <component v-for="(part, partIndex) in inline(block.lines.join('\n'))" :is="part.tag" :key="partIndex">{{ part.text }}</component>
      </p>
    </template>
  </div>
</template>

<style scoped>
.qa-formatted-text { min-width: 0; overflow-wrap: anywhere; line-height: 1.8; }
.qa-formatted-text p, .qa-formatted-text li { white-space: pre-wrap; }
.qa-formatted-text p, .qa-formatted-text ol, .qa-formatted-text ul { margin: .6rem 0; }
.qa-formatted-text ol, .qa-formatted-text ul { padding-inline-start: 1.5rem; }
.qa-formatted-text li + li { margin-top: .5rem; }
.qa-formatted-text pre { max-width: 100%; overflow-x: auto; white-space: pre; }
.qa-formatted-text code { font-size: .95em; }
.qa-table-scroll { max-width: 100%; overflow-x: auto; margin: .8rem 0; border: 1px solid var(--line); border-radius: 8px; }
.qa-table-scroll:focus-visible { outline: 3px solid var(--accent); outline-offset: 3px; }
.qa-table-scroll table { width: 100%; border-collapse: collapse; font-size: .9em; font-variant-numeric: tabular-nums; }
.qa-table-scroll th, .qa-table-scroll td { padding: 8px 12px; text-align: left; vertical-align: top; white-space: nowrap; border-bottom: 1px solid var(--line); }
.qa-table-scroll th { background: var(--tint); color: var(--ink); font-weight: 700; }
.qa-table-scroll tbody tr:last-child td { border-bottom: 0; }
.qa-table-scroll tbody tr:nth-child(even) { background: var(--tint); }
</style>
