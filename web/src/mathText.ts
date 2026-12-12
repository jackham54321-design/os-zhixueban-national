import katex from "katex";

import { splitMathText } from "./mathSyntax";
export { splitMathText, literalMathSelector, type MathTextPart } from "./mathSyntax";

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
