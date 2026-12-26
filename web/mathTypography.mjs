import vue from "@vitejs/plugin-vue";
import { MagicString, parse } from "vue/compiler-sfc";
import { build } from "esbuild";
import { readFile } from "node:fs/promises";
import { readFileSync } from "node:fs";
import path from "node:path";
import { artifactEmitter, externalizeDiagram, publicProvenance } from "./productionArtifacts.mjs";

const literalTags = new Set(["pre", "code", "kbd", "samp", "script", "style", "textarea", "input", "select", "option", "svg", "math"]);
const referenceFiles = new Set(JSON.parse(readFileSync(new URL('./src/data/finalReviewScope.json', import.meta.url), 'utf8'))
  .network_problem_slugs.map(slug => `final-${slug}.html`));

export function correctFinalHtmlProvenance(html, filename) {
  return referenceFiles.has(filename) ? html.replace(/本校(?=202[23]|综合题|原题|题目)/g, '网络参考')
    .replaceAll('原校卷PDF', '网络参考卷原PDF') : html;
}

/** Own text through a Vue directive, rather than mutating Vue-managed text nodes. */
export function mathTextTransform() {
  const skipped = new WeakSet();
  return (node, context) => {
    if (skipped.has(context.parent) || (node.type === 1 && (literalTags.has(node.tag)
      || node.props.some((p) => p.type === 6 && (p.name === "contenteditable" || p.name === "data-math-literal"))))) {
      skipped.add(node);
      return;
    }
    // Structural IF/FOR nodes share child arrays with compiler closures. Never
    // replace those arrays: transform only the original template elements.
    if (![0, 1].includes(node.type) || !node.children) return;
    const children = [];
    for (let i = 0; i < node.children.length;) {
      const group = [];
      while (i < node.children.length && [2, 5].includes(node.children[i].type)) group.push(node.children[i++]);
      if (group.length) {
        if (group.some((child) => child.type === 5 || /[_^$\\]/.test(child.content))) {
          const loc = group[0].loc;
          const content = group.map((child) => child.type === 2 ? JSON.stringify(child.content)
            : `courseMathDisplay(${child.content.content})`).join(" + ");
          children.push({ type: 1, tag: "course-text", tagType: 0, ns: 0, isSelfClosing: false, loc,
            props: [{ type: 7, name: "math-text", arg: undefined, modifiers: [], loc,
              exp: { type: 4, content, isStatic: false, constType: 0, loc } }], children: [] });
        } else children.push(...group);
      } else children.push(node.children[i++]);
    }
    node.children = children;
  };
}

let runtime;
async function htmlRuntime(root) {
  runtime ??= build({ entryPoints: [path.join(root, "src/mathHtmlRuntime.ts")], bundle: true,
    write: false, minify: true, format: "iife", platform: "browser", target: "es2022" })
    .then((result) => result.outputFiles[0].text.replaceAll("</script", "<\\/script"));
  return runtime;
}

export function injectHtmlMath(html, script) {
  const addition = `<script data-course-math>\n${script}\n</script>`;
  return html.includes("</body>") ? html.replace("</body>", addition + "\n</body>") : html + addition;
}

export function mathTypographyPlugins() {
  let root;
  let command;
  let base;
  let released = false;
  let mathHref;
  const emitted = new Set();
  const isDemo = (file) => file.startsWith(path.join(root, "src/assets/lesson-demos") + path.sep) && file.endsWith(".html");
  return [{
    name: "course-math-typography", enforce: "pre",
    configResolved(config) {
      root = config.root; command = config.command; base = config.base;
      released = command === "build" && (config.env.VITE_SCHOOL_FINAL_ENABLED === "true" || !!config.env.VITE_SCHOOL_FINAL_COURSE_ID);
      if (released && !/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/.test(config.env.VITE_SCHOOL_FINAL_COURSE_ID ?? ""))
        throw new Error("An explicit canonical school-final production course binding is required");
    },
    buildStart() {
      if (!released) return;
      const source = readFileSync(path.join(root, "src/mathText.ts"), "utf8");
      const css = source.match(/export const mathTextStyles = `([^`]+)`;/)?.[1];
      if (!css) throw new Error("Cannot bind the current math stylesheet");
      mathHref = artifactEmitter(this, emitted)(css, "css");
    },
    transformIndexHtml(html) {
      return released ? html.replace("</head>", `<link id="course-math-styles" rel="stylesheet" href="${base}${mathHref}"></head>`) : html;
    },
    handleHotUpdate(context) {
      if (["mathText.ts", "mathHtmlRuntime.ts"].some((file) => context.file === path.join(root, "src", file))) {
        runtime = undefined;
        context.server.ws.send({ type: "full-reload" });
      }
    },
    transform(code, id) {
      if (released && id.endsWith(".json") && id.startsWith(path.join(root, "src/data") + path.sep)) {
        return { code: JSON.stringify(publicProvenance(JSON.parse(code))), map: null };
      }
      if (!id.endsWith(".vue") || !id.startsWith(root + path.sep)) return;
      const { descriptor } = parse(code);
      const source = new MagicString(code);
      const statement = '\nimport { mathTextDirective as courseMathDirective } from "/src/mathTextDirective";\nimport { toDisplayString as courseDisplayString } from "vue";\nconst vMathText = courseMathDirective;\nconst courseMathDisplay = courseDisplayString;\n';
      if (descriptor.scriptSetup) source.appendLeft(descriptor.scriptSetup.loc.start.offset, statement);
      else source.prepend(`<script setup${descriptor.script?.lang ? ` lang="${descriptor.script.lang}"` : ""}>${statement}</script>\n`);
      return { code: source.toString(), map: source.generateMap({ hires: true, source: id }) };
    },
    async load(id) {
      const [file, query] = id.split("?");
      if (!query?.split("&").includes("url") || !isDemo(file)) return;
      if (command === "serve") return `export default ${JSON.stringify(base + path.relative(root, file).split(path.sep).join("/"))}`;
      let source = injectHtmlMath(correctFinalHtmlProvenance(await readFile(file, "utf8"), path.basename(file)), await htmlRuntime(root));
      if (released) source = externalizeDiagram(source, artifactEmitter(this, emitted), mathHref, base);
      const ref = this.emitFile({ type: "asset", name: (released ? "course-diagram-" : "") + path.basename(file), source });
      return `export default import.meta.ROLLUP_FILE_URL_${ref};`;
    },
    configureServer(server) {
      server.middlewares.use(async (req, res, next) => {
        const url = new URL(req.url ?? "/", "http://localhost");
        // Vite's ?url / ?import requests are JavaScript modules, not documents.
        if (url.searchParams.has("url") || url.searchParams.has("import") || url.searchParams.has("raw")) return next();
        if (!url.pathname.startsWith(base + "src/assets/lesson-demos/") || !url.pathname.endsWith(".html")) return next();
        const file = path.resolve(root, decodeURIComponent(url.pathname.slice(base.length)));
        if (!isDemo(file)) return next();
        try {
          const html = injectHtmlMath(correctFinalHtmlProvenance(await readFile(file, "utf8"), path.basename(file)), await htmlRuntime(root));
          res.setHeader("Content-Type", "text/html; charset=utf-8");
          res.setHeader("Cache-Control", "no-cache");
          res.end(html);
        } catch (error) { next(error); }
      });
    }
  }, vue({ template: { compilerOptions: { nodeTransforms: [mathTextTransform()] } } })];
}
