import { afterEach, describe, expect, it } from "vitest";
import { FrontSide, Mesh, Raycaster, Vector3, type Object3D } from "three";
import type { ProcessThreadAssetState, ThreadId } from "../courseAssetBridge";
import { buildProcessThread } from "./processThreadModel";

const empty = ():ProcessThreadAssetState=>({topic:"process-thread",visible:true,selected:"P1",step:0,processes:{
  P:{shared:0,threads:{P1:{pc:0,stack:0},P2:{pc:0,stack:0}}},
  Q:{shared:0,threads:{Q1:{pc:0,stack:0},Q2:{pc:0,stack:0}}},
}});
const live:ReturnType<typeof buildProcessThread>[]=[];
function build(state=empty()){const model=buildProcessThread(state);live.push(model);return model;}
afterEach(()=>{for(const m of live.splice(0))m.dispose();});
function readouts(root:Object3D){
  const values:Record<string,number>={};
  root.traverse(node=>{if(node.userData.field)values[`${node.userData.owner}/${node.userData.field}`]=node.userData.value;});
  return values;
}
const part=(m:ReturnType<typeof build>,id:string)=>m.parts.get(id)!.object;
const active=(m:ReturnType<typeof build>)=>[...m.parts].filter(([key,part])=>key.startsWith("thread-")
  &&part.object.getObjectByName("Current thread / hooked bookmark")!.visible).map(([key])=>key);

