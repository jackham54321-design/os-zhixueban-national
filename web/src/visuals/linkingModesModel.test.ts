import { Box3, Group, Mesh, Raycaster, TubeGeometry, Vector3 } from "three";
import { describe,expect,it } from "vitest";
import type { LinkingAssetState, LinkingMode, LinkingModule } from "../courseAssetBridge";
import { buildLinkingModes } from "./linkingModesModel";

type Target="B"|"C";
const all:LinkingModule[]=["A","B","C"];
const rows:Record<LinkingMode,[string,string,number][]>={
  static:[["","",0],["BC","",0],["BC","ABC",9],["BC","ABC",9]],
  load:[["","",0],["BC","ABC",9],["BC","ABC",9]],
  runtime:[["","",0],["","A",4],["B","AB",7],["B","AB",7]],
};
function state(mode:LinkingMode,step:number):LinkingAssetState{
  const [ls,rs,loadedUnits]=rows[mode][step]!,residentModules=[...rs] as LinkingModule[];
  return {topic:"linking-modes",visible:true,mode,step,totalSteps:mode==="load"?2:3,linkedTargets:[...ls] as Target[],residentModules,loadedUnits,
    loadCounts:{A:rs.includes("A")?1:0,B:rs.includes("B")?1:0,C:rs.includes("C")?1:0},completed:step===rows[mode].length-1};
}
function grouped(root:Group){return root.getObjectsByProperty("type","Group") as Group[];}
const actual=(nodes:Group[],key:string)=>nodes.filter(n=>n.userData[key]&&n.visible&&n.scale.x>.5).map(n=>n.userData[key]);
describe("program-linking module geometry",()=>{
  it("represents all eleven settled snapshots with independent bindings, external originals, image modules and counts",()=>{
    const model=buildLinkingModes(state("static",0)),nodes=grouped(model.root);
    try{
      let count=0;
      for(const mode of ["static","load","runtime"] as const)for(let step=0;step<rows[mode].length;step++){
        const s=state(mode,step);model.update(s);model.root.updateMatrixWorld(true);count++;
        expect(model.root.userData.loadedUnits).toBe(s.loadedUnits);
        expect(actual(nodes,"sourceModule")).toEqual(all);expect(actual(nodes,"imageModule")).toEqual(s.residentModules);
        expect(nodes.filter(n=>n.userData.linkTarget&&n.userData.linked).map(n=>n.userData.linkTarget)).toEqual(s.linkedTargets);
        for(const id of all)expect(nodes.find(n=>n.userData.imageModule===id)!.userData.loadCount).toBe(s.loadCounts[id]);
        expect(model.bankLabels.map(b=>b.text)).toContain("执行映像 · "+s.loadedUnits+" 单位");
        for(const target of ["B","C"]){
          const ref=model.parts.get("link-ref-"+target)!.object;
          const tongue=ref.getObjectByName("Brass binding tongue") as Mesh,contact=ref.getObjectByName("Target contact face")!;
          const a=new Box3().setFromObject(tongue),b=new Box3().setFromObject(contact),gap=b.min.x-a.max.x;
          const bound=s.linkedTargets.includes(target as Target);
          if(bound)expect(Math.abs(gap)).toBeLessThan(2e-5);else expect(gap).toBeGreaterThan(.17);
          expect((ref.getObjectByName("Reference stem") as Mesh).material).toBe(tongue.material);
          expect((ref.getObjectByName("Resolved-reference direction") as Mesh).material).toBe(tongue.material);
          expect(Array.isArray(tongue.material)?null:tongue.material.name).toBe(bound?"Bound module reference":"Open reference contacts");
        }
      }
      expect(count).toBe(11);
    }finally{model.dispose();}
  });

  it("closes two static references with zero loading, then moves all modules while retaining the source",()=>{
    const before=state("static",0),linked=state("static",1),installed=state("static",2),model=buildLinkingModes(before);
    const nodes=grouped(model.root);
    try{
      model.update(linked);const bind=model.transition!(before,linked)!;bind(.45);
      expect(model.linkingInstrument!.playback).toEqual({mode:"static",step:1,kind:"link",modules:["B","C"]});
      expect(actual(nodes,"imageModule")).toEqual([]);expect(actual(nodes,"movingModule")).toEqual([]);
      expect(nodes.filter(n=>n.userData.guide&&n.visible)).toHaveLength(0);
      bind(.90);expect(model.root.userData.linkedTargets).toEqual(["B","C"]);expect(model.root.userData.loadedUnits).toBe(0);bind(1);
      for(const lift of [0,.5,1]){
        model.setExplode(lift);model.update(installed);const load=model.transition!(linked,installed)!;load(.46);
        expect(model.linkingInstrument!.playback?.modules).toEqual(all);
        expect(actual(nodes,"sourceModule")).toEqual(all);expect(actual(nodes,"movingModule")).toEqual(all);
        expect(actual(nodes,"imageModule")).toEqual([]);expect(model.root.userData.loadedUnits).toBe(0);
        for(const id of all){
          const source=nodes.find(n=>n.userData.loadSource===id)!,target=nodes.find(n=>n.userData.loadTarget===id)!;
          const guide=nodes.find(n=>n.userData.guide==="load-"+id)!;
          const g=guide.children[0] as Mesh,k=(g.geometry as TubeGeometry).parameters.path;
          expect(guide.localToWorld(k.getPointAt(0)).distanceTo(source.getWorldPosition(new Vector3()))).toBeLessThan(1e-6);
          expect(guide.localToWorld(k.getPointAt(1)).distanceTo(target.getWorldPosition(new Vector3()))).toBeLessThan(1e-6);
          const t=(.46-.075)/(.84-.075),u=t*t*(3-2*t);
          const copy=nodes.find(n=>n.userData.movingModule===id)!;
          expect(copy.getWorldPosition(new Vector3()).distanceTo(guide.localToWorld(k.getPointAt(u)))).toBeLessThan(1e-5);
        }
        load(.84);expect(actual(nodes,"imageModule")).toEqual(all);expect(actual(nodes,"movingModule")).toEqual([]);
        expect(model.root.userData.loadedUnits).toBe(9);expect(model.linkingInstrument!.playback).toBeNull();load(1);
      }
    }finally{model.dispose();}
  });

  it("binds and loads within the same load-time event, and performs a second runtime call with no extra copy",()=>{
    const model=buildLinkingModes(state("load",0)),nodes=grouped(model.root);
    try{
      const a=state("load",0),b=state("load",1);model.update(b);const together=model.transition!(a,b)!;
      together(.16);expect(actual(nodes,"movingModule")).toEqual(["A"]);
      together(.37);expect(actual(nodes,"movingModule")).toEqual(all);expect(model.root.userData.loadedUnits).toBe(0);
      together(.86);expect(actual(nodes,"imageModule")).toEqual(all);expect(model.root.userData.linkedTargets).toEqual(["B","C"]);
      const base=state("runtime",1),first=state("runtime",2),again=state("runtime",3);
      model.update(first);const load=model.transition!(base,first)!;
      load(0);expect(model.linkingInstrument!.cue!.text).toBe("首次调用 B");
      load(.48);expect(model.root.userData.loadedUnits).toBe(4);expect(actual(nodes,"movingModule")).toEqual(["B"]);
      expect(actual(nodes,"imageModule")).toEqual(["A"]);expect(model.root.userData.linkedTargets).toEqual([]);
      load(.80);expect(model.root.userData.loadedUnits).toBe(7);expect(actual(nodes,"imageModule")).toEqual(["A","B"]);
      expect(model.linkingInstrument!.cue!.kind).toBe("call");expect(nodes.filter(n=>n.userData.guide&&n.visible).map(n=>n.userData.guide)).toEqual(["call-A-B"]);
      model.update(again);const call=model.transition!(first,again)!;
      for(const t of [0,.48,.92]){
        call(t);expect(model.linkingInstrument!.playback).toEqual({mode:"runtime",step:3,kind:"call",modules:["B"]});
        expect(actual(nodes,"movingModule")).toEqual([]);expect(model.root.userData.loadedUnits).toBe(7);
        expect(nodes.find(n=>n.userData.imageModule==="B")!.userData.loadCount).toBe(1);
        expect(model.parts.get("link-ref-C")!.object.userData.linked).toBe(false);
      }
      model.update(state("runtime",0));load(.82);call(.93);
      expect(model.linkingInstrument!.playback).toBeNull();expect(actual(nodes,"imageModule")).toEqual([]);
      expect(actual(nodes,"sourceModule")).toEqual(all);
    }finally{model.dispose();}
  });

  it("keeps projected loading guides attached through explosion and clear of both module identity engravings",()=>{
    const model=buildLinkingModes(state("static",2)),nodes=grouped(model.root);
    try{
      for(const lift of [0,.5,1]){
        model.setExplode(lift);model.root.updateMatrixWorld(true);
        for(const id of all){
          const guide=nodes.find(n=>n.userData.guide==="load-"+id)!;
          const geo=(guide.children[0] as Mesh).geometry as TubeGeometry,curve=geo.parameters.path;
          const marks=["sourceModule","imageModule"].flatMap(key=>nodes.find(n=>n.userData[key]===id)!.children.filter(o=>o.name.startsWith("Engraving")));
          for(const p of curve.getSpacedPoints(50)){
            const v=guide.localToWorld(p),ray=new Raycaster(new Vector3(v.x,8,v.z),new Vector3(0,-1,0));
            expect(ray.intersectObjects(marks,false)).toHaveLength(0);
          }
        }
      }
    }finally{model.dispose();}
  });
});
