import { readFile, mkdir, writeFile } from "node:fs/promises";
import { resolve } from "node:path";
import { createHash } from "node:crypto";
import { learningDemos } from "./src/learningDemos.ts";

export function publicLearningMetadata() {
  let output = "";
  let root = "";
  const escape = value => value.replaceAll("&", "&amp;").replaceAll('"', "&quot;")
    .replaceAll("<", "&lt;").replaceAll(">", "&gt;");
  return {
    name: "original-learning-public-metadata",
    apply: "build",
    configResolved(config) { root = config.root; output = resolve(root, config.build.outDir); },
    async buildStart() {
      // Production disables publicDir. Include only the reviewed landing-page sample.
      const fileName = "samples/agent-paging-sample.png";
      this.emitFile({ type: "asset", fileName, source: await readFile(resolve(root, "public", fileName)) });
    },
    async closeBundle() {
      const builtHtml = await readFile(resolve(output, "index.html"), "utf8");
      const version = createHash("sha256").update(builtHtml).digest("hex").slice(0, 16);
      const html = builtHtml.replace("</head>", `<meta name="os-build-version" content="${version}"></head>`);
      const entries = [{ slug: "", title: "操作系统，可以亲手学懂。", takeaway: "看清机制，动手推演，再用一道新题检验自己。", image: "process-states" },
        { slug: "welcome", title: "把系统玩明白！", takeaway: "读懂判断依据，动手推演，再自己做对。", image: "process-states", landing: true },
        ...learningDemos.map(demo => ({ ...demo, image: demo.slug }))];
      await mkdir(resolve(output, "public-demos"), { recursive: true });
      for (const demo of learningDemos) {
        await writeFile(resolve(output, "public-demos", `${demo.slug}.png`),
          await readFile(resolve(root, "src/assets/public", `${demo.slug}.png`)));
      }
      for (const entry of entries) {
        const url = `https://os.uplinkwolf.cn/${entry.landing ? "welcome" : entry.slug ? `try/${entry.slug}` : ""}`;
        const meta = `<link rel="canonical" href="${url}"><meta property="og:type" content="website"><meta property="og:title" content="${escape(entry.title)}"><meta property="og:description" content="${escape(entry.takeaway)}"><meta property="og:url" content="${url}"><meta property="og:image" content="https://os.uplinkwolf.cn/public-demos/${entry.image}.png"><meta property="og:image:width" content="1200"><meta property="og:image:height" content="630"><meta name="twitter:card" content="summary_large_image">`;
        const page = html.replace(/<title>.*?<\/title>/s, `<title>${escape(entry.title)} · 操作系统课程智能体</title>`)
          .replace(/(<meta\s+name="description"\s+content=")[^"]*("\s*\/?>)/, `$1${escape(entry.takeaway)}$2`)
          .replace("</head>", `${meta}</head>`);
        const directory = resolve(output, entry.landing ? "welcome" : entry.slug ? `try/${entry.slug}` : ".");
        await mkdir(directory, { recursive: true });
        await writeFile(resolve(directory, "index.html"), page);
      }
      await writeFile(resolve(output, "build-version.json"), JSON.stringify({ version }) + "\n");
    },
  };
}