describe("the ownership folios",()=>{
  it("keeps one shared store per process and a separate PC and stack for each of its own two threads",()=>{
    const m=build(),root=m.root;
    expect(root.children).toHaveLength(2);
    for(const owner of ["P","Q"]){
      const body=part(m,`process-${owner}`);
      const leafNames=[`${owner}1`,`${owner}2`];
      const stores: Object3D[]=[],branches:string[]=[];
      body.traverse(node=>{
        if(node.userData.field==="shared")stores.push(node);
        if(node.userData.sharedAccess){branches.push(node.userData.sharedAccess.thread);expect(node.userData.sharedAccess.process).toBe(owner);}
      });
      expect(stores).toHaveLength(1);expect(stores[0].userData.owner).toBe(owner);
      expect(branches.sort()).toEqual(leafNames);
      for(const id of leafNames)expect(readouts(part(m,`thread-${id}`))).toEqual({[`${id}/pc`]:0,[`${id}/stack`]:0});
    }
    expect(Object.keys(readouts(root))).toHaveLength(10);expect(active(m)).toEqual(["thread-P1"]);
  });

  it("view selection alone moves the bookmark, with no advance, write cue, or source changes",()=>{
    const initial=empty(),m=build(initial);const untouched=JSON.stringify(initial);
    let before=initial;
    for(const id of ["P2","Q2","P1","Q1"] as ThreadId[]){
      const after={...initial,selected:id};m.update(after);
      expect(m.transition?.(before,after)).toBeUndefined();expect(active(m)).toEqual([`thread-${id}`]);
      expect(m.bankLabels.at(-1)!.text).toContain(id);expect(Object.values(readouts(m.root)).every(v=>v===0)).toBe(true);before=after;
    }
    expect(JSON.stringify(initial)).toBe(untouched);
  });

  it("a P1 write changes one shared value visible from both P threads while Q remains separate",()=>{
    const initial=empty(),m=build(initial),after=structuredClone(initial);after.step=1;after.processes.P.shared=1;
    m.update(after);const sample=m.transition!(initial,after)!;sample(.30);
    expect(readouts(m.root)).toEqual({...readouts(build(initial).root),"P/shared":1});
    for(const who of ["P1","P2"])expect(m.parts.get(`thread-${who}`)!.detail).toContain("进程 P 的共享数据 1");
    for(const who of ["Q1","Q2"])expect(m.parts.get(`thread-${who}`)!.detail).toContain("进程 Q 的共享数据 0");
    const pCue=part(m,"process-P").getObjectByName("Write to shared data")!;
    const qCue=part(m,"process-Q").getObjectByName("Write to shared data")!;
    expect(pCue.visible).toBe(true);expect(qCue.visible).toBe(false);expect(pCue.position.x).toBeLessThan(0);
    sample(.96);expect(Math.abs(pCue.position.x)).toBeLessThan(.001);sample(1);expect(pCue.visible).toBe(false);
  });

  it("keeps PC advance and stack edit local and invalidates their callbacks on reset or a fast switch",()=>{
    const a=empty();a.selected="P2";const m=build(a),b=structuredClone(a);b.step=1;b.processes.P.threads.P2.pc=1;
    m.update(b);const run=m.transition!(a,b)!;run(.4);
    const pcMarker=part(m,"thread-P2").getObjectByName("PC advance marker")!;
    expect(pcMarker.visible).toBe(true);expect(part(m,"thread-P1").getObjectByName("PC advance marker")!.visible).toBe(false);
    expect(readouts(m.root)).toEqual({...readouts(build(a).root),"P2/pc":1});
    const c=structuredClone(b);c.step=2;c.processes.P.threads.P2.stack=1;m.update(c);
    const writeStack=m.transition!(b,c)!;writeStack(.5);run(.5);expect(pcMarker.visible).toBe(false);
    expect(readouts(m.root)).toEqual({...readouts(build(b).root),"P2/stack":1});
    const movement=part(m,"thread-P2").getObjectByName("Top record / edit movement")!;
    expect(movement.position.y).toBeGreaterThan(.1);
    m.setExplode(1);writeStack(1);expect(movement.position.length()).toBe(0);
    m.update(a);writeStack(.5);expect(movement.position.length()).toBe(0);expect(m.transition!(c,a)).toBeUndefined();
    const skipped=structuredClone(a);skipped.step=2;skipped.processes.P.threads.P2.pc=2;
    expect(m.transition!(a,skipped)).toBeUndefined();const wrong=structuredClone(a);wrong.step=1;wrong.processes.Q.threads.Q1.pc=1;
    expect(m.transition!(a,wrong)).toBeUndefined();
  });

  it("represents a full safe integer with printable digits and its accessible value",()=>{
    const state=empty();state.step=state.processes.P.threads.P1.stack=Number.MAX_SAFE_INTEGER;const m=build(state);
    const field=part(m,"thread-P1").getObjectByName("Private stack value")!;
    expect(field.children.filter(c=>c.visible).map(d=>d.name).join("")).toBe(String(Number.MAX_SAFE_INTEGER));
    expect(m.parts.get("thread-P1")!.detail).toContain(String(Number.MAX_SAFE_INTEGER));m.update(empty());
    expect(field.children.filter(c=>c.visible).map(d=>d.name)).toEqual(["0"]);
  });

  it("uses inward-facing single-sided surfaces inside each case and cradle",()=>{
    const m=build();m.root.updateMatrixWorld(true);
    for(const [member,meshName,height,halfX,halfZ] of [
      ["process-P","Continuous process boundary",.09,1.735,1.85],
      ["thread-P2","Open private-folio cradle",.04,.60,.77],
    ] as const){
      const mesh=part(m,member).getObjectByName(meshName) as Mesh;
      expect((Array.isArray(mesh.material)?mesh.material[0]:mesh.material).side).toBe(FrontSide);
      const origin=mesh.localToWorld(new Vector3(0,height,0));
      for(const [x,z,distance] of [[1,0,halfX],[-1,0,halfX],[0,1,halfZ],[0,-1,halfZ]]){
        const direction=new Vector3(x,0,z),hit=new Raycaster(origin,direction,0,distance+.055).intersectObject(mesh,false)[0];
        expect(hit,`${member} interior face ${x},${z}`).toBeDefined();
        expect(Math.abs(hit.distance-distance)).toBeLessThan(.035);
        expect(hit.face!.normal.dot(direction)).toBeLessThan(-.95);
      }
    }
    const bearing=part(m,"shared-P").getObjectByName("Through-bored yoke") as Mesh;
    const axis=bearing.localToWorld(new Vector3(.051,0,0));
    for(const direction of [new Vector3(0,1,0),new Vector3(0,-1,0),new Vector3(0,0,1),new Vector3(0,0,-1)]){
      const hit=new Raycaster(axis,direction,0,.19).intersectObject(bearing,false)[0];
      // The .022 bevel contracts the nominal .172 outline around the .149 axle sleeve.
      expect(hit).toBeDefined();expect(hit.distance).toBeGreaterThan(.149);expect(hit.distance).toBeLessThan(.152);
      expect(hit.face!.normal.dot(direction)).toBeLessThan(-.95);
    }
  });

  it("keeps all four PC readout areas clear at the overview and top directions, including the full exploded pose",()=>{
    const m=build();const yaw=.085;
    for(const opening of [0,.5,1]){
      m.setExplode(opening);m.root.updateMatrixWorld(true);
      const visible:Mesh[]=[];m.root.traverseVisible(o=>{if(o instanceof Mesh)visible.push(o);});
      for(const elevation of [.84,Math.PI/2])for(const id of ["P1","P2","Q1","Q2"]){
        const readout=part(m,`thread-${id}`).getObjectByName("Program counter")!;
        const view=new Vector3(Math.sin(yaw)*Math.cos(elevation),Math.sin(elevation),Math.cos(yaw)*Math.cos(elevation));
        for(const x of [-.158,0,.158])for(const z of [-.106,0,.106]){
          const point=readout.localToWorld(new Vector3(x,.001,z));
          const sight=new Raycaster(point.clone().addScaledVector(view,10),view.clone().negate(),.001,9.995);
          expect(sight.intersectObjects(visible,false)[0]?.object.name,`${id}, opening ${opening}, elevation ${elevation}, ${x},${z}`).toBeUndefined();
        }
      }
    }
  });
});
