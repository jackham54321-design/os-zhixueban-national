import { describe, expect, it } from "vitest";
// @ts-expect-error Vitest executes in Node; the app tsconfig stays browser-only.
import { readFileSync } from "node:fs";
// @ts-expect-error Vitest executes in Node; the app tsconfig stays browser-only.
import { resolve } from "node:path";

declare const process: { cwd(): string };

const css = readFileSync(resolve(process.cwd(), "src/style.css"), "utf8");
const theme = readFileSync(resolve(process.cwd(), "src/systemFusion.css"), "utf8");
function contrast(foreground: string, background: string): number {
  const luminance = (hex: string) => [0.2126, 0.7152, 0.0722].reduce((sum, weight, index) => {
    const channel = parseInt(hex.slice(index * 2 + 1, index * 2 + 3), 16) / 255;
    return sum + weight * (channel <= .04045 ? channel / 12.92 : ((channel + .055) / 1.055) ** 2.4);
  }, 0);
  const a = luminance(foreground), b = luminance(background);
  return (Math.max(a, b) + .05) / (Math.min(a, b) + .05);
}

describe("responsive teaching diagram contract", () => {
  it("uses the full mobile content width without a viewport-height squeeze", () => {
    expect(css).toMatch(
      /\.teaching-block-image figure\s*\{[^}]*margin:\s*0;/
    );
    expect(css).toMatch(
      /\.teaching-block-image img\s*\{[^}]*width:\s*100%;[^}]*max-height:\s*none;/
    );
  });

  it("keeps C+ body, auxiliary, disabled and primary-action text above 4.5:1", () => {
    const token = (name: string) => theme.match(new RegExp(`--${name}:\\s*(#[0-9a-f]{6});`, "i"))![1]!;
    for (const [foreground, background] of [["ink", "panel"], ["muted", "paper"], ["muted", "tint"], ["panel", "accent"]]) {
      expect(contrast(token(foreground!), token(background!))).toBeGreaterThanOrEqual(4.5);
    }
  });
  it("keeps focus and control outlines above 3:1 against their surfaces", () => {
    const token = (name: string) => theme.match(new RegExp(`--${name}:\\s*(#[0-9a-f]{6});`, "i"))![1]!;
    for (const foreground of ["accent", "control-line"]) for (const background of ["paper", "panel", "tint"]) {
      expect(contrast(token(foreground), token(background))).toBeGreaterThanOrEqual(3);
    }
  });
});
