import type { ObjectDirective } from "vue";
import { installMathStyles, literalMathSelector, mathTextFragment } from "./mathText";

function render(el: HTMLElement, value: unknown): void {
  const text = value == null ? "" : String(value);
  if (el.closest(literalMathSelector)) {
    el.textContent = text;
    return;
  }
  installMathStyles(el.ownerDocument);
  el.replaceChildren(mathTextFragment(text, el.ownerDocument));
}

// The compiler gives this directive sole ownership of its span's children.
// Vue therefore never holds stale text-node references after math is typeset.
export const mathTextDirective: ObjectDirective<HTMLElement, unknown> = {
  mounted: (el, binding) => render(el, binding.value),
  updated: (el, binding) => {
    if (binding.value !== binding.oldValue) render(el, binding.value);
  }
};
