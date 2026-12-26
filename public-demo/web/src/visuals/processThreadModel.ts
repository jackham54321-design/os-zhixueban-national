import {
  BoxGeometry, BufferGeometry, CatmullRomCurve3, CylinderGeometry, ExtrudeGeometry,
  Float32BufferAttribute, Group, Mesh, MeshStandardMaterial, Path, Shape, ShapeUtils, TubeGeometry, Vector3,
} from "three";
import { RoundedBoxGeometry } from "three/addons/geometries/RoundedBoxGeometry.js";
import type { CourseAssetState, ProcessThreadAssetState, ThreadId, ThreadRegisters } from "../courseAssetBridge";
import type { BenchPart, CourseModel } from "./courseAssetModels";

type ProcessId = "P" | "Q";
type Point = [number, number];
const families = { P: ["P1", "P2"], Q: ["Q1", "Q2"] } as const;
const threadIds = [...families.P, ...families.Q];
const ownerOf = (id: ThreadId): ProcessId => id === "P1" || id === "P2" ? "P" : "Q";
function registers(state: ProcessThreadAssetState, id: ThreadId): ThreadRegisters {
  return id === "P1" || id === "P2" ? state.processes.P.threads[id] : state.processes.Q.threads[id];
}

// The two removable folios are a spatial model of ownership. No part depicts a processor.
const finishes = {
  graphite: [0x283139, .44, .38], lining: [0x424f52, .18, .64],
  silver: [0xbec7c6, .84, .28], steel: [0x748385, .70, .39],
  P: [0x235e67, .34, .36], Q: [0x754338, .32, .39],
  Pedge: [0x75aa9d, .34, .33], Qedge: [0xc78159, .34, .35],
  ivory: [0xf4edcf, .08, .61], leaf: [0xd1c6a8, .15, .57],
  ink: [0x172b32, .12, .46], white: [0xfff3cf, .08, .43],
  bronze: [0xba8751, .68, .33], amber: [0xffac23, .28, .32], ceramic: [0xcbd3cc, .24, .43],
} as const;
type Finish = keyof typeof finishes;

function group(parent: Group, name: string, x=0, y=0, z=0) {
  const node = new Group(); node.name=name; node.position.set(x,y,z); parent.add(node); return node;
}

// Plan outlines use workshop coordinates (x, z). Extrusion is upwards in y.
function plan(points: Point[], holes: Point[][] = []) {
  function trace(path: Shape | Path, ring: Point[]) {
    path.moveTo(ring[0][0], -ring[0][1]);
    for (const [x,z] of ring.slice(1)) path.lineTo(x,-z);
    path.closePath();
  }
  const shape = new Shape(); trace(shape,points);
  for (const cut of holes) {
    const hole=new Path();trace(hole,cut);const loop=hole.getPoints();
    shape.holes.push(ShapeUtils.isClockWise(loop)?new Path(loop.reverse()):hole);
  }
  return shape;
}
function chamfer(w: number, d: number, cut: number): Point[] {
  const x=w/2, z=d/2;
  return [[-x+cut,-z],[x-cut,-z],[x,-z+cut],[x,z-cut],[x-cut,z],[-x+cut,z],[-x,z-cut],[-x,-z+cut]];
}

