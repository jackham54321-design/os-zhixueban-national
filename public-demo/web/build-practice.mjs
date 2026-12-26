import { build } from "esbuild";
import { mkdir, readFile, writeFile } from "node:fs/promises";
import { createHash } from "node:crypto";
import { fileURLToPath } from "node:url";

const here = fileURLToPath(new URL(".", import.meta.url));
const output = await build({
  absWorkingDir: here, entryPoints: ["src/practice.ts"], bundle: true,
  write: false, target: "es2022", format: "iife", metafile: true, charset: "utf8"
});
if (Object.keys(output.metafile.inputs).some(p => !p.startsWith("src/")))
  throw Error("The single-file lesson must use project code only.");
const js = output.outputFiles[0].text.replace(/<\/script/gi, "<\\/script");
const hash = createHash("sha256").update(js).digest("base64");
const race = (await readFile(new URL("./src/cpuRace.css",import.meta.url),"utf8")).replaceAll("\r\n","\n");
const page = (await readFile(new URL("./practice.html",import.meta.url),"utf8"))
  .replaceAll("\r\n","\n").replace("/*RACE*/",()=>race).replace("HASH",hash).replace("/*CODE*/",()=>js);
const dest = new URL("../docs/index.html",import.meta.url);
if (process.argv.includes("--check")) {
  if ((await readFile(dest,"utf8")).replaceAll("\r\n","\n") !== page)
    throw Error("Regenerate docs/index.html with node web/build-practice.mjs");
} else {
  await mkdir(new URL('../docs/',import.meta.url), {recursive:true});
  await writeFile(dest,page);
}
