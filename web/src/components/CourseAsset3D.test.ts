import { flushPromises, mount } from "@vue/test-utils";
import { nextTick } from "vue";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Box3, Camera, Mesh, MeshPhysicalMaterial, Object3D, Raycaster, Scene, TubeGeometry, Vector3 } from "three";
import {bridgeAssetKey,type BridgeAssetState,type BufferAssetState,type CourseAssetState,type HierarchyAssetState,type IoControlAssetState,type IoMode,type LinkedAssetState,type LinkingAssetState,type PageFaultAssetState,type PagingAssetState,type PartitionAssetState,type ProcessThreadAssetState,type StorageLevel} from "../courseAssetBridge";
import { buildCourseAsset } from "../visuals/courseAssetModels";
import { createCourseRenderer, defaultBenchCamera } from "../visuals/courseAssets3d";
import CourseAsset3D from "./CourseAsset3D.vue";

// Only the GL device and offscreen reflection prefilter are test doubles.
// Shapes, materials, projection, raycasting, bounds and presentation sampling
// below use Three itself.
const device = vi.hoisted(() => ({ renders: vi.fn(), dispose: vi.fn(), release: vi.fn(), create: vi.fn() }));
vi.mock("three", async importOriginal => {
  const three = await importOriginal<typeof import("three")>();
  return { ...three, WebGLRenderer: class {
    shadowMap = {}; debug = {}; constructor() { device.create(); }
    setClearColor() {} setDrawingBufferSize() {}
    render(scene: Scene, camera: Camera) { scene.updateMatrixWorld(true); camera.updateMatrixWorld(true); device.renders(scene, camera); }
    getContext() { return { isContextLost: () => false }; }
    dispose = device.dispose; forceContextLoss = device.release;
  }, PMREMGenerator: class { fromScene() { return { texture: new three.Texture(), dispose() {} }; } dispose() {} } };
});

const partition:PartitionAssetState={topic:"partition-homework",visible:true,step:5,segments:[
  {kind:"OS",start:0,end:126},{kind:"free",start:126,end:376},{kind:"J2",start:376,end:432},{kind:"free",start:432,end:512},
]};
const sixth:PartitionAssetState={...partition,step:6,segments:[
  partition.segments[0]!,{kind:"free",start:126,end:220},{kind:"J4",start:220,end:376},...partition.segments.slice(2),
]};
const buffer:BufferAssetState={topic:"buffering-basics",visible:true,step:0,mode:"buffered",produced:0,consumed:0,queue:[],capacity:4,waiting:null,lastAction:null};
const paging:PagingAssetState={topic:"address-homework",visible:true,mode:"paging",step:0,pageSize:4096,pageTable:[2,4,7,5],
  paging:{logical:4146,page:1,offset:50,frame:4,physical:16434},result:null};
const linked:LinkedAssetState={topic:"file-linked",visible:true,chain:[5,7,14,4,10],blockSize:512,offset:1580,targetLogical:3,
  byteInBlock:44,traceIndex:-1,currentPhysical:null,diskReads:0,targetRead:false,tableResident:false};
const hierarchy:HierarchyAssetState={topic:"storage-hierarchy",visible:true,mode:"first",step:0,selectedLevel:"disk",
  residentLevels:["disk"],route:["disk","memory","cache","register"],cpuReady:false};
const ioStart=(mode:IoMode):IoControlAssetState=>({topic:"io-control",visible:true,mode,step:0,totalSteps:mode==="direct"||mode==="interrupt"?8:5,
  cpuState:"待启动",transferBy:null,transferred:0,notification:"尚未",completed:false});
function dataStep(mode:IoMode,n:number):IoControlAssetState{
  const cpu=mode==="direct"||mode==="interrupt";
  return {...ioStart(mode),step:cpu?3+n:mode==="dma"?(n===0?2:3):1+n/2,transferred:n,
    cpuState:cpu?(n>0?"搬运数据":mode==="direct"?"反复查询":"处理中断"):mode==="channel"&&n===0?"启动":"做其他工作",
    transferBy:cpu?(n>0?"CPU":"—"):mode==="dma"?"DMA控制器":n?"I/O通道":"—",
    notification:mode==="direct"?(n?"查询已就绪":"查询发现就绪"):mode==="interrupt"?(n?"已收到通知":"收到中断"):mode==="dma"?"等待完成":n?"进行中":"尚未"};
}
const processInitial:ProcessThreadAssetState={topic:"process-thread",visible:true,step:0,selected:"P1",
  processes:{P:{shared:0,threads:{P1:{pc:0,stack:0},P2:{pc:0,stack:0}}},Q:{shared:0,threads:{Q1:{pc:0,stack:0},Q2:{pc:0,stack:0}}}}};
const blockedA:PageFaultAssetState={topic:"page-fault-interrupt",visible:true,mode:"single",step:2,totalSteps:5,pc:100,savedPC:100,
  pageFaults:1,processState:"阻塞",residentPages:[],retried:0,completed:false,cpuPhase:"等待外存I/O，CPU可调度别的进程",phase:"io",activePage:"A"};
const readyA:PageFaultAssetState={...blockedA,step:3,phase:"ready",processState:"就绪",residentPages:["A"],cpuPhase:"I/O完成通知已处理，等待调度"};
const retryA:PageFaultAssetState={...readyA,step:4,phase:"retry",retried:1,processState:"运行",cpuPhase:"重新执行PC100"};
const blockedB:PageFaultAssetState={...blockedA,mode:"double",step:6,totalSteps:9,activePage:"B",residentPages:["A"],pageFaults:2,retried:1};
const readyB:PageFaultAssetState={...blockedB,step:7,phase:"ready",processState:"就绪",residentPages:["A","B"],cpuPhase:"I/O完成通知已处理，等待调度"};
const boundary:PageFaultAssetState={...blockedA,mode:"external",step:1,totalSteps:3,phase:"boundary",pc:104,savedPC:null,pageFaults:0,activePage:null,
  processState:"运行",cpuPhase:"PC100已完成，进入指令边界"};
const linkEmpty:LinkingAssetState={topic:"linking-modes",visible:true,mode:"static",step:0,totalSteps:3,linkedTargets:[],residentModules:[],
  loadedUnits:0,loadCounts:{A:0,B:0,C:0},completed:false};
const linkOnly:LinkingAssetState={...linkEmpty,step:1,linkedTargets:["B","C"]};
const linkLoaded:LinkingAssetState={...linkOnly,step:2,residentModules:["A","B","C"],loadedUnits:9,loadCounts:{A:1,B:1,C:1}};
const emptyCrossing:BridgeAssetState={topic:"bridge",visible:true,mode:"same",limit:5,inside:{SN:[],NS:[]},owner:null,bridge:1,slots:{SN:5,NS:5},seq:20,notice:"空桥"};
const oneCrossing:BridgeAssetState={...emptyCrossing,inside:{SN:[21],NS:[]},owner:"SN",bridge:0,slots:{SN:4,NS:5},seq:21};
const clearedCrossing:BridgeAssetState={...emptyCrossing,seq:21};
afterEach(()=>{vi.clearAllMocks();vi.restoreAllMocks();vi.unstubAllGlobals();});