// Small original single-stroke engraving. The marks are meshes so cutaway exports retain
// every name and number, including on devices without a canvas text or font service.
const glyphs: Record<string, string[]> = {
  "0":["2,0 5,0 7,2 7,8 5,10 2,10 0,8 0,2 2,0"], "1":["1,8 4,10 4,0", "1,0 7,0"],
  "2":["0,8 2,10 5,10 7,8 7,6 0,0 7,0"], "3":["0,10 6,10 7,9 3,5 6,5 7,4 7,2 5,0 1,0 0,1"],
  "4":["6,0 6,10 0,3 7,3"], "5":["7,10 0,10 0,6 5,6 7,4 7,2 5,0 1,0 0,1"],
  "6":["7,9 6,10 3,10 0,7 0,2 2,0 5,0 7,2 7,4 5,6 2,6 0,4"], "7":["0,10 7,10 2,0"],
  "8":["2,5 0,7 0,8 2,10 5,10 7,8 7,7 5,5 2,5 0,3 0,2 2,0 5,0 7,2 7,3 5,5"],
  "9":["0,1 1,0 4,0 7,3 7,8 5,10 2,10 0,8 0,6 2,4 5,4 7,6"],
  C:["7,8 5,10 2,10 0,8 0,2 2,0 5,0 7,2"],
  P:["0,0 0,10 5,10 7,8 7,6 5,4 0,4"], Q:["2,0 5,0 7,2 7,8 5,10 2,10 0,8 0,2 2,0","4,3 8,-1"],
  共:[".7,7.2 6.3,7.2","2.1,9.6 2.1,4","4.9,9.6 4.9,4",".1,3.9 6.9,3.9","2.2,2.7 .7,.6","4.8,2.7 6.4,.6"],
  享:["3.1,9.8 3.8,9",".2,8.35 6.8,8.35","1.5,7 5.5,7 5.5,5.1 1.5,5.1 1.5,7",
    "1.1,3.9 5.7,3.9 3.5,2.25 3.5,.65 3,.25 2.4,.45",".25,2.15 6.75,2.15"],
  栈:[".1,7.5 2.9,7.5","1.45,9.8 1.45,.35","1.43,6.85 .05,3.1","1.62,6.3 2.7,4.6",
    "3.05,7.6 6.45,8.06","2.8,5.46 6.85,6.12","4.26,9.72 4.55,6.55 4.93,3.85 5.57,1.64 6.4,.55 6.87,.54 7.13,1.72",
    "6.61,4.55 5.85,3.29 4.72,2.13 3.05,.79","5.72,9.7 6.54,9.02"],
};
function engraving(text: string) {
  const positions: number[]=[];
  function triangle(a:Point,b:Point,c:Point){positions.push(...a,0,...b,0,...c,0);}
  for (const [i,char] of [...text].entries()) {
    const r=char.charCodeAt(0)>255?.044:.071;
    for (const stroke of glyphs[char]??[]) {
      const vertices:Point[]=stroke.split(" ").map(pair=>{
        const [x,y]=pair.split(",").map(Number);return [x/10+i*.98-(text.length-1)*.49-.35,y/10-.5];
      });
      for(const [j,a] of vertices.entries()) {
        for(let k=0;k<8;k++){
          const angle=k*Math.PI/4,next=angle+Math.PI/4;
          triangle(a,[a[0]+r*Math.cos(angle),a[1]+r*Math.sin(angle)],[a[0]+r*Math.cos(next),a[1]+r*Math.sin(next)]);
        }
        const b=vertices[j+1];if(!b)continue;
        const dx=b[0]-a[0],dy=b[1]-a[1],s=r/Math.hypot(dx,dy),nx=-dy*s,ny=dx*s;
        const al:Point=[a[0]+nx,a[1]+ny],ar:Point=[a[0]-nx,a[1]-ny];
        const bl:Point=[b[0]+nx,b[1]+ny],br:Point=[b[0]-nx,b[1]-ny];
        triangle(al,ar,br);triangle(al,br,bl);
      }
    }
  }
  const geometry=new BufferGeometry();geometry.setAttribute("position",new Float32BufferAttribute(positions,3));
  geometry.computeVertexNormals();return geometry;
}

