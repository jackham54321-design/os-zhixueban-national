import { createHash } from "node:crypto";
import path from "node:path";

// Name the course origin explicitly for resources in opaque sandboxed documents.
export const diagramCsp = "default-src 'none'; script-src https://os.uplinkwolf.cn; style-src https://os.uplinkwolf.cn 'unsafe-inline'; style-src-elem https://os.uplinkwolf.cn; style-src-attr 'unsafe-inline'; img-src https://os.uplinkwolf.cn data:; font-src https://os.uplinkwolf.cn; connect-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors https://os.uplinkwolf.cn";

export function redactLocalSourcePaths(script) {
  // Authored DATA objects contain JSON source-reference paths. Preserve all executable logic.
  return script.replace(/"(?:\/Users|local-source)\/(?:[^"\\]|\\.)*"/g, '""')
    .replace(/'(?:\/Users|local-source)\/(?:[^'\\]|\\.)*'/g, "''");
}

/** Externalize executable/style blocks without changing their source or execution order. */
export function externalizeDiagram(html, emit, mathHref, base = "/") {
  // The authored documents permit inline blocks only. Their production header
  // replaces that development policy; retaining both would block external assets.
  let result = html.replace(/<meta\b[^>]*http-equiv\s*=\s*["']Content-Security-Policy["'][^>]*>/gi, "");
  result = result.replace(/<style\b[^>]*>([\s\S]*?)<\/style\s*>/gi,
    (_all, css) => `<link rel="stylesheet" href="${base}${emit(css, "css")}">`);
  result = result.replace(/<script\b([^>]*)>([\s\S]*?)<\/script\s*>/gi, (all, attrs, js) => {
    if (/\bsrc\s*=/i.test(attrs)) throw new Error("Unexpected external script in authored diagram");
    if (/\btype\s*=\s*["']application\/(?:ld\+)?json["']/i.test(attrs)) return all;
    if (/\btype\s*=\s*["']module["']/i.test(attrs)) throw new Error("Diagram modules require separate opaque-origin CORS review");
    return `<script${attrs} src="${base}${emit(redactLocalSourcePaths(js), "js")}"></script>`;
  });
  if (/<[A-Za-z][^>]*\son[a-z]+\s*=/i.test(result)) throw new Error("Inline event handlers are not allowed in released diagrams");
  const link = `<link id="course-math-styles" rel="stylesheet" href="${base}${mathHref}">`;
  return result.replace(/<\/head>/i, `${link}</head>`);
}

export function publicProvenance(value) {
  if (Array.isArray(value)) return value.map(publicProvenance);
  if (value && typeof value === "object") return Object.fromEntries(Object.entries(value).map(([key, item]) =>
    [key, key === "path" && typeof item === "string" && (item.startsWith("/Users/") || item.startsWith("local-source/")) ? "" : publicProvenance(item)]));
  return typeof value === "string" && (value.startsWith("/Users/") || value.startsWith("local-source/")) ? path.basename(value) : value;
}

export function artifactEmitter(context, emitted) {
  return (source, extension) => {
    const name = `assets/course-runtime-${createHash("sha256").update(source).digest("hex").slice(0, 24)}.${extension}`;
    if (!emitted.has(name)) {
      context.emitFile({ type: "asset", fileName: name, source }); emitted.add(name);
    }
    return name;
  };
}
