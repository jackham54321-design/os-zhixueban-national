import { afterEach, describe, expect, it } from "vitest";
import { COURSE_ASSET_STATE, ownCourseAssetFrame, parseCourseAssetState } from "./courseAssetBridge";
const part = { type: COURSE_ASSET_STATE, topic:"partition-homework", visible:true, step:5,
  segments:[{kind:"OS",start:0,end:126},{kind:"free",start:126,end:376},{kind:"J2",start:376,end:432},{kind:"free",start:432,end:512}] };
const buffer = { type: COURSE_ASSET_STATE, topic:"buffering-basics", visible:true, step:2,
  mode:"buffered",produced:4,consumed:0,queue:[1,2,3,4],capacity:4,waiting:null,lastAction:"send" };
const paging = { type: COURSE_ASSET_STATE, topic:"address-homework", visible:true, mode:"paging",step:3,pageSize:4096,
  pageTable:[2,4,7,5],paging:{logical:4146,page:1,offset:50,frame:4,physical:16434},result:null };
const linked = { type: COURSE_ASSET_STATE, topic:"file-linked",visible:true,chain:[5,7,14,4,10],blockSize:512,
  offset:1580,targetLogical:3,byteInBlock:44,traceIndex:3,currentPhysical:4,diskReads:1,targetRead:false,tableResident:false };
const hierarchy = { type: COURSE_ASSET_STATE,topic:"storage-hierarchy",visible:true,mode:"first",step:1,
  selectedLevel:"disk",residentLevels:["disk","memory"],route:["disk","memory","cache","register"],cpuReady:false };