class Workshop {
  private geometries=new Map<string,BufferGeometry>();
  private materials=new Map<Finish,MeshStandardMaterial>();
  geometry(key:string,build:()=>BufferGeometry){
    let g=this.geometries.get(key);if(!g){g=build();this.geometries.set(key,g);}return g;
  }
  mesh(parent:Group,name:string,geo:BufferGeometry,finish:Finish,x=0,y=0,z=0){
    let material=this.materials.get(finish);
    if(!material){
      const [color,metalness,roughness]=finishes[finish];material=new MeshStandardMaterial({color,metalness,roughness});
      material.name=finish;this.materials.set(finish,material);
    }
    const mesh=new Mesh(geo,material);mesh.name=name;mesh.position.set(x,y,z);
    mesh.castShadow=true;mesh.receiveShadow=true;parent.add(mesh);return mesh;
  }
  box(p:Group,n:string,f:Finish,x:number,y:number,z:number,w:number,h:number,d:number,bevel=.015){
    const r=Math.min(bevel,w*.43,h*.43,d*.43);
    return this.mesh(p,n,this.geometry(`box/${w}/${h}/${d}/${r}`,()=>r?new RoundedBoxGeometry(w,h,d,1,r):new BoxGeometry(w,h,d)),f,x,y,z);
  }
  plate(p:Group,n:string,f:Finish,key:string,shape:Shape,h:number,b:number,x=0,y=0,z=0){
    const g=this.geometry(key,()=>new ExtrudeGeometry(shape,{depth:h,bevelEnabled:b>0,
      bevelSize:b,bevelThickness:b,bevelSegments:2,curveSegments:12}).rotateX(-Math.PI/2));
    return this.mesh(p,n,g,f,x,y,z);
  }
  round(p:Group,n:string,f:Finish,x:number,y:number,z:number,r:number,h:number,alongX=false,sections=32){
    const g=this.geometry(`round/${r}/${h}/${sections}`,()=>new CylinderGeometry(r,r,h,sections));
    const mesh=this.mesh(p,n,g,f,x,y,z);if(alongX)mesh.rotation.z=Math.PI/2;return mesh;
  }
  line(p:Group,n:string,f:Finish,key:string,curve:CatmullRomCurve3,r:number){
    return this.mesh(p,n,this.geometry(key,()=>new TubeGeometry(curve,26,r,8,false)),f);
  }
  mark(p:Group,text:string,f:Finish,x:number,y:number,z:number,h:number){
    const mesh=this.mesh(p,text,this.geometry(`ink/${text}`,()=>engraving(text)),f,x,y,z);
    mesh.scale.setScalar(h);mesh.rotation.x=-Math.PI/2;mesh.castShadow=false;return mesh;
  }
  dispose(){this.geometries.forEach(g=>g.dispose());this.materials.forEach(m=>m.dispose());}
}

// Digits share a finite alphabet even if a learner performs thousands of actions. The
// full source integer is also retained by the corresponding accessible part description.
function readout(w:Workshop,p:Group,name:string,finish:Finish,x:number,y:number,z:number,height:number,width:number){
  const face=group(p,name,x,y,z);
  const digits:Mesh[]=[];
  return {face,set(value:number){
    if(face.userData.value===value)return;
    face.userData.value=value;const str=String(value),size=Math.min(height,width/(.98*str.length));
    for(const [i,char] of [...str].entries()){
      const d=digits[i]??(digits[i]=w.mark(face,char,finish,0,0,0,size));
      d.visible=true;d.geometry=w.geometry(`ink/${char}`,()=>engraving(char));d.name=char;d.scale.setScalar(size);
      d.position.x=(i-(str.length-1)/2)*.98*size;
    }
    for(let i=str.length;i<digits.length;i++)digits[i].visible=false;
  }};
}

