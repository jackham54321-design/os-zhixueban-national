// Loopback synthetic fixture only. Run the actual stateless Python teaching policy.
import { spawn } from "node:child_process";
import { existsSync } from "node:fs";
import { homedir } from "node:os";
import { resolve } from "node:path";
import { fileURLToPath } from "node:url";

const root=fileURLToPath(new URL("../../backend/src/",import.meta.url));
const local=resolve(root,"../.venv/bin/python");
const python=existsSync(local)?local:resolve(homedir(),"Projects/KG/os-agent-system/backend/.venv/bin/python");
const program=`import sys,json
from os_agent_system.modules.qa.coach import Challenge,coach_events,solve_study_problem
task=Challenge.model_validate_json(sys.stdin.buffer.read())
for event in coach_events(task,solve_study_problem(task.problem)):
 print(json.dumps(event),flush=True)`;
let active=0;
export function coachPreview(server){
  server.middlewares.use("/__local_coach", (req,res)=>{
    const host="127.0.0.1:4391";
    const stop=code=>{res.statusCode=code;res.end()};
    if(req.method!=="POST"||req.headers.host!==host||req.headers.origin!=="http://"+host||
      req.headers["content-type"]!=="application/json"||req.headers.authorization) return stop(403);
    let data="";
    req.setEncoding("utf8");
    req.on("data",chunk=>{if(data.length<8193)data+=chunk});
    req.on("end",()=>{
      if(data.length>8192||active>=3||!existsSync(python))return stop(503);
      active++;
      const child=spawn(python,["-I","-B","-c","import sys;sys.path.insert(0,sys.argv[1]);"+program,root],
        {timeout:12000,stdio:["pipe","pipe","ignore"],env:{PATH:"/usr/bin:/bin"}});
      res.setHeader("Content-Type","application/x-ndjson");
      res.setHeader("Cache-Control","no-store");
      child.stdout.on("data",chunk=>res.write(chunk));
      child.on("error",()=>stop(503));
      child.stdin.on("error",()=>{});
      child.on("close",code=>{active--;if(!res.headersSent&&code)res.statusCode=422;res.end()});
      child.stdin.end(data);
    });
  });
}
