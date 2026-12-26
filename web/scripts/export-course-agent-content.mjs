import { build } from "esbuild";
import { readFile, writeFile, mkdir } from "node:fs/promises";
import { createHash } from "node:crypto";
import { resolve, dirname } from "node:path";
import { fileURLToPath } from "node:url";

const root = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const result = await build({
  absWorkingDir: root, bundle: true, platform: "node", format: "cjs",
  write: false, metafile: true, logLevel: "silent",
  define: { "import.meta.env": JSON.stringify({ DEV: true }) },
  stdin: { resolveDir: root, loader: "ts", contents: `
    import { schoolFinal } from './src/schoolFinal';
    import { schoolScopeWriting, guidedSchoolTopic } from './src/schoolFinalPractice';
    import { teacherFinalProblems, extraFinalProblems, finalProblemPages, guidedFinalProblem, finalProblemVariant } from './src/finalReviewProblems';
    import { correctedFinalSource } from './src/finalReviewScope';
    const clean = (value: any): any => Array.isArray(value) ? value.map(clean)
      : value && typeof value === 'object' ? Object.fromEntries(Object.entries(value)
        .filter(([key]) => !['path','course_id'].includes(key))
        .map(([key,item]) => [key, key === 'source_reference' && typeof item === 'string' ? correctedFinalSource(item) : clean(item)]))
      : value;
    const lessons = schoolFinal.topics.map(topic => ({
      key: 'essential:' + topic.id, title: topic.title,
      url: '/learn/final/essentials/' + topic.id, blocks: clean(topic.blocks),
      question: topic.question, sources: clean(topic.sources),
      practice: clean(guidedSchoolTopic(topic.id)?.independent ?? null),
      writing: clean(schoolScopeWriting(topic.id) ?? null)
    }));
    for (const page of [...teacherFinalProblems, ...extraFinalProblems, finalProblemPages.find(p => p.slug === 'pipeline')!]) {
      lessons.push({key:'problem:' + page.slug, title:page.title,
        url:page.slug === 'pipeline' ? '/learn/final/sample' : '/learn/final/problems/' + page.slug,
        blocks:clean(page.blocks), question:clean(page.question), sources:clean(page.source_notes),
        practice:clean(guidedFinalProblem(page.slug)?.independent ?? null),
        variant:clean(finalProblemVariant(page.slug) ?? null)} as any);
    }
    export default lessons;
  ` }
});
const compiled = { exports: {} };
// Execute only this repository's bundled, typed content modules; no fetched code or user input.
new Function("module", "exports", result.outputFiles[0].text)(compiled, compiled.exports);
const lessons = compiled.exports.default;
const sourceHashes = {};
for (const name of Object.keys(result.metafile.inputs).sort()) {
  if (["<stdin>", "<define:import.meta.env>"].includes(name)) continue;
  const path = resolve(root, name);
  if (!path.startsWith(root + "/src/") || !/\.(ts|json)$/.test(path)) throw Error("Unexpected content input: " + name);
  sourceHashes[name] = createHash("sha256").update(await readFile(path)).digest("hex");
}
const content = { schema_version: "course-agent-static-lessons-v1", source_hashes: sourceHashes, lessons };
const data = JSON.stringify(content, null, 2) + "\n";
const target = resolve(root, "../backend/src/os_agent_system/modules/qa/data/course_agent_lessons.v1.json");
if (process.argv.includes("--check")) {
  if (await readFile(target, "utf8") !== data) throw Error("Agent course assets differ from the current frontend content");
} else {
  await mkdir(dirname(target), {recursive:true});
  await writeFile(target, data);
}
console.log(JSON.stringify({lessons:lessons.length, source_files:Object.keys(sourceHashes).length, sha256:createHash("sha256").update(data).digest("hex"), check:process.argv.includes("--check")}));
