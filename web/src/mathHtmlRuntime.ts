import { installMathStyles, literalMathSelector, mathTextFragment, splitMathText } from "./mathText";

/** Standalone, sandboxed GPT HTMLs own their DOM; their original scripts stay intact. */
export function installHtmlMath(doc: Document = document): () => void {
  installMathStyles(doc);
  const root = doc.body;
  const skip = literalMathSelector + ",.course-math";
  function visit(node: Node): void {
    if (node.nodeType === 3) {
      if (node.parentElement?.closest(skip)) return;
      const text = node.textContent ?? "";
      if (splitMathText(text).some((part) => part.tex !== undefined)) {
        node.parentNode?.replaceChild(mathTextFragment(text, doc), node);
      }
    } else if (node.nodeType === 1 && !(node as Element).matches(skip)) {
      for (const child of Array.from(node.childNodes)) visit(child);
    }
  }
  const observer = new MutationObserver((records) => {
    observer.disconnect();
    const pending = new Set<Node>();
    for (const record of records) {
      if (record.type === "characterData") pending.add(record.target);
      else for (const node of record.addedNodes) pending.add(node);
    }
    for (const node of pending) if (root.contains(node)) visit(node);
    observe();
  });
  function observe() { observer.observe(root, { subtree: true, childList: true, characterData: true }); }
  visit(root);
  observe();
  return () => observer.disconnect();
}

if (typeof document !== "undefined" && document.querySelector("script[data-course-math]")) {
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", () => installHtmlMath(), { once: true });
  else installHtmlMath();
}
