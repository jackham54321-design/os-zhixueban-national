// Loopback only. Load the two versioned frontends without switching worktrees.
// Both use one simulated transport. No server-side credentials, real API proxy or deployment.
import { execFileSync } from "node:child_process";
import { mkdirSync, mkdtempSync, readFileSync, symlinkSync } from "node:fs";
import { resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { createServer } from "vite";

const web = fileURLToPath(new URL("../",import.meta.url));
const repo = resolve(web,"../..");
const sources = [
  ["d33a3a35312d076adcd269f14f40d7e66d946ce5",4208],
  ["961986c0274bf43c824914864ddc4fddc4a14acb",4209]
];
const data = readFileSync(resolve(web,"src/test/cplusFixtures.ts"),"utf8");
const host = "127.0.0.1";
const env = { ...process.env };
delete env.GIT_CONFIG_COUNT;
const git = (...args) => execFileSync("git",args,{cwd:repo,env,maxBuffer:128*1024*1024});
const servers = [];
// Keep archived test suites outside the live Vitest discovery root.
const cache = resolve(web, '../.cache/layout-preview');
mkdirSync(cache, {recursive:true});
try {
  for (const [commit,port] of sources) {
    const isClaude = port === 4208;
    const folder = mkdtempSync(resolve(cache,port+"-"));
    const paths = git("ls-tree","--name-only",commit+":os-agent-system/web").toString().trim().split("\n")
      .filter(name=>["src","public","index.html","tsconfig.json","package.json"].includes(name) || name.endsWith(".mjs"))
      .map(name=>"os-agent-system/web/"+name);
    const archive = git("archive",commit,"--",...paths,
      "os-agent-system/scripts/beginner_full_path/data/curriculum.json",
      "os-agent-system/scripts/beginner_full_path/data/lessons",
      "os-agent-system/scripts/beginner_process_threads/data/lessons.json",
      "os-agent-system/scripts/original_408/data/memory_virtual_memory_true_exam_ledger.json");
    execFileSync("tar",["-xf","-","-C",folder],{input:archive});
    const root = resolve(folder,"os-agent-system/web");
    symlinkSync(resolve(web,"node_modules"),resolve(root,"node_modules"),"dir");
    const moduleAt = file=>import(pathToFileURL(resolve(root,file)).href);
    const {mathTypographyPlugins} = await moduleAt("mathTypography.mjs");
    const plugins = [...mathTypographyPlugins()];
    if (isClaude) plugins.push((await moduleAt("globalSurfaceSheet.mjs")).globalSurfaceSheet());
    plugins.unshift({
      name:"compare-authored-views",
      enforce:"pre",
      load(id) {
        if(id===resolve(root,"src/test/cplusFixtures.ts")) return data;
        if(id!==resolve(root,"src/main.ts")) return;
        // Preserve the authored entry's stylesheet order, lazy routes and recovery.
        const boot=readFileSync(id,"utf8");
        if(!boot.includes("const app = createApp(App);")) throw new Error("Unexpected app entry");
        return boot.replace("const app = createApp(App);",`
          import {storePilotToken} from "./api";
          import {installCplusFixtures} from "./test/cplusFixtures";
          ${isClaude ? '' : 'import "./test/sampleLayout.css"; import {layoutSampleKey} from "./uiPreferences";'}
          if(location.hostname!=="127.0.0.1"||location.port!=="${port}")throw Error("Local comparison only");
          const role = new URLSearchParams(location.search).get("uiRole")==="teacher" ? "teacher" : "student";
          installCplusFixtures(role,"sample");
          storePilotToken("local-ui-fixture-"+role);
          const app=createApp(App);
          ${isClaude ? '' : 'document.documentElement.classList.add("sample-layout");app.provide(layoutSampleKey,true);'}
        `);
      }
    });
    const server = await createServer({
      root, configFile:false, envFile:false, clearScreen:false, logLevel:"warn", plugins,
      define:{"import.meta.env.VITE_API_PREFIX":'""',"import.meta.env.VITE_TEACHER_FINAL_PROGRESS":'"true"',
        "import.meta.env.VITE_GLOBAL_COURSE_AGENT":'"true"'},
      server:{host,port,strictPort:true,hmr:false,watch:null,fs:{strict:true,allow:[resolve(folder,"os-agent-system"),resolve(web,"node_modules")]}}
    });
    servers.push(server);
    await server.listen();
    console.log("Local comparison",port,commit.slice(0,7));
  }
} catch(error) {
  await Promise.all(servers.map(server=>server.close()));
  throw error;
}