function shell(w:Workshop,p:Group,id:ProcessId){
  const edge=id==="P"?"Pedge":"Qedge";
  const outer=chamfer(3.70,3.94,.22),inner=chamfer(3.47,3.70,.17);
  w.plate(p,"Underslung case with clipped corners","graphite","case-base",plan(outer),.19,.036,0,.108);
  w.plate(p,"Inset lining visible between the dossiers","lining","case-floor",plan(inner),.032,.012,0,.315);
  w.plate(p,"Continuous process boundary",id,"case-wall",plan(outer,[inner]),.198,.020,0,.290);
  w.plate(p,"Ground rim of process boundary",edge,"case-rim",plan(outer,[inner]),.020,.010,0,.490);
  for(const x of [-1.56,1.56])for(const z of [-1.63,1.60]){
    w.round(p,"Resilient foot","graphite",x,.054,z,.144,.094);
    w.round(p,"Captive assembly screw","steel",x,.361,z,.066,.022);
    w.round(p,"Hexagonal drive recess","ink",x,.375,z,.029,.006,false,6);
  }
  for(const x of [-1.55,1.55]){
    w.box(p,"Side rail / carrier seat","steel",x,.374,.30,.103,.095,2.50,.024);
  }
}

// Each process has exactly one shared roll. The two fixed fork arms meet at its one
// collar. The bearings, end flanges and sloping aperture are a model, not memory hardware.
function sharedRoll(w:Workshop,host:Group,id:ProcessId){
  const dec=id==="P"?"Pedge":"Qedge";
  const cy=.60,cz=-1.18;
  for(const sign of [-1,1]){
    const tower=group(host,"Annular bearing support",sign*1.414,cy,cz);
    const side=new Shape();side.moveTo(-.49,-.40);side.lineTo(.48,-.40);side.lineTo(.32,.13);
    side.quadraticCurveTo(.29,.39,0,.405);side.quadraticCurveTo(-.34,.40,-.37,.10);side.closePath();
    const hole=new Path();hole.absarc(0,0,.172,0,Math.PI*2,false);side.holes.push(hole);
    const cheeks=w.geometry("bearing-cheek",()=>new ExtrudeGeometry(side,{depth:.102,bevelSize:.022,bevelThickness:.021,bevelSegments:2,curveSegments:20}).rotateY(Math.PI/2));
    w.mesh(tower,"Through-bored yoke",cheeks,id,-.05);
    w.box(tower,"Machined yoke foot","steel",0,-.395,.01,.287,.071,1.04,.021);
    w.round(tower,"Brass axle sleeve","bronze",0,0,0,.149,.22,true);
    w.round(tower,"Retaining collar","silver",sign*.117,0,0,.126,.060,true);
    w.round(tower,"Retainer socket","graphite",sign*.15,0,0,.054,.014,true,6);
  }
  w.round(host,"Single shared data roll",id,0,cy,cz,.418,2.47,true,64);
  for(const s of [-1,1]){
    w.round(host,"Roll shoulder",dec,s*1.22,cy,cz,.448,.093,true,64);
    w.round(host,"Polished flange","silver",s*1.282,cy,cz,.431,.042,true,64);
    w.round(host,"Axle visible through yoke","steel",s*1.346,cy,cz,.122,.10,true);
  }
  const reading=group(host,"Tangent reading aperture",0,cy+.367,cz+.149);reading.rotation.x=.36;
  w.box(reading,"Enamel index band",id,0,.017,0,2.32,.102,.47,.043);
  w.box(reading,"Inset number surround",dec,.72,.071,0,.67,.040,.405,.027);
  w.box(reading,"Porcelain numeral wheel","ivory",.72,.095,0,.59,.035,.36,.020);
  w.mark(reading,id,"white",-.925,.073,0,.317);
  w.box(reading,"Keyline between ownership and field","bronze",-.662,.073,0,.022,.005,.279,.002);
  w.mark(reading,"共享","white",-.174,.073,.005,.211).scale.x*=1.26;
  const value=readout(w,reading,"Shared value","ink",.72,.116,0,.252,.555);
  value.face.userData.field="shared";value.face.userData.owner=id;
  const anchor=group(reading,"Shared label anchor",.72,.139,-.035);
  return {value,anchor};
}