afterEach(() => { document.body.replaceChildren(); });
describe("public 3D asset scene state", () => {
  it('rejects mixed directions, false permits and extra or reused bridge identities',()=>{
    const s={type:COURSE_ASSET_STATE,topic:'bridge',visible:true,mode:'same',limit:3,inside:{SN:[1,2],NS:[]},
      owner:'SN',bridge:0,slots:{SN:1,NS:3},seq:2,notice:'同方向其余行人仍持有bridge。'};
    const parsed=parseCourseAssetState({...s,studentAnswer:'private'},'bridge');
    expect(parsed).toMatchObject({inside:{SN:[1,2],NS:[]}});expect(parsed).not.toHaveProperty('studentAnswer');
    for(const change of [{mode:'one'},{mode:'unknown'},{limit:6},{limit:0},{seq:1},{seq:1.5},
      {inside:{SN:[1,2],NS:[3]}},{inside:{SN:[1,1],NS:[]}},{inside:{SN:[2,1],NS:[]}},
      {owner:'NS'},{owner:null},{bridge:1},{slots:{SN:3,NS:3}},{notice:'x'.repeat(601)}])
      expect(parseCourseAssetState({...s,...change},'bridge')).toBeNull();
    expect(parsed!.topic==='bridge'&&parsed!.inside.SN).not.toBe(s.inside.SN);
    expect(parseCourseAssetState({...s,mode:'asym',slots:{SN:1,NS:1}},'bridge')).not.toBeNull();
  });
  it("rejects premature or duplicate module loads and strips unrelated lesson data",()=>{
    const s={type:COURSE_ASSET_STATE,topic:'linking-modes',visible:true,mode:'runtime',step:3,totalSteps:3,
      linkedTargets:['B'],residentModules:['A','B'],loadedUnits:7,loadCounts:{A:1,B:1,C:0},completed:true};
    expect(parseCourseAssetState({...s,history:['private']},'linking-modes')).not.toHaveProperty('history');
    for(const change of [{mode:'invalid'},{step:4},{totalSteps:2},{loadedUnits:10},{linkedTargets:['B','C']},
      {residentModules:['A','B','C']},{residentModules:['A','B','B']},{loadCounts:{A:1,B:2,C:0}},
      {loadCounts:{A:true,B:1,C:0}},{completed:false}])
      expect(parseCourseAssetState({...s,...change},'linking-modes')).toBeNull();
    const linkedOnly={...s,mode:'static',step:1,linkedTargets:['B','C'],residentModules:[],loadedUnits:0,loadCounts:{A:0,B:0,C:0},completed:false};
    expect(parseCourseAssetState(linkedOnly,'linking-modes')).toMatchObject({loadedUnits:0,residentModules:[]});
    expect(parseCourseAssetState({...linkedOnly,loadedUnits:9},'linking-modes')).toBeNull();
  });
  it("rejects early completion, premature running and wrong page copies in the fault lesson",()=>{
    const s={type:COURSE_ASSET_STATE,topic:'page-fault-interrupt',visible:true,mode:'single',step:3,totalSteps:5,
      pc:100,savedPC:100,pageFaults:1,processState:'就绪',residentPages:['A'],retried:0,completed:false,
      cpuPhase:'I/O完成通知已处理，等待调度',phase:'ready',activePage:'A'};
    expect(parseCourseAssetState({...s,history:['private']},'page-fault-interrupt')).toMatchObject({pc:100,processState:'就绪'});
    expect(parseCourseAssetState({...s,history:['private']},'page-fault-interrupt')).not.toHaveProperty('history');
    for(const change of [{pc:104},{savedPC:104},{processState:'运行'},{residentPages:['A','B']},{residentPages:['A','A']},
      {retried:1},{completed:true},{step:2},{totalSteps:99},{pageFaults:0},{activePage:'B'},{mode:'invalid'}])
      expect(parseCourseAssetState({...s,...change},'page-fault-interrupt')).toBeNull();
  });
  it("keeps the contiguous 512KB address space and drops unrelated learner fields", () => {
    const value=parseCourseAssetState({...part,studentAnswers:"private"},"partition-homework");
    expect(value).toMatchObject({step:5,segments:part.segments});
    expect(value).not.toHaveProperty("studentAnswers");
    for(const change of [{step:8},{segments:[]},{segments:[{kind:["OS"],start:0,end:126},...part.segments.slice(1)]},
      {segments:[{kind:"OS",start:0,end:128},...part.segments.slice(1)]},
      {segments:part.segments.map((v,i)=>i===2?{...v,start:377}:v)}]) {
      expect(parseCourseAssetState({...part,...change},"partition-homework")).toBeNull();
    }
  });
  it("requires real queue order and count conservation, including strict handshaking", () => {
    expect(parseCourseAssetState(buffer,"buffering-basics")).toMatchObject({queue:[1,2,3,4]});
    expect(parseCourseAssetState({...buffer,mode:"unbuffered",produced:1,queue:[1],capacity:1},"buffering-basics")).not.toBeNull();
    for(const change of [{produced:5},{queue:[4,3,2,1]},{capacity:1},{queue:[1,2,3,4,5]},
      {lastAction:"execute"},{waiting:"anything"},{step:99},{mode:"unbuffered"}]) {
      expect(parseCourseAssetState({...buffer,...change},"buffering-basics")).toBeNull();
    }
    expect(parseCourseAssetState(buffer,"partition-homework")).toBeNull();
  });
  it("uses only the current course iframe as sender", () => {
    const root=document.createElement("section"), own=document.createElement("iframe"),other=document.createElement("iframe");
    own.className=other.className="supplemental-html-demo";root.append(own);document.body.append(root,other);
    expect(ownCourseAssetFrame(root,own.contentWindow)).toBe(own.contentWindow);
    expect(ownCourseAssetFrame(root,other.contentWindow)).toBeNull();
    expect(ownCourseAssetFrame(root,window)).toBeNull();
  });
  it("accepts only consistent paging facts and does not expose a premature result", () => {
    const clean=parseCourseAssetState({...paging,studentAnswers:"private"},"address-homework");
    expect(clean).toMatchObject({step:3,paging:paging.paging});expect(clean).not.toHaveProperty("studentAnswers");
    expect(parseCourseAssetState({...paging,step:4,result:16434},"address-homework")).toMatchObject({result:16434});
    for(const change of [{step:5},{pageSize:1024},{pageTable:[2,4,7,4]},{pageTable:[2,4,7,16]},
      {paging:{...paging.paging,offset:51}},{paging:{...paging.paging,frame:1}},{result:16434}]) {
      expect(parseCourseAssetState({...paging,...change},"address-homework")).toBeNull();
    }
    expect(parseCourseAssetState({...paging,mode:"segment",paging:null,step:2},"address-homework")).toMatchObject({mode:"segment",paging:null});
    expect(parseCourseAssetState({...paging,mode:"segment"},"address-homework")).toBeNull();
  });
  it("keeps linked-table lookup separate from target data I/O",()=>{
    expect(parseCourseAssetState(linked,"file-linked")).toMatchObject({currentPhysical:4,diskReads:1,targetRead:false});
    expect(parseCourseAssetState({...linked,targetRead:true,diskReads:2},"file-linked")).not.toBeNull();
    expect(parseCourseAssetState({...linked,tableResident:true,diskReads:0},"file-linked")).not.toBeNull();
    for(const change of [{diskReads:4},{byteInBlock:43},{targetLogical:4},{currentPhysical:3},{offset:2560},
      {chain:[5,7,14,10,4]},{traceIndex:1,currentPhysical:7,targetRead:true}])
      expect(parseCourseAssetState({...linked,...change},"file-linked")).toBeNull();
  });
  it("requires retained source copies and the cache-hit shortcut",()=>{
    expect(parseCourseAssetState(hierarchy,"storage-hierarchy")).toMatchObject({residentLevels:["disk","memory"]});
    expect(parseCourseAssetState({...hierarchy,mode:'hit',step:1,route:['cache','register'],residentLevels:['disk','memory','cache','register'],cpuReady:true},'storage-hierarchy')).not.toBeNull();
    for(const change of [{residentLevels:['memory']},{cpuReady:true},{step:4},{selectedLevel:'gpu'},
      {mode:'hit'},{route:['disk','register']},{residentLevels:['disk','disk']}])
      expect(parseCourseAssetState({...hierarchy,...change},'storage-hierarchy')).toBeNull();
  });
  it("accepts only conserved per-process and per-thread facts, stripping unrelated data",()=>{
    const value={type:COURSE_ASSET_STATE,topic:'process-thread',visible:true,step:2,selected:'P2',
      processes:{P:{shared:1,threads:{P1:{pc:0,stack:0},P2:{pc:0,stack:1}}},
        Q:{shared:0,threads:{Q1:{pc:0,stack:0},Q2:{pc:0,stack:0}}}},studentAnswers:'private'};
    const clean=parseCourseAssetState(value,'process-thread');expect(clean).toMatchObject({step:2,selected:'P2'});
    expect(clean).not.toHaveProperty('studentAnswers');
    for(const change of [{step:1},{selected:'P3'},{processes:{P:value.processes.P}},
      {processes:{...value.processes,Q:{shared:-1,threads:value.processes.Q.threads}}}])
      expect(parseCourseAssetState({...value,...change},'process-thread')).toBeNull();
  });
  it("rejects an invented I/O mover, premature memory count and missing CPU completion",()=>{
    const dma={type:COURSE_ASSET_STATE,topic:'io-control',visible:true,mode:'dma',step:3,totalSteps:5,
      cpuState:'做其他工作',transferBy:'DMA控制器',transferred:4,notification:'等待完成',completed:false};
    expect(parseCourseAssetState(dma,'io-control')).toMatchObject({transferred:4,transferBy:'DMA控制器'});
    for(const change of [{transferBy:'CPU'},{step:2},{completed:true},{notification:'无需CPU'},
      {transferred:5},{mode:'direct'},{cpuState:'处理中断'}])
      expect(parseCourseAssetState({...dma,...change},'io-control')).toBeNull();
    expect(parseCourseAssetState({...dma,step:4,cpuState:'处理完成',notification:'完成中断'},'io-control')).not.toBeNull();
  });
});
