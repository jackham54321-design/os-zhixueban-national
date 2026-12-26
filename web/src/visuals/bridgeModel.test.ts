import { Box3, Group, Mesh, Raycaster, Vector3 } from "three";
import { describe,expect,it } from "vitest";
import { bridgeAssetKey,type BridgeAssetState,type BridgeDirection,type BridgeMode } from "../courseAssetBridge";
import { buildBridge } from "./bridgeModel";

function snapshot(mode:BridgeMode,limit:number,d:BridgeDirection,ids:number[],seq:number):BridgeAssetState{
  const inside={SN:d==="SN"?[...ids]:[],NS:d==="NS"?[...ids]:[]};
  return {topic:"bridge",visible:true,mode,limit,inside,owner:ids.length?d:null,bridge:ids.length?0:1,seq,notice:"",
    slots:{SN:(mode==="one"?1:limit)-inside.SN.length,NS:(mode==="same"?limit:1)-inside.NS.length}};
}
function people(root:Group){const active:Group[]=[];root.traverseVisible(o=>{if(o.userData.walker)active.push(o as Group);});return active;}
function soles(w:Group){return w.getObjectsByProperty("name","Sole") as Mesh[];}
function supportGap(sole:Mesh,walkable:Mesh[]){
  const low=new Box3().setFromObject(sole,true).min.y,heights:number[]=[];
  for(const dx of [-.062,0,.062])for(const dz of [-.024,.024]){
    const foot=sole.localToWorld(new Vector3(dx,0,dz));
    const ray=new Raycaster(new Vector3(foot.x,low+.5,foot.z),new Vector3(0,-1,0),0,1);
    const hit=ray.intersectObjects(walkable,false)[0];if(hit)heights.push(hit.point.y);
  }
  expect(heights.length).toBeGreaterThan(0);return low-Math.max(...heights);
}