function makeThread(w:Workshop,t:Group,id:ThreadId){
  const process=ownerOf(id),edge=process==="P"?"Pedge":"Qedge";
  const outer=chamfer(1.46,1.80,.12),opening=chamfer(1.20,1.54,.08);
  w.plate(t,"Open private-folio cradle","steel","folio-cradle",plan(outer,[opening]),.090,.019,0,.052,.035);
  for(const side of [-1,1]){
    w.box(t,"Folded binding rail",process,side*.641,.168,.038,.090,.143,1.57,.025);
    w.box(t,"Front retaining shoe","bronze",side*.601,.191,.783,.162,.101,.157,.025);
  }
  const header=group(t,"Independent execution register",0,.315,-.485);header.rotation.x=.21;
  w.box(header,"Arched private index block",process,0,.005,0,1.36,.226,.638,.094);
  w.box(header,"Number well / chamfered surround","ink",.402,.124,.020,.512,.038,.390,.036);
  w.mark(header,id,"white",-.443,.128,-.012,.245);
  w.mark(header,"PC","white",-.016,.128,.018,.122);
  const pcIndex=group(header,"Program counter / local movement");
  w.box(pcIndex,"Guided private number plate","ceramic",.402,.146,.020,.454,.018,.324,.019);
  const pc=readout(w,pcIndex,"Program counter","ink",.402,.159,.018,.215,.414);
  pc.face.userData.field="pc";pc.face.userData.owner=id;
  const pcCue=group(pcIndex,"PC advance marker",.40,.176,.186);
  w.box(pcCue,"Advance underline","amber",0,0,0,.477,.023,.041,.010);pcCue.visible=false;

  // The identical, fanned specimen leaves expose that each thread has its own stack.
  // The written stack value, on the top leaf, is independent of their physical count.
  const leaves:Group[]=[];
  const leafShape:Point[]=[[-.585,-.43],[.40,-.43],[.585,-.246],[.585,.407],[.542,.45],[-.558,.45],[-.585,.422]];
  for(let i=0;i<3;i++){
    const leaf=group(t,`Private stack leaf ${i+1}`,0,.173+i*.067,.355-i*.064);leaves.push(leaf);
    w.plate(leaf,"Clipped corner and visible paper edge",i===2?"ivory":i===1?"leaf":"ceramic","stack-leaf",plan(leafShape),.042,.013);
    w.box(leaf,"Registration strip",i===0?"steel":edge,.012,.051,.393,.98,.006,.019,.002);
  }
  const top=leaves[2],motion=group(top,"Top record / edit movement");
  // Move the printed face and its leaf as a unit during a stack edit.
  for(const child of [...top.children])if(child!==motion)motion.add(child);
  w.mark(motion,"栈","ink",.012,.060,-.231,.181).scale.x*=1.27;
  w.plate(motion,"Turned corner of the top record","leaf","turned-corner",plan([[.397,-.418],[.575,-.245],[.397,-.245]]),.009,.003,0,.049);
  w.box(motion,"Rule between title and record","bronze",.010,.058,-.057,.858,.006,.014,.002);
  const stack=readout(w,motion,"Private stack value","ink",.042,.064,.125,.238,.755);
  stack.face.userData.field="stack";stack.face.userData.owner=id;
  const bookmark=group(motion,"Current thread / hooked bookmark",-.468,.069,-.027);
  w.plate(bookmark,"Swallowtail current-thread ribbon","amber","active-ribbon",plan([[-.069,-.367],[.069,-.367],[.069,.424],[0,.361],[-.069,.424]]),.030,.005);
  w.box(bookmark,"Returned spring clip","bronze",0,-.016,-.349,.145,.094,.041,.014);
  const anchor=group(bookmark,"Current-thread label anchor",0,.055,.308);
  return {pc,stack,leaves,motion,bookmark,anchor,pcCue,pcIndex,header};
}

