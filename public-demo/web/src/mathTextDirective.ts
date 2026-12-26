import type { ObjectDirective } from "vue";
import { hasMathSyntax, literalMathSelector } from "./mathSyntax";

type Engine = typeof import("./mathText");
let engine: Engine | undefined;
let loading: Promise<Engine> | undefined;
const pending = new WeakMap<HTMLElement, object>();

export function loadMathEngine(): Promise<Engine> {
  return loading ??= import("./mathText").then(module => engine = module, error => {
    loading = undefined;
    throw error;
  });
}

function typeset(el: HTMLElement, text: string, math: Engine): void {
  math.installMathStyles(el.ownerDocument);
  el.replaceChildren(math.mathTextFragment(text, el.ownerDocument));
}

function render(el: HTMLElement, value: unknown): void {
  pending.delete(el);
  const text = value == null ? "" : String(value);
  if (el.closest(literalMathSelector) || !hasMathSyntax(text)) {
    el.textContent = text;
    return;
  }
  if (engine) return typeset(el, text, engine);
  // Always show the authored notation, including when a chunk is unavailable.
  el.textContent = text;
  const request = {};
  pending.set(el, request);
  void loadMathEngine().then(math => {
    if (pending.get(el) !== request || el.closest(literalMathSelector)) return;
    pending.delete(el);
    typeset(el, text, math);
  }).catch(() => {
    if (pending.get(el) === request) pending.delete(el);
  });
}

// Vue owns this span, the directive alone owns its children.
export const mathTextDirective: ObjectDirective<HTMLElement, unknown> = {
  mounted: (el, binding) => render(el, binding.value),
  updated: (el, binding) => {
    if (binding.value !== binding.oldValue) render(el, binding.value);
  },
  beforeUnmount(el) { pending.delete(el); }
};
