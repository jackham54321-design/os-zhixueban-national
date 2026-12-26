// Local development diagnostics. Uses rendered browser colors, including alpha/opacity.
type Color = [number, number, number, number];
export type ContrastRow = { selector: string; text: string; foreground: string; background: string; ratio: number; pass: boolean };
const rgba = (value: string): Color => {
  const values = value.match(/[\d.]+/g)?.map(Number) ?? [];
  if (!value.startsWith("rgb") || values.length < 3) throw new Error(`Unsupported color: ${value}`);
  return [values[0]!, values[1]!, values[2]!, values[3] ?? 1];
};
function over(fg: Color, bg: Color): Color {
  const alpha = fg[3] + bg[3] * (1 - fg[3]);
  if (!alpha) return [0, 0, 0, 0];
  return [0, 1, 2].map(i => (fg[i]! * fg[3] + bg[i]! * bg[3] * (1 - fg[3])) / alpha).concat(alpha) as Color;
}
function rendered(element: Element, foreground: Color): Color {
  let result = foreground;
  for (let current: Element | null = element; current; current = current.parentElement) {
    const style = getComputedStyle(current);
    if (style.backgroundImage !== "none") throw new Error("Background image needs visual review");
    result = over(result, rgba(style.backgroundColor));
    result[3] *= Number(style.opacity);
  }
  return over(result, [255, 255, 255, 1]);
}
function luminance(color: Color): number {
  return [0.2126, 0.7152, 0.0722].reduce((sum, weight, index) => {
    const channel = color[index]! / 255;
    return sum + weight * (channel <= 0.04045 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4);
  }, 0);
}
export function auditContrast(root: Element): { rows: ContrastRow[]; manual: string[] } {
  const rows: ContrastRow[] = [], manual = new Set<string>();
  const visible = (element: Element): boolean => {
    for (let current: Element | null = element; current; current = current.parentElement) {
      if (current instanceof HTMLDetailsElement && !current.open
          && !current.querySelector(":scope > summary")?.contains(element)) return false;
    }
    return getComputedStyle(element).visibility === "visible";
  };
  const inspect = (element: Element, text: string, color = getComputedStyle(element).color): void => {
    const selector = element.tagName.toLowerCase() + (element.classList.length ? "." + [...element.classList].join(".") : "");
    try {
      const fg = rendered(element, rgba(color)), bg = rendered(element, [0, 0, 0, 0]);
      const a = luminance(fg), b = luminance(bg), ratio = (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
      rows.push({ selector, text: text.trim().slice(0, 70), foreground: fg.slice(0, 3).map(Math.round).join(","), background: bg.slice(0, 3).map(Math.round).join(","), ratio, pass: ratio >= 4.5 });
    } catch { manual.add(selector); }
  };
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  let node: Node | null;
  while ((node = walker.nextNode())) {
    const parent = node.parentElement;
    if (!parent || !node.textContent?.trim() || parent.closest("script,style,[data-contrast-report]")) continue;
    const range = document.createRange(); range.selectNodeContents(node);
    if (!range.getClientRects().length || !visible(parent)) continue;
    inspect(parent, node.textContent);
  }
  root.querySelectorAll<HTMLInputElement | HTMLTextAreaElement>("input[placeholder],textarea[placeholder]").forEach(input => {
    if (!input.value && input.getClientRects().length && visible(input)) inspect(input, "placeholder: " + input.placeholder, getComputedStyle(input, "::placeholder").color);
  });
  return { rows, manual: [...manual] };
}
export function contrastReport(root: Element): string {
  const { rows, manual } = auditContrast(root), failures = rows.filter(row => !row.pass);
  return JSON.stringify({ width: document.documentElement.clientWidth, checked: rows.length, failures: failures.length, minimum: Math.min(...rows.map(row => row.ratio)), manual, details: failures }, null, 2);
}