describe("machined course models",()=>{
  it("projects the admitted walker on phone/desktop and cancels stale bridge cues on bursts, rule changes and reduced motion",()=>{
    const view=createCourseRenderer(document.createElement("canvas"),emptyCrossing),pose={yaw:.22,elevation:.52,zoom:1};
    try{
      view.update(oneCrossing,true,100);view.update(oneCrossing,true,750);
      for(const [w,h] of [[348,335],[587,390],[924,500]])for(const elevation of [.52,Math.PI/2]){
        const f=view.frame(w!,h!,{...pose,elevation}),p=f.bridgeCue!;
        expect(p).toMatchObject({kind:"enter",direction:"SN",walker:21});
        expect(f.bridgePlayback).toMatchObject({key:bridgeAssetKey(oneCrossing),counts:{SN:1,NS:0},owner:"SN",bridge:0});
        for(const [i,a] of f.banks!.entries()){
          expect(a.x-a.width!/2).toBeGreaterThanOrEqual(7.99);expect(a.x+a.width!/2).toBeLessThanOrEqual(w!-7.99);
          expect(Math.abs(a.y-p.y)>20).toBe(true);
          for(const b of f.banks!.slice(i+1))expect(Math.abs(a.y-b.y)>25||Math.abs(a.x-b.x)>=(a.width!+b.width!)/2+8.99).toBe(true);
        }
      }
      view.update({...oneCrossing,notice:"反向被拒"},true,810);
      expect(view.frame(348,335,pose).bridgePlayback?.walker).toBe(21);
      view.update(clearedCrossing,true,865);expect(view.frame(348,335,pose).more).toBe(false);
      expect(view.frame(348,335,pose).parts.some(p=>p.id.startsWith("walker-"))).toBe(false);
      view.update(oneCrossing,false,1300);view.select("walker-21");view.update(clearedCrossing,true,2000);view.update(clearedCrossing,true,2700);
      expect(view.frame(348,335,pose).bridgeCue?.kind).toBe("exit");
      view.setExploded(true,true,2710);view.update(clearedCrossing,false,2790);
      const done=view.frame(348,335,{...pose,focusId:"walker-21"});expect(done.bridgePlayback).toBeNull();expect(done.selected).toBe("");expect(done.more).toBe(false);
      view.update(oneCrossing,true,3200);view.update({...emptyCrossing,seq:0,mode:"asym",limit:2,slots:{SN:2,NS:1}},true,3280);
      expect(view.frame(348,335,pose).bridgeCue).toBeUndefined();
    }finally{view.dispose();}
  });
  it("settles program-linking rewinds, rapid calls and mode changes and keeps phone labels inside the scene",()=>{
    const view=createCourseRenderer(document.createElement("canvas"),linkOnly),pose={yaw:.11,elevation:.94,zoom:1};
    try{
      view.update(linkLoaded,true,100);view.update(linkLoaded,true,860);
      for(const [w,h] of [[348,335],[587,390],[924,500]])for(const elevation of [.94,Math.PI/2]){
        const f=view.frame(w!,h!,{...pose,elevation}),cue=f.linkingCue!;
        expect(f.linkingPlayback?.kind).toBe("load");expect(f.banks!.map(b=>b.text)).toContain("执行映像 · 0 单位");
        for(const [i,a] of f.banks!.entries()){
          expect(a.x-a.width!/2).toBeGreaterThanOrEqual(7.99);expect(a.x+a.width!/2).toBeLessThanOrEqual(w!-7.99);
          for(const b of f.banks!.slice(i+1))expect(Math.abs(b.y-a.y)>25||Math.abs(b.x-a.x)>=(a.width!+b.width!)/2+8.99).toBe(true);
          expect(Math.abs(a.y-cue.y)>20).toBe(true);
        }
      }
      view.select("link-source-A");view.setExploded(true,true,900);view.update(linkLoaded,true,1100);
      expect(view.frame(348,335,{...pose,focusId:"link-source-A"}).selectionCorners).toBeTruthy();
      view.update(linkOnly,false,1110);let f=view.frame(348,335,pose);
      expect(f.more).toBe(false);expect(f.linkingPlayback).toBeNull();expect(f.linkingCue).toBeUndefined();
      view.update(linkLoaded,true,1500);view.update({...linkLoaded,step:3,completed:true},true,1610);
      f=view.frame(348,335,pose);expect(f.more).toBe(false);expect(f.banks!.map(b=>b.text)).toContain("执行映像 · 9 单位");
      view.update({...linkEmpty,mode:"runtime"},true,1900);f=view.frame(348,335,pose);
      expect(f.more).toBe(false);expect(f.banks!.map(b=>b.text)).toContain("执行映像 · 0 单位");
    }finally{view.dispose();}
  });
  it("retains both backing pages and docks only the requested copy at its anchored destination",()=>{
    const model=buildCourseAsset(blockedA);
    try{
      const nodes=model.root.getObjectsByProperty("type","Group"),mem=model.parts.get("fault-memory")!.object;
      const places=(kind:"sourcePage"|"residentPage")=>nodes.filter(n=>n.userData[kind]);
      const shown=()=>places("residentPage").filter(n=>n.scale.x===1).map(n=>n.userData.residentPage);
      const terminal=(id:string)=>nodes.find(n=>n.userData.terminal===id)!.getWorldPosition(new Vector3());
      for(const lift of [0,.5,1]){
        model.setExplode(lift);
        for(const [before,after,page] of [[blockedA,readyA,"A"],[blockedB,readyB,"B"]] as const){
          const stateCopy=JSON.stringify(after);model.update(after);const sample=model.transition!(before,after)!;
          sample(0);const f=model.faultInstrument!;
          expect(f.playback).toEqual({mode:after.mode,step:after.step,page});
          expect(f.cue!.object.getWorldPosition(new Vector3()).distanceTo(terminal("source-"+page))).toBeLessThan(1e-6);
          expect(shown()).toEqual(before.residentPages);expect(model.parts.get("fault-process")!.object.userData.processState).toBe("阻塞");
          expect(model.parts.get("fault-cpu")!.detail).toContain(before.cpuPhase);
          sample(.46);const route=nodes.find(n=>n.userData.route==="page-"+page)!;
          const path=((route.children[0] as Mesh).geometry as TubeGeometry).parameters.path;
          expect(f.cue!.object.getWorldPosition(new Vector3()).distanceTo(route.localToWorld(path.getPointAt(.5)))).toBeLessThan(1e-5);
          expect(places("sourcePage").every(n=>n.visible&&n.scale.x===1)).toBe(true);expect(shown()).toEqual(before.residentPages);
          expect(model.bankLabels.map(b=>b.text)).toContain("当前 PC 100");
          sample(.84);expect(mem.userData.residentPages).toEqual(after.residentPages);expect(shown()).toEqual(after.residentPages);
          expect(f.playback).toBeNull();expect(model.parts.get("fault-process")!.object.userData.processState).toBe("就绪");
          expect(model.root.getObjectByName("Live instruction address")!.userData.display).toBe("100");
          expect(model.root.getObjectByName("Saved return address")!.userData.display).toBe("100");
          sample(1);expect(f.cue).toBeNull();expect(JSON.stringify(after)).toBe(stateCopy);
        }
      }
      model.update(retryA);expect(model.parts.get("fault-process")!.object.userData.processState).toBe("运行");
      expect(model.root.getObjectByName("Live instruction address")!.userData.display).toBe("100");
      model.update({...retryA,step:5,pc:104,activePage:null,completed:true,phase:"complete"});
      expect(model.root.getObjectByName("Live instruction address")!.userData.display).toBe("104");
      expect(model.root.getObjectByName("Saved return address")!.userData.display).toBe("100");
    }finally{model.dispose();}
  });

  it("saves and returns 104 only after the external instruction boundary, with no page reading or blocking",()=>{
    const model=buildCourseAsset(boundary),handled:PageFaultAssetState={...boundary,step:2,savedPC:104,phase:"external",cpuPhase:"处理外部中断通知"};
    try{
      expect(model.root.getObjectByName("Saved return address")!.userData.display).toBe("-");
      const done:PageFaultAssetState={...handled,step:3,completed:true,phase:"complete",cpuPhase:"返回并执行PC104"};
      for(const [before,after,route] of [[boundary,handled,"interrupt"],[handled,done,"return"]] as const){
        model.update(after);const sample=model.transition!(before,after)!;sample(.4);
        expect(model.faultInstrument!.cue).toMatchObject({kind:"control",route,page:null});expect(model.faultInstrument!.playback).toBeNull();
        expect(model.parts.has("fault-memory")).toBe(false);expect(model.parts.has("fault-store")).toBe(false);
        expect(model.root.getObjectsByProperty("type","Group").filter(n=>n.userData.kind==="page").every(n=>!n.visible)).toBe(true);
        expect(model.root.getObjectByName("Live instruction address")!.userData.display).toBe("104");
        expect(model.root.getObjectByName("Saved return address")!.userData.display).toBe("104");
        expect(model.parts.get("fault-process")!.object.userData.processState).toBe("运行");sample(1);
      }
    }finally{model.dispose();}
  });

  it("keeps page annotations readable under projection and settles cancelled transfers on the newest snapshot",()=>{
    const view=createCourseRenderer(document.createElement("canvas"),blockedB),pose={yaw:.08,elevation:.96,zoom:1};
    try{
      view.update(readyB,true,10);view.update(readyB,true,690);
      for(const [w,h] of [[348,335],[587,390],[924,500]])for(const elevation of [.96,Math.PI/2]){
        const f=view.frame(w!,h!,{...pose,elevation}),cue=f.faultCue!;
        expect(cue.page).toBe("B");expect(f.faultPlayback?.page).toBe("B");expect(f.banks!.filter(b=>b.text==="内存 · A")).toHaveLength(1);
        for(const [i,a] of f.banks!.entries()){
          expect(a.x-a.width!/2).toBeGreaterThanOrEqual(7.99);expect(a.x+a.width!/2).toBeLessThanOrEqual(w!-7.99);
          for(const b of f.banks!.slice(i+1))expect(Math.abs(a.y-b.y)>25||Math.abs(a.x-b.x)>=(a.width!+b.width!)/2+8.99).toBe(true);
          expect(Math.abs(a.y-cue.y)>20).toBe(true);
        }
      }
      view.select("fault-resident-B");view.setExploded(true,true,700);view.update(readyB,true,850);
      expect(view.frame(348,335,{...pose,focusId:"fault-resident-B"}).selected).toBe("fault-resident-B");
      view.update(blockedB,false,860);let frame=view.frame(348,335,pose);
      expect(frame.faultCue).toBeUndefined();expect(frame.faultPlayback).toBeNull();expect(frame.more).toBe(false);
      view.update(readyB,true,1200);view.update(readyB,false,1250);frame=view.frame(348,335,pose);
      expect(frame.faultPlayback).toBeNull();expect(frame.banks!.find(b=>b.id==="fault-memory")!.text).toBe("内存 · A、B");
      view.update(blockedA,true,1600);view.update(readyA,true,1900);view.update(retryA,true,1980);frame=view.frame(348,335,pose);
      expect(frame.more).toBe(false);expect(frame.faultCue).toBeUndefined();expect(frame.banks!.map(b=>b.text)).toContain("保存 100 · P 运行");
      view.update(boundary,true,2200);frame=view.frame(348,335,{...pose,focusId:"fault-resident-B"});
      expect(frame.selected).toBe("");expect(frame.banks).toHaveLength(3);expect(frame.banks!.every(b=>Number.isFinite(b.x)&&Number.isFinite(b.y))).toBe(true);
    }finally{view.dispose();}
  });

  it("keeps the external return trace and both label dots outside the PC readout glass",()=>{
    const state:PageFaultAssetState={...boundary,step:3,savedPC:104,phase:"complete",completed:true,cpuPhase:"返回并执行PC104"};
    const view=createCourseRenderer(document.createElement("canvas"),state);
    try{
      for(const [width,height] of [[348,335],[587,390],[924,500]])for(const elevation of [.96,Math.PI/2]){
        const w=width!,h=height!,frame=view.frame(w,h,{yaw:elevation===Math.PI/2?0:.08,elevation,zoom:1});
        const [scene,camera]=device.renders.mock.calls.at(-1)! as [Scene,Camera];
        const project=(v:Vector3)=>{v.project(camera);return {x:(1+v.x)*w/2,y:(1-v.y)*h/2};};
        const regions=["Live instruction address","Saved return address"].map(id=>{
          const face=scene.getObjectByName(id)!.getObjectByName("Recessed reading face") as Mesh;
          face.geometry.computeBoundingBox();const box=face.geometry.boundingBox!,corners=[];
          for(const x of [box.min.x,box.max.x])for(const y of [box.min.y,box.max.y])for(const z of [box.min.z,box.max.z])
            corners.push(project(face.localToWorld(new Vector3(x,y,z))));
          return [Math.min(...corners.map(v=>v.x)),Math.max(...corners.map(v=>v.x)),Math.min(...corners.map(v=>v.y)),Math.max(...corners.map(v=>v.y))];
        });
        const outside=(x:number,y:number,margin:number)=>regions.every(([left,right,top,bottom])=>x<left!-margin||x>right!+margin||y<top!-margin||y>bottom!+margin);
        for(const tag of frame.banks!.filter(b=>b.id==="fault-pc"||b.id==="fault-saved"))expect(outside(tag.tipX,tag.tipY,2)).toBe(true);
        const route=scene.getObjectByName("return")!,mesh=route.children[0] as Mesh;
        for(const p of (mesh.geometry as TubeGeometry).parameters.path.getSpacedPoints(80)){
          const q=project(mesh.localToWorld(p));expect(outside(q.x,q.y,1)).toBe(true);
        }
      }
    }finally{view.dispose();}
  });
  it("delivers each source event as one complete unit or block through its actual mover at all explosion positions",()=>{
    const model=buildCourseAsset(ioStart("direct"));
    const wires=model.root.getObjectsByProperty("type","Group").filter(o=>o.userData.wire);
    const terminals=model.root.getObjectsByProperty("type","Group").filter(o=>o.userData.terminal);
    const terminal=(id:string)=>terminals.find(o=>o.userData.terminal===id)!.getWorldPosition(new Vector3());
    const shown=()=>model.root.getObjectsByProperty("type","Mesh").filter(o=>o.userData.unit&&o.scale.x===1).length;
    try{
      for(const mode of ["direct","interrupt","dma","channel"] as const)for(const lift of [0,.5,1]){
        let before=dataStep(mode,0);
        const counts=mode==="dma"?[4]:mode==="channel"?[2,4]:[1,2,3,4];
        const role=mode==="direct"||mode==="interrupt"?"cpu":mode;
        model.setExplode(lift);model.update(before);
        for(const count of counts){
          const after=dataStep(mode,count);model.update(after);
          expect(wires.filter(w=>w.visible&&w.userData.active).map(w=>w.userData.wire)).toEqual([role+"-in",role+"-out"]);
          if(role!=="cpu"){
            const cpu=new Box3().setFromObject(model.parts.get("io-cpu")!.object);
            for(const w of wires.filter(w=>w.visible&&w.userData.kind==="data")){
              const curve=((w.children[0] as Mesh).geometry as TubeGeometry).parameters.path;
              for(const p of curve.getSpacedPoints(45))expect(p.x<cpu.min.x||p.x>cpu.max.x||p.z<cpu.min.z||p.z>cpu.max.z).toBe(true);
            }
          }
          const sample=model.transition!(before,after)!;sample(0);const io=model.ioInstrument!;
          expect(io.playback).toEqual({mode,step:after.step,delivered:before.transferred});expect(shown()).toBe(before.transferred);
          expect(io.cue!.units).toBe(count-before.transferred);
          expect(io.cue!.object.getWorldPosition(new Vector3()).distanceTo(terminal("deviceData"))).toBeLessThan(1e-6);
          sample(.50);expect(io.cue!.stage).toBe("actor");
          expect(io.cue!.object.getWorldPosition(new Vector3()).distanceTo(terminal(role+"Data"))).toBeLessThan(1e-6);
          sample(.75);expect(shown()).toBe(before.transferred);expect(io.playback?.delivered).toBe(before.transferred);
          sample(.86);expect(shown()).toBe(count);expect(io.playback).toBeNull();
          expect(io.cue!.object.getWorldPosition(new Vector3()).distanceTo(terminal("memoryData"))).toBeLessThan(1e-6);
          sample(1);expect(io.cue).toBeNull();expect(io.playback).toBeNull();before=after;
        }
      }
    }finally{model.dispose();}
  });

  it("distinguishes CPU polling, readiness interrupts, a programmed channel and the final completion notification",()=>{
    const model=buildCourseAsset(ioStart("direct"));
    try{
      const play=(a:IoControlAssetState,b:IoControlAssetState)=>{model.update(b);return model.transition!(a,b);};
      const one:IoControlAssetState={...ioStart("direct"),step:1,cpuState:"启动",transferBy:"—"};
      const poll={...one,step:2,cpuState:"反复查询",notification:"未就绪"};
      const sample=play(one,poll)!;sample(.25);expect(model.ioInstrument!.cue).toMatchObject({wire:"cpu-command",text:"查询",units:0});
      sample(.70);expect(model.ioInstrument!.cue).toMatchObject({wire:"cpu-notice",text:"查询结果",kind:"control"});
      const waiting={...ioStart("interrupt"),step:2,cpuState:"做其他工作",transferBy:"—",notification:"等待设备"} as IoControlAssetState;
      expect(play({...one,mode:"interrupt"},waiting)).toBeUndefined();
      play(waiting,dataStep("interrupt",0))!(.5);expect(model.ioInstrument!.cue).toMatchObject({kind:"notice",text:"中断",wire:"cpu-notice"});
      for(const mode of ["dma","channel"] as const){
        play(ioStart(mode),{...one,mode,totalSteps:5})!(.5);expect(model.ioInstrument!.cue!.wire).toBe(mode+"-command");
        const inbound=model.root.getObjectsByProperty("type","Group").find(o=>o.userData.wire===mode+"-command")!;
        expect(inbound.userData.source).toBe("cpuControl");expect(inbound.userData.target).toBe(mode==="dma"?"dmaControl":"channelProgram");
        const before=dataStep(mode,4),complete={...before,step:4,cpuState:"处理完成",notification:mode==="dma"?"完成中断":"完成通知"};
        play(before,complete)!(.60);
        expect(model.ioInstrument!.cue).toMatchObject({kind:"notice",units:0,wire:mode+"-notice"});
        expect(model.bankLabels.map(b=>b.text)).toContain("CPU · 处理完成");expect(model.bankLabels.map(b=>b.text)).toContain("内存 4/4");
        expect(model.parts.has("io-channel-program")).toBe(mode==="channel");expect(model.parts.has("io-dma")).toBe(mode==="dma");
        expect(model.parts.has("io-channel-engine")).toBe(mode==="channel");
      }
    }finally{model.dispose();}
  });

  it("cancels I/O bursts, reduced motion and rewinds and keeps the projected cue separate from the module annotations",()=>{
    const start=dataStep("dma",0),view=createCourseRenderer(document.createElement("canvas"),start),after=dataStep("dma",4);
    const pose={yaw:.105,elevation:.93,zoom:1},frame=()=>view.frame(348,335,pose);
    try{
      view.update(after,true,100);expect(frame().ioPlayback?.delivered).toBe(0);
      view.update(after,true,780);view.select("io-dma");expect(frame().ioCue?.stage).toBe("actor");
      for(const [w,h] of [[348,335],[587,390],[924,500]])for(const elevation of [.93,Math.PI/2]){
        const f=view.frame(w!,h!,{...pose,elevation}),p=f.ioCue!;
        expect(f.banks).toHaveLength(4);expect(p.kind).toBe("data");expect(p.units).toBe(4);
        // The rendered inner span needs 73 px for “DMA 控制器”; the label's chrome consumes 12 px.
        expect(f.banks!.find(b=>b.id==="io-dma")!.width!-12).toBeGreaterThanOrEqual(73);
        for(const [i,a] of f.banks!.entries()){
          expect(a.x-a.width!/2).toBeGreaterThanOrEqual(7.99);expect(a.x+a.width!/2).toBeLessThanOrEqual(w!-7.99);
          expect(Math.abs(a.y-p.y)>20).toBe(true);
          for(const b of f.banks!.slice(i+1))expect(Math.abs(b.y-a.y)>25||Math.abs(b.x-a.x)>=(b.width!+a.width!)/2+8.99).toBe(true);
        }
      }
      view.update(start,true,840);expect(frame().ioCue).toBeUndefined();expect(frame().ioPlayback).toBeNull();expect(frame().more).toBe(false);
      view.update(after,true,1200);view.setExploded(true,true,1210);view.update(after,true,1350);
      expect(frame().ioCue?.kind).toBe("data");view.update(after,false,1400);expect(frame().more).toBe(false);expect(frame().ioPlayback).toBeNull();
      expect(frame().banks!.find(b=>b.id==="io-memory")!.text).toBe("内存 4/4");
      view.update(dataStep("channel",0),true,1750);expect(frame().selected).toBe("");expect(frame().ioCue).toBeUndefined();
      const removedFocus=view.frame(348,335,{...pose,focusId:"io-dma"});
      expect(removedFocus.banks?.every(b=>Number.isFinite(b.x)&&Number.isFinite(b.y))).toBe(true);
      expect(removedFocus.parts.map(p=>p.id)).not.toContain("io-dma");
      view.update(dataStep("channel",2),true,2000);view.update(dataStep("channel",4),true,2090);
      expect(frame().more).toBe(false);expect(frame().banks!.find(b=>b.id==="io-memory")!.text).toBe("内存 4/4");
    }finally{view.dispose();}
  });

  it("reuses I/O geometry throughout a transfer and releases changed guides and fixed hardware exactly once",()=>{
    const model=buildCourseAsset(ioStart("channel")),tracked=new Map<object,number>();
    const track=(item:Mesh["geometry"]|MeshPhysicalMaterial)=>{
      if(tracked.has(item))return;tracked.set(item,0);
      item.addEventListener("dispose",()=>tracked.set(item,tracked.get(item)!+1));
    };
    const capture=()=>model.root.traverse(o=>{if(o instanceof Mesh){
      track(o.geometry);for(const m of Array.isArray(o.material)?o.material:[o.material])track(m as MeshPhysicalMaterial);
    }});
    capture();const wire=model.root.getObjectsByProperty("type","Group").find(o=>o.userData.wire==="channel-in")!;
    const path=wire.children[0] as Mesh,first=path.geometry;
    const before=dataStep("channel",0),next=dataStep("channel",2);
    model.update(next);capture();const sample=model.transition!(before,next)!;
    sample(0);sample(.42);sample(.68);expect(path.geometry).toBe(first);expect(tracked.get(first)).toBe(0);
    model.setExplode(.5);expect(tracked.get(first)).toBe(1);const middle=path.geometry;capture();
    model.setExplode(.5);expect(path.geometry).toBe(middle);
    sample(.90);model.update(ioStart("direct"));sample(.2);
    expect(model.ioInstrument!.cue).toBeNull();expect(model.parts.has("io-channel-program")).toBe(false);
    capture();model.dispose();expect([...tracked.values()].every(n=>n===1)).toBe(true);
  });
  it("loads the entire link table once, traces in memory and marks exactly the final physical block and byte",()=>{
    const model=buildCourseAsset(linked);
    try{
      const table=model.root.getObjectByName("Resident table / complete removable assembly")!;
      const title=()=>model.bankLabels.find(b=>b.id==="link-table")!.text;
      expect(table.visible).toBe(false);expect(title()).toBe("链接表待载入内存");
      let last=linked;
      const diskPlaces=linked.chain.map(id=>model.parts.get("block-"+id)!.object.position.clone());
      for(let i=0;i<=3;i++){
        const next={...linked,traceIndex:i,currentPhysical:linked.chain[i]!,diskReads:1};
        model.update(next);const move=model.transition!(last,next);
        expect(move).toBeTypeOf("function");move!(0);move!(.5);move!(1);
        expect(table.visible).toBe(true);expect(model.parts.has("link-10")).toBe(true);
        expect(title()).toBe("表内当前块"+linked.chain[i]);
        expect(model.datums[0]!.tip.visible).toBe(false);
        linked.chain.forEach((id,j)=>{
          const block=model.parts.get("block-"+id)!.object;
          expect(block.userData.dataRead).toBe(false);expect(block.position.distanceTo(diskPlaces[j]!)).toBe(0);
        });
        last=next;
      }
      const read={...last,targetRead:true,diskReads:2};model.update(read);
      const cursor=model.datums[0]!,block=model.parts.get("block-4")!.object;
      expect(cursor.tip.parent).toBe(block);expect(cursor.tip.visible).toBe(true);
      expect((cursor.tip.position.x-block.userData.byteOrigin)/block.userData.byteSpan).toBeCloseTo(44/512,10);
      expect(linked.chain.filter(i=>model.parts.get("block-"+i)!.object.userData.dataRead)).toEqual([4]);
      model.update({...linked,tableResident:true});expect(table.visible).toBe(true);expect(title()).toBe("内存链接表");
      const warm={...linked,tableResident:true,traceIndex:0,currentPhysical:5};
      expect(model.transition!({...linked,tableResident:true},warm)).toBeUndefined();
      model.update({...linked,offset:2559,targetLogical:4,byteInBlock:511,traceIndex:4,currentPhysical:10,diskReads:1,tableResident:true,targetRead:true});
      expect(cursor.tip.parent).toBe(model.parts.get("block-10")!.object);
      expect((cursor.tip.position.x-block.userData.byteOrigin)/block.userData.byteSpan).toBeCloseTo(511/512,10);
      model.update(linked);expect(table.visible).toBe(false);expect(cursor.tip.visible).toBe(false);
    }finally{model.dispose();}
  });

  it("moves a single packet on each directed 3D curve, holding its new copy until arrival",()=>{
    const model=buildCourseAsset(hierarchy);
    try{
      const levels:StorageLevel[]=["disk","memory","cache","register"];
      const resident=()=>levels.filter(level=>model.bankLabels.find(b=>b.level===level)?.resident);
      const anchor=(level:StorageLevel)=>model.bankLabels.find(b=>b.level===level)!.anchor.getWorldPosition(new Vector3());
      const edges=model.root.getObjectsByProperty("type","Group").filter(o=>o.userData.source);
      expect(edges.map(e=>[e.userData.source,e.userData.target])).toEqual([["disk","memory"],["memory","cache"],["cache","register"]]);
      expect(model.root.getObjectsByProperty("type","Mesh").some(o=>/Data token|sample socket|two-window/i.test(o.name))).toBe(false);
      for(const lift of [0,.5,1]){
        model.setExplode(lift);model.update(hierarchy);let before=hierarchy;
        for(const step of [1,2,3]){
          const source=levels[step-1]!,target=levels[step]!;
          const after={...hierarchy,step,residentLevels:levels.slice(0,step+1),cpuReady:step===3};
          model.update(after);const sample=model.transition!(before,after)!;
          const route=edges[step-1]!,mesh=route.getObjectByName("Directed route centreline") as Mesh;
          const vertices=mesh.geometry.getAttribute("position"),points:Vector3[]=[];
          for(let i=0;i<vertices.count;i+=8){
            const p=new Vector3();
            for(let j=i;j<i+8;j++)p.add(new Vector3().fromBufferAttribute(vertices,j));
            points.push(mesh.localToWorld(p.multiplyScalar(1/8)));
          }
          const pending=levels.slice(0,step);sample(0);
          expect(resident()).toEqual(pending);expect(model.copyFlow!.playback).toEqual({mode:"first",step,target});
          expect(model.copyFlow!.marker!.object.getWorldPosition(new Vector3()).distanceTo(anchor(source))).toBeLessThan(1e-6);
          expect(points[0]!.distanceTo(anchor(source))).toBeLessThan(1e-5);
          expect(points.at(-1)!.distanceTo(anchor(target))).toBeLessThan(1e-5);
          sample(.48);const marker=model.copyFlow!.marker!;
          expect(marker.phase).toBe("transit");expect(marker.progress).toBeCloseTo(.5,8);
          expect(marker.object.getWorldPosition(new Vector3()).distanceTo(points[40]!)).toBeLessThan(1e-5);
          expect(resident()).toEqual(pending);expect(model.parts.get(target)!.detail).toContain("正在接收 D");
          expect(edges.filter(e=>e.userData.active)).toEqual([route]);
          expect(edges.filter(e=>e.getObjectByName("Finite luminous trace")!.visible)).toEqual([route]);
          if(source==="cache"){
            const die=model.parts.get("cpu-die")!.object;
            for(const p of points){die.worldToLocal(p);expect(Math.abs(p.x)).toBeLessThan(.875);expect(Math.abs(p.z)).toBeLessThan(.54);}
          }
          sample(.86);expect(model.copyFlow!.marker!.object.getWorldPosition(new Vector3()).distanceTo(anchor(target))).toBeLessThan(1e-6);
          expect(resident()).toEqual(levels.slice(0,step+1));expect(model.copyFlow!.playback).toBeNull();
          sample(1);expect(model.copyFlow!.marker).toBeNull();expect(route.getObjectByName("Finite luminous trace")!.visible).toBe(false);
          before=after;
        }
      }
      const hit:HierarchyAssetState={...hierarchy,mode:"hit",selectedLevel:"cache",route:["cache","register"],residentLevels:levels.slice(0,3)};
      model.update(hit);
      expect(edges.filter(e=>e.visible).map(e=>e.userData.source)).toEqual(["cache"]);
      const ready={...hit,step:1,cpuReady:true,residentLevels:levels};
      model.update(ready);const copy=model.transition!(hit,ready)!;copy(.4);
      model.setExplode(.5);expect(model.copyFlow!.marker!.phase).toBe("transit");
      expect(resident()).toEqual(levels.slice(0,3));model.update(hierarchy);copy(1);
      expect(model.copyFlow!.marker).toBeNull();expect(resident()).toEqual(["disk"]);
    }finally{model.dispose();}
  });

  it("settles interruption, rewind, mode change and reduced motion on the newest state without a lingering packet",()=>{
    const view=createCourseRenderer(document.createElement("canvas"),hierarchy),pose=defaultBenchCamera();
    try{
      const first:HierarchyAssetState={...hierarchy,step:1,residentLevels:["disk","memory"]};
      const second:HierarchyAssetState={...first,step:2,residentLevels:["disk","memory","cache"]};
      const complete:HierarchyAssetState={...second,step:3,cpuReady:true,residentLevels:["disk","memory","cache","register"]};
      const f=()=>view.frame(348,335,pose);
      view.update(first,true,20);expect(f().packet?.phase).toBe("departure");
      view.update(first,true,700);expect(f().packet?.phase).toBe("transit");expect(f().banks!.find(b=>b.level==="memory")!.resident).toBe(false);
      view.update(second,true,800);expect(f().more).toBe(false);expect(f().packet).toBeUndefined();expect(f().copyPlayback).toBeNull();
      view.update(complete,true,880);expect(f().banks!.filter(b=>b.resident)).toHaveLength(4);expect(f().more).toBe(false);
      view.update(hierarchy,true,1000);expect(f().banks!.filter(b=>b.resident).map(b=>b.level)).toEqual(["disk"]);
      view.update(first,true,1400);view.update(first,true,2000);expect(f().more).toBe(true);
      view.update(first,false,2010);expect(f().more).toBe(false);expect(f().packet).toBeUndefined();
      const hit:HierarchyAssetState={...hierarchy,mode:"hit",route:["cache","register"],residentLevels:["disk","memory","cache"]};
      view.update(second,true,2900);expect(f().more).toBe(true);view.update(hit,true,3200);expect(f().more).toBe(false);
      const ready={...hit,step:1,cpuReady:true,residentLevels:complete.residentLevels};
      view.update(ready,true,3500);expect(f().copyPlayback?.target).toBe("register");
      view.update(ready,true,3500+1520*.86);expect(f().copyPlayback).toBeNull();expect(f().banks!.filter(b=>b.resident)).toHaveLength(4);
      view.update(ready,true,5020);expect(f().more).toBe(false);expect(f().packet).toBeUndefined();
    }finally{view.dispose();}
  });

  it("keeps the moving cue identifiable in the overview and top view while the CPU close-up stays on its hardware bounds",()=>{
    const view=createCourseRenderer(document.createElement("canvas"),hierarchy);
    const first:HierarchyAssetState={...hierarchy,step:1,residentLevels:["disk","memory"]};
    const focus={yaw:.115,elevation:.88,zoom:1,focusId:"cpu-die"};
    try{
      view.frame(348,335,focus);
      const [scene,camera]=device.renders.mock.calls.at(-1)! as [Scene,Camera];
      const origin=camera.position.clone(),rotation=camera.quaternion.clone();
      view.update(first,true,100);view.update(first,true,830);
      const closeup=view.frame(348,335,focus);
      expect(closeup.copyPlayback?.target).toBe("memory");expect(closeup.packet).toBeUndefined();
      expect(camera.position.distanceTo(origin)).toBeLessThan(1e-8);expect(camera.quaternion.angleTo(rotation)).toBeLessThan(1e-6);
      for(const [w,h] of [[348,335],[587,390],[924,500]]){
        for(const elevation of [.88,Math.PI/2]){
          const frame=view.frame(w!,h!,{yaw:.115,elevation,zoom:1}),p=frame.packet!;
          expect(p.phase).toBe("transit");
          const projected=scene.getObjectByName("Data pulse / transient teaching cue")!.getWorldPosition(new Vector3()).project(camera);
          expect(p.tipX).toBeCloseTo((1+projected.x)*w!/2,6);expect(p.tipY).toBeCloseTo((1-projected.y)*h!/2,6);
          for(const b of frame.banks!)expect(Math.abs(p.x-b.x)>=(17+b.width!)/2||Math.abs(p.y-b.y)>=(15+25)/2).toBe(true);
        }
      }
      view.setExploded(true,true,900);view.update(first,true,1040);
      expect(view.frame(348,335,{yaw:0,elevation:1.1,zoom:1}).packet?.phase).toBe("transit");
      view.update(first,false,1050);
      expect(view.frame(348,335,focus).more).toBe(false);
    }finally{view.dispose();}
  });

  it("has a mechanically keyed two-sided DDR4 board with an uninterrupted cutout and eight independent FBGA carriers",()=>{
    const model=buildCourseAsset(hierarchy);
    try{
      model.root.updateMatrixWorld(true);
      expect(model.root.children.filter(node=>!node.userData.presentationOnly)).toHaveLength(3);
      const board=model.root.getObjectByName("Glass epoxy milled perimeter and retention holes") as Mesh;
      const dimm=model.parts.get("memory")!.object;
      board.geometry.computeBoundingBox();
      const size=board.geometry.boundingBox!.getSize(new Vector3());
      expect(size.x).toBeCloseTo(133.35,3);expect(size.y).toBeCloseTo(31.25,3);expect(size.z).toBeCloseTo(1.10,4);
      function hits(x:number,y:number){
        const origin=dimm.localToWorld(new Vector3(x,y,3)),direction=new Vector3(0,0,-1).transformDirection(dimm.matrixWorld);
        return new Raycaster(origin,direction).intersectObject(board,false).length>0;
      }
      expect(hits(5.55,-14.6)).toBe(false);expect(hits(3.9,-14.6)).toBe(true);expect(hits(7.2,-14.6)).toBe(true);
      for(const side of [-1,1]){
        expect(hits(side*66,-6.2)).toBe(false);expect(hits(side*66,-8.65)).toBe(true);
      }
      expect([...model.parts.keys()].filter(id=>id.startsWith("dram-"))).toHaveLength(8);expect(model.parts.has("spd")).toBe(true);
      for(const side of ["Front","Back"]){
        const bank=model.root.getObjectByName(side+" / 144 gold fingers") as Mesh;
        expect(bank.geometry.index!.count/36).toBe(144);
      }
    }finally{model.dispose();}
  });

  it("keeps four status labels within their exact CSS boxes at every inspected angle, including off-screen focussed levels",()=>{
    const complete:HierarchyAssetState={...hierarchy,step:3,cpuReady:true,residentLevels:["disk","memory","cache","register"]};
    const view=createCourseRenderer(document.createElement("canvas"),complete);
    try{
      for(const [w,h] of [[348,335],[650,410]]){
        for(const [yaw,elevation,focusId] of [[0,Math.PI/2,""],[.115,.88,""],[Math.PI,.12,""],[-2.31,-.82,"hdd-electronics"],[.2,.78,"cpu-die"]] as const){
          for(const amount of [false,true]){
            view.setExploded(amount,false,0);view.update(complete,false,4);
            view.select(focusId);
            const frame=view.frame(w!,h!,{yaw,elevation,zoom:1,focusId:focusId||undefined}),banks=frame.banks!;
            expect(banks.map(b=>b.level).sort()).toEqual(["cache","disk","memory","register"]);expect(banks.every(b=>b.resident)).toBe(true);
            if(focusId)expect(frame.selectionCorners).toBeTruthy();
            for(const [i,a] of banks.entries()){
              expect(a.x-a.width!/2).toBeGreaterThanOrEqual(7.99);expect(a.x+a.width!/2).toBeLessThanOrEqual(w!-7.99);
              expect(a.y-12.5).toBeGreaterThan(0);expect(a.y+12.5).toBeLessThan(h!);
              for(const b of banks.slice(i+1))expect(Math.abs(a.x-b.x)>=(a.width!+b.width!)/2+9.99||Math.abs(a.y-b.y)>25).toBe(true);
            }
            if(focusId==="cpu-die"){
              expect(banks.some(b=>b.linked===false)).toBe(true);
              expect(banks.filter(b=>b.inspected).map(b=>b.level).sort()).toEqual(["cache","register"]);
            }
          }
        }
      }
    }finally{view.dispose();}
  });

  it("presents the cast inner wall to rays in the HDD cavity from all four sides",()=>{
    const model=buildCourseAsset(hierarchy);
    try{
      model.root.updateMatrixWorld(true);
      const casting=model.parts.get("hdd-casting")!.object;
      const wall=casting.getObjectByName("Open perimeter wall with tapped cover holes")!;
      const origin=casting.localToWorld(new Vector3(0,.34,0));
      for(const direction of [new Vector3(0,0,-1),new Vector3(1,0,0),new Vector3(0,0,1),new Vector3(-1,0,0)]){
        direction.transformDirection(casting.matrixWorld);
        const hits=new Raycaster(origin,direction).intersectObject(wall,false);
        expect(hits.length).toBeGreaterThan(0);
        expect(hits[0]!.distance).toBeLessThan(1.94);
      }
    }finally{model.dispose();}
  });

  it("keeps selected epoxy and silicon finishes and releases all model geometry and finishes exactly once",()=>{
    const model=buildCourseAsset(hierarchy);
    const geometries=new Set<Mesh["geometry"]>(),materials=new Set<MeshPhysicalMaterial>();
    model.root.traverse(node=>{
      if(node instanceof Mesh){geometries.add(node.geometry);materials.add(node.material as MeshPhysicalMaterial);}
    });
    const disposed=new Map<object,number>();
    for(const item of [...geometries,...materials])item.addEventListener("dispose",()=>disposed.set(item,(disposed.get(item)??0)+1));
    const chip=model.root.getObjectByName("Matte epoxy package") as Mesh;
    const before=(chip.material as MeshPhysicalMaterial).color.clone();
    model.update({...hierarchy,step:3,residentLevels:["disk","memory","cache","register"],cpuReady:true});
    expect((chip.material as MeshPhysicalMaterial).color.equals(before)).toBe(true);
    model.dispose();
    expect(disposed.size).toBe(geometries.size+materials.size);expect([...disposed.values()].every(count=>count===1)).toBe(true);
    const view=createCourseRenderer(document.createElement("canvas"),hierarchy);
    try{
      view.frame(350,335,defaultBenchCamera());
      const [scene]=device.renders.mock.calls.at(-1)! as [Scene,Camera],face=scene.getObjectByName("Passivated silicon face") as Mesh;
      const original=face.material;
      view.select("cpu-die");const framed=view.frame(350,335,defaultBenchCamera());
      expect(framed.selectionCorners).toBeTruthy();expect(face.material).toBe(original);
    }finally{view.dispose();}
  });
  it("builds 4 logical plates, 16 frame plates and the given patch cords, revealing the same true offset only at its course steps",()=>{
    const model=buildCourseAsset(paging);
    try{
      expect([...model.parts.keys()].filter(id=>id.startsWith("page-"))).toHaveLength(4);
      expect([...model.parts.keys()].filter(id=>id.startsWith("frame-"))).toHaveLength(16);
      const cordGroup=model.root.getObjectByName("Page-table patch cords")!;
      const cords=()=>cordGroup.children.filter(n=>n.userData.destinationFrame!==undefined);
      expect(cords().map(n=>[n.userData.sourcePage,n.userData.destinationFrame])).toEqual([[0,2],[1,4],[2,7],[3,5]]);
      for(let step=0;step<=4;step++){
        model.update({...paging,step,result:step===4?16434:null});
        expect(model.bankLabels.map(b=>b.text)).toEqual([step>=2?"逻辑页 1":"逻辑页",step>=3?"物理页框 4":"物理页框"]);
        expect(model.datums.filter(d=>d.tip.visible).map(d=>d.id)).toEqual(step<2?[]:step===2?["logical"]:["logical","physical"]);
        expect(cords().filter(n=>n.userData.active).map(n=>n.userData.destinationFrame)).toEqual(step<3?[]:[4]);
        expect(model.parts.get("frame-4")!.detail.includes("16434")).toBe(step===4);
      }
      for(const lift of [0,1]){
        model.setExplode(lift);model.root.updateMatrixWorld(true);
        const vectors=model.datums.map(d=>{
          const tile=d.tip.parent!,origin=tile.userData.byteOrigin as number,length=tile.userData.byteSpan as number;
          const a=tile.localToWorld(new Vector3(origin,0,0)),e=tile.localToWorld(new Vector3(origin+length,0,0));
          const actual=d.tip.getWorldPosition(new Vector3()).sub(a),axis=e.sub(a);
          expect(actual.length()/axis.length()).toBeCloseTo(50/4096,10);
          expect(actual.clone().normalize().dot(axis.clone().normalize())).toBeCloseTo(1,10);
          return axis;
        });
        expect(vectors[0]!.distanceTo(vectors[1]!)).toBeLessThan(1e-10);
      }
      model.update({...paging,mode:"segment",step:0,paging:null});
      expect(model.bankLabels.map(b=>b.text)).toEqual(["逻辑页","物理页框"]);
      expect(model.datums.every(d=>!d.tip.visible)).toBe(true);
      expect(cords().some(n=>n.userData.active)).toBe(false);
    }finally{model.dispose();}
  });

  it("keeps the two 50 B callouts away from the physical numerals and ray-picks frame 4 at phone size",()=>{
    const view=createCourseRenderer(document.createElement("canvas"),{...paging,step:3});
    try{
      for(const elevation of [.91,Math.PI/2]){
        const w=328,h=263,frame=view.frame(w,h,{yaw:.11,elevation,zoom:1});
        expect(frame.offsets?.map(d=>d.text)).toEqual(["50 B","50 B"]);
        const [scene,camera]=device.renders.mock.calls.at(-1)! as [Scene,Camera];
        let frame4:Object3D|undefined;
        scene.traverse(o=>{
          if(o.name==="物理页框 4")frame4=o;
          if(!o.name.startsWith("Permanent numeral "))return;
          const point=o.getWorldPosition(new Vector3()).project(camera);
          const px=(1+point.x)*w/2,py=(1-point.y)*h/2;
          for(const tag of frame.offsets!)expect(Math.abs(tag.x-px)>=26||Math.abs(tag.y-py)>=15).toBe(true);
        });
        const engraved=frame4!.getObjectByName("Permanent numeral 4")!;
        const point=engraved.getWorldPosition(new Vector3()).project(camera);
        expect(view.pick((1+point.x)*w/2,(1-point.y)*h/2)).toBe("frame-4");
      }
    }finally{view.dispose();}
  });
  it("builds true-scale intervals and lifts them away from the fixed engraved address rule without moving J2 along X",()=>{
    const model=buildCourseAsset(partition);
    try{
      const lengths=partition.segments.map(block=>{
        const id=block.kind==="free"?"free-"+block.start:block.kind;
        const box=new Box3().setFromObject(model.parts.get(id)!.object);
        expect(box.max.z-box.min.z).toBeGreaterThan(1);
        expect(box.max.y-box.min.y).toBeGreaterThan(.11);
        expect(box.min.x).toBeCloseTo(-2.95+block.start*5.90/512,5);
        expect(box.max.x).toBeCloseTo(-2.95+block.end*5.90/512,5);
        return box.max.x-box.min.x;
      });
      expect(lengths.reduce((a,b)=>a+b)).toBeCloseTo(5.90);
      const j2=model.parts.get("J2")!.object,old=j2.getWorldPosition(new Vector3());
      const rule=model.root.getObjectByName("Permanent address numerals")!,rulerY=rule.getWorldPosition(new Vector3()).y;
      model.update(sixth);expect(model.parts.get("J2")!.object).toBe(j2);
      model.setExplode(1);const raised=j2.getWorldPosition(new Vector3());
      expect(raised.x).toBe(old.x);expect(raised.y-old.y).toBeCloseTo(.78);
      expect(rule.getWorldPosition(new Vector3()).y).toBe(rulerY);
    }finally{model.dispose();}
  });

  it("ray-picks the actual cassette, focuses the camera on it and restores the overview",()=>{
    const view=createCourseRenderer(document.createElement("canvas"),partition);
    try{
      const overview=defaultBenchCamera();view.frame(640,320,overview);
      const [scene,camera]=device.renders.mock.calls.at(-1)! as [Scene,Camera];
      let job:Object3D|undefined;scene.traverse(o=>{if(o.userData.partId==="J2")job=o;});
      const point=new Box3().setFromObject(job!).getCenter(new Vector3());point.y+=.1;point.project(camera);
      expect(view.pick((point.x+1)*320,(1-point.y)*160)).toBe("J2");
      view.select("J2");const before=camera.position.clone();
      const close=view.frame(640,320,{...overview,focusId:"J2"});
      expect(close.selected).toBe("J2");expect(close.pin!.x).toBeGreaterThan(100);expect(close.pin!.x).toBeLessThan(540);
      expect(camera.position.distanceTo(before)).toBeGreaterThan(1);
      view.frame(640,320,overview);expect(camera.position.distanceTo(before)).toBeLessThan(.00001);
    }finally{view.dispose();}
  });

  it("moves only successful queue operations, uses one solid per queued unit, and removes obsolete units on reset and mode change",()=>{
    const view=createCourseRenderer(document.createElement("canvas"),buffer);
    const pose=defaultBenchCamera();
    const sent:BufferAssetState={...buffer,step:1,produced:2,queue:[1,2],lastAction:"send"};
    try{
      view.update(sent,true,20);expect(view.frame(520,310,pose).more).toBe(true);
      const [scene]=device.renders.mock.calls.at(-1)! as [Scene,Camera];
      const first=scene.getObjectByName("Data unit 1")!,second=scene.getObjectByName("Data unit 2")!;
      const x=first.position.x;view.update(sent,true,260);expect(first.position.x).toBeGreaterThan(x);
      view.update(sent,true,520);const done=view.frame(520,310,pose);expect(done.more).toBe(false);
      expect(done.parts.filter(p=>p.id.startsWith("unit-")).map(p=>p.id)).toEqual(["unit-1","unit-2"]);
      expect(first.position.x).toBeGreaterThan(second.position.x);
      view.select("bank");
      for(const elevation of [pose.elevation,Math.PI/2]){
        const frame=view.frame(520,310,{...pose,elevation});
        const [,camera]=device.renders.mock.calls.at(-1)! as [Scene,Camera];
        for(const object of [first,second]){
          const bounds=new Box3().setFromObject(object);
          for(const x of [bounds.min.x,bounds.max.x])for(const z of [bounds.min.z,bounds.max.z]){
            const corner=new Vector3(x,bounds.max.y,z).project(camera);
            expect(frame.pin!.y).toBeLessThan((1-corner.y)*155);
          }
        }
      }
      const read:BufferAssetState={...sent,step:2,consumed:1,queue:[2],lastAction:"consume"};
      view.update(read,true,560);expect(view.frame(520,310,pose).more).toBe(true);expect(scene.getObjectByName("Data unit 1")).toBeUndefined();
      view.update(read,false,565);expect(view.frame(520,310,pose).more).toBe(false);
      view.update({...buffer,mode:"unbuffered",capacity:1},true,580);
      const reset=view.frame(520,310,pose);expect(reset.more).toBe(false);expect(reset.parts.map(p=>p.id)).toEqual(["cpu","device","bank"]);
      expect(scene.getObjectByName("Direct handoff / single socket")).toBeDefined();
      view.update({...buffer,mode:"unbuffered",capacity:1,waiting:"empty"},true,600);
      expect(view.frame(520,310,pose).more).toBe(false);
    }finally{view.dispose();}
  });
});