function observedChange(a:ProcessThreadAssetState,b:ProcessThreadAssetState){
  if(!a.visible||!b.visible||b.selected!==a.selected||b.step!==a.step+1)return;
  const owner=ownerOf(b.selected);
  let field:"shared"|"pc"|"stack"|undefined;
  for(const proc of ["P","Q"] as const){
    const diff=b.processes[proc].shared-a.processes[proc].shared;
    if(diff){if(diff!==1||proc!==owner)return;field="shared";}
  }
  for(const id of threadIds){
    const from=registers(a,id),to=registers(b,id);
    for(const key of ["pc","stack"] as const){
      const diff=to[key]-from[key];if(!diff)continue;
      if(diff!==1||id!==b.selected||field)return;field=key;
    }
  }
  return field;
}

export function buildProcessThread(initial:ProcessThreadAssetState):CourseModel{
  const w=new Workshop(),root=new Group();root.name="Address spaces / two open process folios";
  root.userData={lesson:"process-thread",representation:"Process ownership and private execution records; illustrative sections"};
  const parts=new Map<string,BenchPart>();
  function part(id:string,label:string,detail:string,node:Group){node.userData.partId=id;parts.set(id,{id,label,detail,object:node});return node;}
  const threads=new Map<ThreadId,ReturnType<typeof makeThread>>();
  const processes=new Map<ProcessId,{carrier:Group;record:ReturnType<typeof sharedRoll>;marker:Group}>();
  const paths=new Map<ThreadId,CatmullRomCurve3>();
  const labels:CourseModel["bankLabels"]=[];
  for(const [order,id] of (["P","Q"] as const).entries()){
    const p=part(`process-${id}`,`进程 ${id}`,`${id}1、${id}2 属于进程 ${id}，共用本进程的共享数据。`,
      group(root,`Process ${id} / address space`,order===0?-1.99:1.99));
    p.userData.process=id;shell(w,p,id);
    const carrier=group(p,"Lift-out ownership assembly",0,.365,0);
    const roll=part(`shared-${id}`,`${id} 的共享数据`,"",group(carrier,`Process ${id} / single shared record`));
    const record=sharedRoll(w,roll,id);
    const marker=group(carrier,"Write to shared data");marker.userData.cue="shared";marker.visible=false;
    w.round(marker,"Moving write marker","amber",0,0,0,.099,.040,false,20);
    w.round(marker,"Write marker centre","white",0,.027,0,.047,.016,false,18);
    processes.set(id,{carrier,record,marker});
    labels.push({id:`label-${id}`,text:"",anchor:record.anchor,halfWidth:0,halfDepth:0});
    const hub=new Vector3(0,.166,-.725),contact=new Vector3(0,.426,-.817);
    const trunk=new CatmullRomCurve3([hub,new Vector3(0,.207,-.776),new Vector3(0,.330,-.811),contact]);
    w.line(roll,"Common inlet to the single shared record","bronze","access-trunk",trunk,.061);
    w.round(roll,"Common inlet bushing","silver",0,.139,-.725,.118,.107);
    for(const [index,thread] of families[id].entries()){
      const side=index===0?-1:1,x=side*.818;
      const t=part(`thread-${thread}`,`线程 ${thread}`,"",group(carrier,`Thread ${thread} / private execution record`,x,.015,.739));
      t.userData.thread=thread;const assembly=makeThread(w,t,thread);threads.set(thread,assembly);
      const lead=[new Vector3(x,.145,-.095),new Vector3(x,.150,-.279),new Vector3(x*.81,.152,-.373),
        new Vector3(x*.29,.152,-.491),new Vector3(x*.09,.155,-.614),hub];
      const branch=group(roll,`Shared access / ${thread}`);branch.userData.sharedAccess={thread,process:id};
      w.line(branch,"Fixed branch to the common inlet","steel",`access-arm/${side}`,new CatmullRomCurve3(lead),.062);
      w.line(branch,"Ownership inlay",id==="P"?"Pedge":"Qedge",`inlay/${side}`,
        new CatmullRomCurve3(lead.map(v=>new Vector3(v.x,v.y+.046,v.z))),.024);
      w.round(branch,"Seated thread terminal","bronze",x,.142,-.109,.087,.058);
      paths.set(thread,new CatmullRomCurve3([...lead,...trunk.points.slice(1)].map(v=>new Vector3(v.x,v.y+.080,v.z))));
    }
  }
  const current={id:"current-thread",text:"",anchor:threads.get(initial.selected)!.anchor,halfWidth:0,halfDepth:0};labels.push(current);
  let epoch=0,lift=NaN;
  function clearMotion(){
    ++epoch;
    for(const row of threads.values()){
      row.pcCue.visible=false;row.pcIndex.position.set(0,0,0);row.motion.position.set(0,0,0);row.motion.rotation.x=0;
    }
    for(const assembly of processes.values())assembly.marker.visible=false;
  }
  function update(state:CourseAssetState){
    clearMotion();if(state.topic!=="process-thread")return;
    for(const [id,assembly] of processes){
      const shared=state.processes[id].shared;assembly.record.value.set(shared);
      labels.find(l=>l.id===`label-${id}`)!.text=`进程 ${id} · 共享 ${shared}`;
      parts.get(`shared-${id}`)!.detail=`${id}1、${id}2 共用进程 ${id} 的同一份共享数据，当前值为 ${shared}。`;
    }
    for(const [id,row] of threads){
      const values=registers(state,id),owner=ownerOf(id);
      row.pc.set(values.pc);row.stack.set(values.stack);row.bookmark.visible=id===state.selected;
      parts.get(`thread-${id}`)!.detail=`线程 ${id} · PC ${values.pc} · 自己的栈值 ${values.stack} · 进程 ${owner} 的共享数据 ${state.processes[owner].shared}`;
    }
    const selected=threads.get(state.selected)!,r=registers(state,state.selected);
    current.anchor=selected.anchor;current.text=`当前 ${state.selected} · PC ${r.pc} · 栈 ${r.stack}`;
  }
  function transition(before:CourseAssetState,after:CourseAssetState){
    clearMotion();if(before.topic!=="process-thread"||after.topic!=="process-thread")return;
    const field=observedChange(before,after);if(!field)return;
    const generation=epoch,thread=after.selected,row=threads.get(thread)!,process=processes.get(ownerOf(thread))!;
    return (progress:number)=>{
      if(generation!==epoch)return;
      if(progress>=1){clearMotion();return;}
      const f=Math.max(0,progress),arc=Math.sin(Math.PI*f);
      if(field==="pc"){row.pcIndex.position.set(0,.088*arc,-.032*arc);row.pcCue.visible=true;row.pcCue.scale.x=.30+.70*arc;}
      if(field==="stack"){row.motion.position.set(0,.138*arc,.136*arc);row.motion.rotation.x=-.050*arc;}
      if(field==="shared"){
        const marker=process.marker;marker.visible=true;
        paths.get(thread)!.getPointAt(Math.min(1,f/.87),marker.position);marker.scale.setScalar(.70+.37*arc);
      }
    };
  }
  function setExplode(amount:number){
    if(amount===lift)return;lift=amount;
    for(const {carrier} of processes.values())carrier.position.y=.365+.48*amount;
    for(const {header,leaves} of threads.values()){
      header.position.set(0,.315+.165*amount,-.485-.095*amount);
      leaves.forEach((leaf,i)=>{leaf.position.y=.173+i*.067+(.032+i*.090)*amount;});
    }
  }
  setExplode(0);update(initial);
  return {root,parts,units:new Map(),datums:[],numerals:[],bankLabels:labels,signal:undefined,update,transition,
    transitionDuration:820,setExplode,dispose(){clearMotion();w.dispose();root.clear();}};
}
