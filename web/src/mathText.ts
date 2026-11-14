import katex from "katex";

export type MathTextPart = { source: string; tex?: string; display?: boolean };

function groupAt(text: string, start: number): number {
  const pairs: Record<string, string> = { "(": ")", "{": "}", "[": "]" };
  const close = pairs[text[start]];
  if (!close) return start;
  const stack = [close];
  for (let i = start + 1; i < text.length; i++) {
    if (pairs[text[i]]) stack.push(pairs[text[i]]);
    else if (text[i] === stack.at(-1)) {
      stack.pop();
      if (!stack.length) return i + 1;
    }
  }
  return start;
}

function scriptAt(text: string, start: number, subscript: boolean): number {
  if (text[start] === "{" || (!subscript && text[start] === "(")) return groupAt(text, start);
  const match = text.slice(start).match(subscript
    ? /^(?:FIFO|LRU|OPT|max|min|avg|[0-9]+|[A-Za-z])(?![A-Za-z0-9_.])/
    : /^[+−-]?(?:\d+(?:\.\d+)?|[A-Za-z](?![A-Za-z0-9_]))/);
  return match ? start + match[0].length : start;
}

function plainMathAt(text: string, start: number, depth: number, afterMath: boolean): MathTextPart | undefined {
  if (start && /[\w.\\]/.test(text[start - 1])) return;
  if (text[start - 1] === "/" && !/\d/.test(text[start]) && !afterMath) return;
  const base = text.slice(start).match(/^(?:\d+(?:\.\d+)?|log|[A-Za-z])(?=[_^])/);
  if (!base) return;
  let cursor = start + base[0].length;
  let tex = base[0];
  const seen = new Set<string>();
  while ((text[cursor] === "^" || text[cursor] === "_") && !seen.has(text[cursor])) {
    const marker = text[cursor];
    const end = scriptAt(text, cursor + 1, marker === "_");
    if (end === cursor + 1) break;
    const raw = text.slice(cursor + 1, end);
    if (!/^[\w\s+−\-×*/().{}^=]+$/.test(raw)) break;
    let value = raw;
    if (raw.startsWith("{")) value = raw.slice(1, -1);
    else if (raw.startsWith("(")) value = raw.slice(1, -1);
    // Preserve nested powers, e.g. 2^(2^10), in the same math expression.
    const nested = depth < 8 ? splitMathText(value, depth + 1).map((part) => part.tex ?? part.source).join("") : value;
    tex += marker + "{" + (marker === "_" && /^[A-Za-z]{2,}$/.test(nested)
      ? "\\mathrm{" + nested + "}" : nested) + "}";
    cursor = end;
    seen.add(marker);
  }
  return seen.size ? { source: text.slice(start, cursor), tex } : undefined;
}

/** Recognize explicit TeX and unambiguous textbook powers/subscripts, never general code. */
export function splitMathText(text: string, depth = 0): MathTextPart[] {
  const parts: MathTextPart[] = [];
  let plainStart = 0;
  for (let i = 0; i < text.length;) {
    let part: MathTextPart | undefined;
    const url = text.startsWith("http", i) ? text.slice(i).match(/^https?:\/\/[^\s<>()]+/) : null;
    if (url) { i += url[0].length; continue; }
    // Inline backticks remain literal, including their contents.
    if (text[i] === "`") {
      const end = text.indexOf("`", i + 1);
      i = end < 0 ? text.length : end + 1;
      continue;
    }
    const opener = ["$$", "\\[", "\\(", "$"].find((value) => text.startsWith(value, i));
    if (opener && text[i - 1] !== "\\") {
      const closer = opener === "\\[" ? "\\]" : opener === "\\(" ? "\\)" : opener;
      const end = text.indexOf(closer, i + opener.length);
      if (end > i + opener.length) {
        const tex = text.slice(i + opener.length, end);
        // Do not reinterpret prices such as "$5 and $10" as mathematics.
        if (opener !== "$" || (!/[\r\n]/.test(tex) && !/\d/.test(text[end + 1] ?? "")
          && !/\b[A-Za-z]{2,}\s+[A-Za-z]{2,}\b/.test(tex))) {
          part = { source: text.slice(i, end + closer.length), tex,
            display: opener === "$$" || opener === "\\[" };
        }
      }
    }
    if (!part && text[i] === "\\" && /^\\(?:frac|dfrac|tfrac|sqrt|sum|prod|int|alpha|beta|gamma|delta|theta|lambda|mu|pi|sigma|omega|Delta|Sigma|Omega|times|cdot|leq?|geq?|neq|infty|lfloor|lceil)\b/.test(text.slice(i))) {
      let end = i;
      while (end < text.length) {
        if ("{[".includes(text[end])) {
          const groupEnd = groupAt(text, end);
          if (groupEnd === end) break;
          end = groupEnd;
        } else if (/[A-Za-z0-9\\_^+\-*/=().]/.test(text[end])) end++;
        else break;
      }
      if (end > i) part = { source: text.slice(i, end), tex: text.slice(i, end) };
    }
    if (!part && /[A-Za-z0-9]/.test(text[i])) part = plainMathAt(text, i, depth,
      parts.at(-1)?.tex !== undefined && /^[\s)]*\/$/.test(text.slice(plainStart, i)));
    if (part) {
      if (i > plainStart) parts.push({ source: text.slice(plainStart, i) });
      parts.push(part);
      i += part.source.length;
      plainStart = i;
    } else i++;
  }
  if (plainStart < text.length) parts.push({ source: text.slice(plainStart) });
  return parts;
}

export const mathTextStyles = `.course-math{display:inline-block;max-width:100%;vertical-align:baseline;color:inherit;font-weight:inherit}.course-math math{font-size:1em;color:inherit;font-weight:inherit}.course-math--display{display:block;overflow-x:auto;padding:.25em 0}.course-math .katex{font:inherit}.course-math .katex-mathml{position:static!important;clip:auto!important;width:auto!important;height:auto!important;overflow:visible!important}`;

/** Only KaTeX creates markup; all other content stays text, including parse failures. */
export function mathTextFragment(text: string, doc: Document = document): DocumentFragment {
  const fragment = doc.createDocumentFragment();
  for (const part of splitMathText(text)) {
    if (part.tex !== undefined && part.tex.length <= 4096) {
      const wrapper = doc.createElement("span");
      wrapper.className = "course-math" + (part.display ? " course-math--display" : "");
      try {
        katex.render(part.tex.replaceAll("−", "-").replaceAll("×", "\\times "), wrapper, {
          output: "mathml", displayMode: part.display ?? false, throwOnError: true,
          trust: false, strict: "error", maxSize: 10, maxExpand: 1000, macros: {}
        });
        // Keep the original notation available to copy/paste and assistive technology.
        wrapper.querySelector("annotation")?.replaceChildren(doc.createTextNode(part.source));
        fragment.append(wrapper);
        continue;
      } catch { /* A malformed expression must remain readable, verbatim. */ }
    }
    fragment.append(doc.createTextNode(part.source));
  }
  return fragment;
}

export function installMathStyles(doc: Document = document): void {
  if (doc.getElementById("course-math-styles")) return;
  const style = doc.createElement("style");
  style.id = "course-math-styles";
  style.textContent = mathTextStyles;
  doc.head.append(style);
}

export const literalMathSelector = "pre,code,kbd,samp,script,style,textarea,input,select,option,svg,math,[contenteditable]:not([contenteditable=false]),[data-math-literal]";