function observerHarness(initial:CourseAssetState=partition){
  let show=(v:boolean)=>{void v;};let number=0;
  const frames=new Map<number,FrameRequestCallback>();
  vi.spyOn(document,"hidden","get").mockReturnValue(false);
  vi.stubGlobal("IntersectionObserver",class{
    constructor(cb:(entries:{isIntersecting:boolean}[])=>void){show=value=>cb([{isIntersecting:value}]);}
    observe(){} disconnect(){}
  });
  vi.stubGlobal("ResizeObserver",class{observe(){}disconnect(){}});
  vi.stubGlobal("requestAnimationFrame",(callback:FrameRequestCallback)=>{frames.set(++number,callback);return number;});
  vi.stubGlobal("cancelAnimationFrame",(id:number)=>frames.delete(id));
  const wrapper=mount(CourseAsset3D,{props:{state:initial}});
  Object.defineProperties(wrapper.get(".bench-stage").element,{clientWidth:{value:620},clientHeight:{value:300}});
  async function paint(time=100){const batch=[...frames.values()];frames.clear();batch.forEach(fn=>fn(time));await nextTick();}
  return {wrapper,show:(v:boolean)=>show(v),frames,paint};
}
describe("optional WebGL instrument lifecycle",()=>{
  it("acknowledges new bridge keys including a static first frame and keeps rejection notices from replaying admission",async()=>{
    const {wrapper,show,paint,frames}=observerHarness(emptyCrossing);
    try{
      show(true);await flushPromises();await paint();expect(wrapper.emitted("bridge-playback")).toEqual([[null]]);
      await wrapper.setProps({state:oneCrossing});await paint(300);
      expect(wrapper.emitted("bridge-playback")!.at(-1)).toEqual([{key:bridgeAssetKey(oneCrossing),kind:"enter",direction:"SN",walker:21,counts:{SN:1,NS:0},owner:"SN",bridge:0}]);
      await wrapper.setProps({state:{...oneCrossing,notice:"方向未释放"}});await paint(500);expect(wrapper.emitted("bridge-playback")).toHaveLength(2);
      await paint(1900);expect(frames.size).toBe(0);expect(wrapper.emitted("bridge-playback")!.at(-1)).toEqual([null]);
      await wrapper.setProps({motion:false,state:clearedCrossing});await paint(2100);
      expect(wrapper.emitted("bridge-playback")!.slice(-2)).toEqual([[null],[null]]);
      await wrapper.setProps({motion:true,state:oneCrossing});await paint(2500);
      await wrapper.setProps({state:clearedCrossing});await paint(2800);show(false);
      expect(wrapper.emitted("bridge-playback")!.at(-1)).toEqual([null]);
      show(true);await flushPromises();await paint(3300);
      expect(wrapper.get('[data-bank-label="bridge-use"]').text()).toBe("空桥 · bridge 1");
    }finally{wrapper.unmount();}
  });
  it("acknowledges every first linking frame, even when consecutive results contain no playback",async()=>{
    const {wrapper,show,paint,frames}=observerHarness(linkEmpty);
    try{
      show(true);await flushPromises();await paint();expect(wrapper.emitted("linking-playback")).toEqual([[null]]);
      await wrapper.setProps({state:linkOnly,motion:false});await paint(300);
      await wrapper.setProps({state:linkLoaded});await paint(600);
      expect(wrapper.emitted("linking-playback")).toEqual([[null],[null],[null]]);
      expect(wrapper.get('[data-bank-label="link-img"]').text()).toBe("执行映像 · 9 单位");expect(frames.size).toBe(0);
      await wrapper.setProps({state:linkOnly,motion:true});await paint(950);
      await wrapper.setProps({state:linkLoaded});await paint(1200);
      expect(wrapper.emitted("linking-playback")!.at(-1)).toEqual([{mode:"static",step:2,kind:"load",modules:["A","B","C"]}]);
      expect(wrapper.get('[data-bank-label="link-img"]').text()).toBe("执行映像 · 0 单位");
      show(false);expect(wrapper.emitted("linking-playback")!.at(-1)).toEqual([null]);
      show(true);await flushPromises();await paint(1500);expect(wrapper.get('[data-bank-label="link-img"]').text()).toBe("执行映像 · 9 单位");
    }finally{wrapper.unmount();}
  });
  it("emits one page-fault receipt at departure and clears it at arrival, off-screen release or context loss",async()=>{
    const {wrapper,show,paint,frames}=observerHarness(blockedA);
    try{
      show(true);await flushPromises();await paint();await wrapper.setProps({state:readyA});await paint(200);
      expect(wrapper.emitted("fault-playback")).toEqual([[{mode:"single",step:3,page:"A"}]]);
      await paint(750);expect(wrapper.get("[data-fault-cue]").attributes("data-stage")).toBe("transit");expect(wrapper.props("state")).toEqual(readyA);
      await paint(1480);expect(wrapper.emitted("fault-playback")!.at(-1)).toEqual([null]);
      expect(wrapper.get('[data-bank-label="fault-saved"]').text()).toContain("P 就绪");
      await paint(1800);expect(frames.size).toBe(0);
      await wrapper.setProps({state:blockedB});await paint(2000);await wrapper.setProps({state:readyB});await paint(2300);
      show(false);expect(wrapper.emitted("fault-playback")!.slice(-2)).toEqual([[{mode:"double",step:7,page:"B"}],[null]]);
      show(true);await flushPromises();await paint(2700);expect(frames.size).toBe(0);
      await wrapper.setProps({state:blockedA});await paint(2900);await wrapper.setProps({state:readyA});await paint(3200);
      await wrapper.get("canvas").trigger("webglcontextlost");expect(wrapper.emitted("fault-playback")!.at(-1)).toEqual([null]);
    }finally{wrapper.unmount();}
  });
  it("requests only exact thread selections and publishes I/O delivery as presentation data",async()=>{
    const {wrapper,show,paint}=observerHarness(processInitial);
    try{
      show(true);await flushPromises();await paint();
      await wrapper.get("select").setValue("thread-P2");await paint(300);
      expect(wrapper.emitted("lesson-action")).toEqual([["P2"]]);expect(wrapper.props("state")).toEqual(processInitial);
      await wrapper.get("select").setValue("shared-Q");await paint(350);expect(wrapper.emitted("lesson-action")).toHaveLength(1);
      await wrapper.setProps({state:dataStep("channel",0)});await paint(400);
      await wrapper.setProps({state:dataStep("channel",2)});await paint(600);
      expect(wrapper.emitted("io-playback")).toEqual([[{mode:"channel",step:2,delivered:0}]]);
      await paint(1275);expect(wrapper.get("[data-io-cue]").attributes("data-stage")).toBe("actor");
      await paint(1810);expect(wrapper.emitted("io-playback")!.at(-1)).toEqual([null]);expect(wrapper.get('[data-bank-label="io-memory"]').text()).toBe("内存 2/4");
      expect(wrapper.emitted("copy-playback")).toBeUndefined();
    }finally{wrapper.unmount();}
  });
  it("reports presentation-only copies at the first and arrival frames, including release off-screen",async()=>{
    const {wrapper,show,frames,paint}=observerHarness(hierarchy);
    try{
      show(true);await flushPromises();await paint();
      const first:HierarchyAssetState={...hierarchy,step:1,residentLevels:["disk","memory"]};
      await wrapper.setProps({state:first});await paint(200);
      expect(wrapper.emitted("copy-playback")).toEqual([[{mode:"first",step:1,target:"memory"}]]);
      expect(wrapper.get("[data-copy-packet]").attributes("data-copy-packet")).toBe("departure");
      await paint(850);expect(wrapper.get("[data-copy-packet]").attributes("data-copy-packet")).toBe("transit");
      await paint(1600);expect(wrapper.emitted("copy-playback")!.at(-1)).toEqual([null]);
      expect(wrapper.get('[data-bank-label="level-memory"]').attributes("data-resident")).toBe("true");
      await paint(1800);expect(frames.size).toBe(0);expect(wrapper.find("[data-copy-packet]").exists()).toBe(false);
      await wrapper.setProps({state:{...first,step:2,residentLevels:["disk","memory","cache"]}});await paint(2100);
      show(false);expect(wrapper.emitted("copy-playback")!.slice(-2)).toEqual([[{mode:"first",step:2,target:"cache"}],[null]]);
    }finally{wrapper.unmount();}
  });
  it("builds on screen, renders on demand, disposes off screen, and reports context loss once",async()=>{
    const {wrapper,show,frames,paint}=observerHarness();
    expect(device.create).not.toHaveBeenCalled();show(true);await flushPromises();await paint();
    expect(device.create).toHaveBeenCalledOnce();expect(frames.size).toBe(0);
    await wrapper.get("select").setValue("J2");await paint();expect(wrapper.text()).toContain("[376, 432) KB");
    show(false);expect(device.release).toHaveBeenCalledOnce();
    await wrapper.setProps({state:sixth});expect(frames.size).toBe(0);
    show(true);await flushPromises();await paint();expect(device.create).toHaveBeenCalledTimes(2);
    await wrapper.get("canvas").trigger("webglcontextlost");await wrapper.get("canvas").trigger("webglcontextlost");
    expect(wrapper.emitted("unavailable")).toHaveLength(1);
    wrapper.unmount();expect(device.dispose).toHaveBeenCalledTimes(2);
  });
  it("bounds a hung visible import and discards a late arrival",async()=>{
    const normal=await import("../visuals/courseAssets3d");
    let start!:()=>void,finish!:()=>void;
    const entered=new Promise<void>(resolve=>{start=resolve;}),gate=new Promise<void>(resolve=>{finish=resolve;});
    vi.doMock("../visuals/courseAssets3d",async()=>{start();await gate;return normal;});
    vi.useFakeTimers({toFake:["setTimeout","clearTimeout"]});
    const {wrapper,show}=observerHarness();
    try{
      await vi.advanceTimersByTimeAsync(16_000);expect(wrapper.emitted("unavailable")).toBeUndefined();
      show(true);await entered;await vi.advanceTimersByTimeAsync(15_000);
      expect(wrapper.emitted("unavailable")).toHaveLength(1);
      finish();await vi.dynamicImportSettled();expect(device.create).not.toHaveBeenCalled();
    }finally{finish();wrapper.unmount();vi.useRealTimers();vi.doMock("../visuals/courseAssets3d",()=>normal);}
  });
});