describe("admitted bridge pedestrians",()=>{
  it("keeps five original walkers in FIFO order, above their actual tread/landing surfaces and inside the rail clearance",()=>{
    for(const d of ["SN","NS"] as const){
      const before=snapshot("same",5,d,[6,7,8,9],9),after=snapshot("same",5,d,[6,7,8,9,10],10);
      const m=buildBridge(before),axis=d==="SN"?1:-1,walkable=m.root.getObjectsByProperty("type","Mesh").filter(o=>o.userData.walkSurface||o.name==="Walkable bank paving slab") as Mesh[];
      try{
        const uuids=people(m.root).map(w=>w.uuid);
        for(const lift of [0,.5,1]){
          m.update(before);m.setExplode(lift);m.update(after);const walk=m.transition!(before,after)!;
          for(const t of [0,.13,.24,.38,.51,.68,.81,.90,.92,1]){
            walk(t);m.root.updateMatrixWorld(true);
            const visible=people(m.root).sort((a,b)=>a.userData.walker-b.userData.walker);
            expect(visible.map(w=>w.userData.walker)).toEqual([6,7,8,9,10]);
            expect(visible.slice(0,4).map(w=>w.uuid)).toEqual(uuids);
            const b=visible.map(w=>new Box3().setFromObject(w,true));
            visible.forEach((w,i)=>{
              const gaps=soles(w).map(sole=>supportGap(sole,walkable));
              expect(Math.min(...gaps)).toBeGreaterThan(-.001);
              expect(Math.min(...gaps)).toBeLessThan(.003);
              for(const thigh of w.getObjectsByProperty("name","Trouser thigh"))expect(thigh.scale.y).toBeCloseTo(.231,8);
              for(const shin of w.getObjectsByProperty("name","Trouser lower leg"))expect(shin.scale.y).toBeCloseTo(.230,8);
              if(t===0||t>=.92)expect(w.getObjectByName("Torso and head")!.position.y).toBeCloseTo(.026,8);
              expect(b[i]!.min.z).toBeGreaterThan(-.53);expect(b[i]!.max.z).toBeLessThan(.53);
              if(i){expect(axis*(visible[i-1]!.position.x-w.position.x)).toBeGreaterThan(.9);
                expect(d==="SN"?b[i-1]!.min.x-b[i]!.max.x:b[i]!.min.x-b[i-1]!.max.x).toBeGreaterThan(.2);}
            });
            expect(m.root.userData.counts[d]).toBe(5);
            expect(m.bridgeInstrument!.playback?.counts[d]??5).toBe(5);
          }
        }
      }finally{m.dispose();}
    }
  });
  it("grants the first admission before either shoe reaches the span and deducts the directional slot immediately",()=>{
    for(const d of ["SN","NS"] as const){
      const empty=snapshot("asym",5,d,[],0),entered=snapshot("asym",5,d,[1],1),model=buildBridge(empty);
      try{
        model.update(entered);const sample=model.transition!(empty,entered)!;
        for(const t of [0,.46,.91]){
          sample(t);model.root.updateMatrixWorld(true);
          const person=people(model.root)[0]!,footBounds=soles(person).map(s=>new Box3().setFromObject(s,true));
          if(t===0)expect(footBounds.every(b=>d==="SN"?b.max.x< -2.68:b.min.x>2.68)).toBe(true);
          if(t===.46)expect(footBounds.some(b=>b.max.x> -2.68&&b.min.x<2.68)).toBe(true);
          expect(model.bridgeInstrument!.playback).toMatchObject({kind:"enter",owner:d,bridge:0,counts:{SN:entered.inside.SN.length,NS:entered.inside.NS.length}});
          expect(model.root.userData.owner).toBe(d);expect(model.root.userData.bridge).toBe(0);
          expect(model.parts.get(d==="SN"?"bridge-south":"bridge-north")!.detail).toContain(String(entered.slots[d]));
          expect(model.parts.get("bridge-deck")!.detail).toBe("行人 1 入桥");
        }
      }finally{model.dispose();}
    }
  });
  it("keeps direction ownership while any walker remains and releases the final permit only after both shoes clear the deck",()=>{
    for(const d of ["SN","NS"] as const){
      const before=snapshot("same",3,d,[41,42],42),one=snapshot("same",3,d,[42],42),empty=snapshot("same",3,d,[],42),axis=d==="SN"?1:-1;
      const m=buildBridge(before);
      try{
        m.update(one);const leave=m.transition!(before,one)!;leave(.55);
        expect(m.bridgeInstrument!.cue).toMatchObject({walker:41,direction:d,kind:"exit"});
        expect(m.bridgeInstrument!.playback).toEqual({key:bridgeAssetKey(one),kind:"exit",direction:d,walker:41,
          counts:{SN:before.inside.SN.length,NS:before.inside.NS.length},owner:d,bridge:0});
        leave(1);expect(people(m.root).map(w=>w.userData.walker)).toEqual([42]);expect(m.root.userData.owner).toBe(d);
        const held=m.root.getObjectsByProperty("type","Group").filter(n=>n.userData.directionArrow&&n.visible);expect(held.map(o=>o.userData.directionArrow)).toEqual([d]);
        m.update(empty);const last=m.transition!(one,empty)!;
        for(const t of [0,.25,.5,.76,.91]){
          last(t);m.root.updateMatrixWorld(true);
          expect(m.bridgeInstrument!.playback?.bridge).toBe(0);expect(m.root.userData.owner).toBe(d);
          expect(m.bankLabels.find(l=>l.id==="bridge-use")!.text).toContain("1人");
          if(t===.91){const w=people(m.root)[0]!;expect(w.userData.walker).toBe(42);
            for(const foot of soles(w)){const b=new Box3().setFromObject(foot,true);expect(axis===1?b.min.x:-b.max.x).toBeGreaterThan(2.68);}}
        }
        last(.92);expect(people(m.root)).toHaveLength(0);expect(m.root.userData.bridge).toBe(1);
        expect(m.root.userData.owner).toBeNull();expect(m.bridgeInstrument!.playback).toBeNull();
        expect(m.parts.has("walker-42")).toBe(false);
      }finally{m.dispose();}
    }
  });
  it("creates no queue on a refusal and drops stale cues on reset or rule changes",()=>{
    const full=snapshot("asym",5,"NS",[8],8),denied={...full,notice:"当前方向已满"},empty=snapshot("asym",5,"NS",[],8),m=buildBridge(full);
    try{
      expect(m.parts.get("bridge-north")!.detail).toContain("0");
      expect(bridgeAssetKey(full)).toBe(bridgeAssetKey(denied));
      m.update(denied);expect(m.transition!(full,denied)).toBeUndefined();expect(people(m.root).map(w=>w.userData.walker)).toEqual([8]);
      m.update(empty);const leave=m.transition!(denied,empty)!;leave(.4);
      const next=snapshot("one",2,"SN",[],0);m.update(next);leave(.6);
      expect(people(m.root)).toHaveLength(0);expect(m.bridgeInstrument!.cue).toBeNull();expect(m.root.userData.bridge).toBe(1);
      const entered=snapshot("one",2,"SN",[1],1);m.update(entered);const join=m.transition!(next,entered)!;join(.4);
      expect(people(m.root).map(w=>[w.userData.walker,w.userData.direction])).toEqual([[1,"SN"]]);
    }finally{m.dispose();}
  });
});
