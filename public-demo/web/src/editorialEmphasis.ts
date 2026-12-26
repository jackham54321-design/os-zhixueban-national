export type EmphasisPart = { text: string; tag: "span" | "strong" };

export function editorialText(_sourceId: string, text: string | null, inlineEmphasis?: unknown): EmphasisPart[] {
  const phrases = Array.isArray(inlineEmphasis)
    ? inlineEmphasis.filter((phrase): phrase is string => typeof phrase === "string" && phrase.length > 0)
    : [];
  if (!phrases?.length) return [{ text: text ?? "", tag: "span" }];
  const pattern = [...phrases].sort((a, b) => b.length - a.length)
    .map(phrase => phrase.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|");
  return (text ?? "").split(new RegExp(`(${pattern})`, "g")).filter(Boolean)
    .map(part => ({ text: part, tag: phrases.includes(part) ? "strong" : "span" }));
}
