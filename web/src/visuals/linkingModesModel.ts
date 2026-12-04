import {
  BoxGeometry, BufferGeometry, CatmullRomCurve3, Color, ConeGeometry, CylinderGeometry, ExtrudeGeometry,
  Float32BufferAttribute, Group, Mesh, MeshBasicMaterial, MeshStandardMaterial, Path, Shape, ShapeUtils,
  SphereGeometry, TubeGeometry, Vector3, type Material,
} from "three";
import { RoundedBoxGeometry } from "three/addons/geometries/RoundedBoxGeometry.js";
import { mergeGeometries } from "three/addons/utils/BufferGeometryUtils.js";
import type { CourseAssetState, LinkingAssetState } from "../courseAssetBridge";
import type { BenchPart, CourseModel, LinkingInstrument } from "./courseAssetModels";

type Id="A"|"B"|"C";
type Target="B"|"C";
type Pt=[number,number];
type Bar=[number,number,number,number,number,number];
const ids:Id[]=["A","B","C"],targets:Target[]=["B","C"];
const size:Record<Id,number>={A:4,B:3,C:2},pitch=.46;
const sourceX:Record<Id,number>={A:-1.53,B:.46,C:1.99},imageX:Record<Id,number>={A:-1.15,B:.46,C:1.61};
const finishes={
  graphite:["#313c42",.56,.38],gunmetal:["#52666c",.64,.35],steel:["#aebabb",.83,.32],brass:["#bd9752",.73,.34],
  leaf:["#c7be9f",.15,.54],ivory:["#ddd9c9",.21,.49],carbon:["#202b30",.14,.54],lining:["#697779",.32,.53],
  A:["#237869",.25,.43],B:["#785296",.29,.44],C:["#b77c31",.29,.46],seal:["#8b795a",.42,.44],
} as const;
type Finish=keyof typeof finishes;
const pt=(x:number,y:number,z:number)=>new Vector3(x,y,z);
function group(p:Group,name:string,x=0,y=0,z=0){const g=new Group();g.name=name;g.position.set(x,y,z);p.add(g);return g;}
function plan(points:Pt[]){
  const s=new Shape();points.forEach(([x,z],i)=>i?s.lineTo(x,-z):s.moveTo(x,-z));s.closePath();return s;
}
function rect(w:number,d:number,r=.075,x=0,z=0){
  const a=w/2,b=d/2;return plan([[x-a+r,z-b],[x+a-r,z-b],[x+a,z-b+r],[x+a,z+b-r],
    [x+a-r,z+b],[x-a+r,z+b],[x-a,z+b-r],[x-a,z-b+r]]);
}
function window(s:Shape,cut:Shape){const ring=cut.getPoints();s.holes.push(new Path(ShapeUtils.isClockWise(ring)?ring.reverse():ring));}
function bore(s:Shape,x:number,z:number,r:number){const p=new Path();p.absarc(x,-z,r,0,2*Math.PI,false);s.holes.push(p);}
const glyphs:Record<string,Pt[][]>={
  A:[[[0,1.4],[.45,0],[.56,0],[1,1.4]],[[.23,.90],[.77,.90]]],
  B:[[[0,1.4],[0,0],[.67,0],[.93,.18],[.93,.50],[.66,.68],[0,.68]],[[.66,.68],[1,.9],[1,1.20],[.75,1.4],[0,1.4]]],
  C:[[[.99,.18],[.78,0],[.22,0],[0,.21],[0,1.18],[.22,1.4],[.79,1.4],[1,1.23]]],
  "2":[[[0,.27],[.25,0],[.76,0],[1,.24],[1,.49],[0,1.34],[0,1.4],[1,1.4]]],
  "3":[[[0,0],[.75,0],[.97,.21],[.97,.47],[.66,.68],[.25,.68]],[[.66,.68],[1,.9],[1,1.17],[.76,1.4],[.13,1.4],[0,1.25]]],
  "4":[[[.80,1.4],[.80,0],[0,.97],[1,.97]]],
};
class Pieces{
  geo=new Map<string,BufferGeometry>();fin=new Map<string,Material>();
  geometry(key:string,make:()=>BufferGeometry){if(!this.geo.has(key))this.geo.set(key,make());return this.geo.get(key)!;}
  finish(id:Finish){
    if(!this.fin.has(id)){const[color,metalness,roughness]=finishes[id],m=new MeshStandardMaterial({color,metalness,roughness});m.name=id;this.fin.set(id,m);}
    return this.fin.get(id)!;
  }
  ink(name:string,color:string){const m=new MeshBasicMaterial({color,toneMapped:false});m.name=name;this.fin.set(name,m);return m;}
  mesh(p:Group,name:string,g:BufferGeometry,f:Finish|Material,x=0,y=0,z=0){
    const m=new Mesh(g,typeof f==="string"?this.finish(f):f);m.name=name;m.position.set(x,y,z);
    m.castShadow=true;m.receiveShadow=true;p.add(m);return m;
  }
  box(p:Group,n:string,x:number,y:number,z:number,w:number,h:number,d:number,f:Finish|Material,r=.016){
    const b=Math.min(w*.43,h*.43,d*.43,r);
    return this.mesh(p,n,this.geometry(["b",w,h,d,b].join("/"),()=>b?new RoundedBoxGeometry(w,h,d,1,b):new BoxGeometry(w,h,d)),f,x,y,z);
  }
  plate(p:Group,n:string,key:string,s:Shape,h:number,b:number,f:Finish,x=0,y=0,z=0){
    return this.mesh(p,n,this.geometry(key,()=>new ExtrudeGeometry(s,{depth:h,curveSegments:8,bevelEnabled:b>0,
      bevelSize:b,bevelThickness:b,bevelSegments:2}).rotateX(-Math.PI/2)),f,x,y,z);
  }
  bars(p:Group,n:string,key:string,items:Bar[],f:Finish|Material){
    return this.mesh(p,n,this.geometry(key,()=>{const blocks=items.map(([x,y,z,w,h,d])=>new BoxGeometry(w,h,d).translate(x,y,z));
      const g=mergeGeometries(blocks);blocks.forEach(b=>b.dispose());return g;}),f);
  }
  screw(p:Group,x:number,y:number,z:number,r=.053){
    const s=new Shape();s.absarc(0,0,r,0,Math.PI*2,true);const h=new Path();
    for(let i=0;i<36;i++){const a=i*Math.PI/18,rad=r*(.36+.08*Math.cos(6*a));if(i)h.lineTo(rad*Math.cos(a),rad*Math.sin(a));else h.moveTo(rad,0);}
    h.closePath();s.holes.push(h);this.plate(p,"Recessed fastener","screw/"+r,s,.013,.002,"steel",x,y,z);
    this.box(p,"Recess floor",x,y-.005,z,r*.85,.006,r*.85,"carbon",.002);
  }
  mark(p:Group,ch:string,x:number,y:number,z:number,h:number,f:Material){
    const g=this.geometry("mark/"+ch,()=>{
      const segs:BufferGeometry[]=[];
      for(const line of glyphs[ch]!)for(let i=1;i<line.length;i++){
        const [a,b]=line[i-1]!,[c,d]=line[i]!,dx=c-a,dz=d-b;
        segs.push(new BoxGeometry(Math.hypot(dx,dz)+.065,.031,.106).rotateY(-Math.atan2(dz,dx)).translate((a+c)/2-.5,0,(b+d)/2-.70));
      }
      const geom=mergeGeometries(segs);segs.forEach(s=>s.dispose());return geom;
    });
    const m=this.mesh(p,"Engraving "+ch,g,f,x,y,z);m.scale.setScalar(h/1.4);m.castShadow=false;return m;
  }
  dispose(){this.geo.forEach(g=>g.dispose());this.fin.forEach(m=>m.dispose());}
}

export function buildLinkingModes(initial:LinkingAssetState):CourseModel{
  const root=new Group();root.name="Program linking / object library and execution image";
  root.userData={lesson:"linking-modes",representation:"Software module and resolved-reference model; lengths encode the example's units"};
  const k=new Pieces(),parts=new Map<string,BenchPart>(),labels:CourseModel["bankLabels"]=[];
  const part=(id:string,label:string,detail:string,g:Group)=>{g.userData.partId=id;parts.set(id,{id,label,detail,object:g});return g;};
  const pale=k.ink("Module identity engraving","#fff5da"),dark=k.ink("Machine engraved scale","#344750");
  const steelInk=k.ink("Resolved reference inlay","#c7e5d4"),orange=k.ink("Logical call","#f38b35"),orangeLight=k.ink("Active call marker","#ffdb89");
  const blue=k.ink("Two-tone module loading guide","#ffffff");blue.vertexColors=true;
  const arrowBlue=k.ink("Module load direction","#398cff");
  const moves:{g:Group;y:number;dy:number}[]=[];
  const lift=(g:Group,dy:number)=>moves.push({g,y:g.position.y,dy});
  function folio(p:Group,name:string,id:Id){
    const folio=group(p,name),w=size[id]*pitch-.018;folio.userData.module=id;
    const block=plan([[-w/2+.073,-.38],[w/2-.15,-.38],[w/2,-.23],[w/2,.285],[w/2-.076,.365],[-w/2+.047,.365],[-w/2,.316],[-w/2,-.31]]);
    k.plate(folio,"Backing plate",id+"-under",block,.028,.005,"graphite");
    k.plate(folio,"Module leaves",id+"-leaves",block,.071,.004,"leaf",0,.036);
    k.plate(folio,"Enamel object module cover",id+"-top",block,.023,.005,id,0,.115);
    const seams:Bar[]=[];for(let i=0;i<size[id];i++)seams.push([-w/2+pitch*(i+.5),.145,.275,pitch*.68,.005,.035]);
    k.bars(folio,"One index per teaching unit",id+"-indices",seams,pale);
    k.mark(folio,id,-w/2+.226,.150,-.037,.343,pale);
    k.mark(folio,String(size[id]),w/2-.178,.150,.035,.148,pale);
    const margin=w-.81;
    if(margin>.16){const textLines:Bar[]=[];for(let i=0;i<3;i++)textLines.push([.045,.145,-.128+i*.074,margin*(1-.16*(i%2)),.003,.018]);
      k.bars(folio,"Object record lines",id+"-lines",textLines,"ivory");}
    const rule=k.box(folio,"Binding spine",-w/2+.035,.083,.027,.047,.095,.513,"steel",.009);rule.castShadow=false;
    return folio;
  }
  function feet(p:Group,w:number,d:number,z=0){
    for(const x of [-w/2,w/2])for(const side of [-1,1]){
      k.box(p,"Isolated support",x,.050,z+side*d/2,.19,.093,.19,"carbon",.039);
      k.box(p,"Support washer",x,.102,z+side*d/2,.226,.015,.226,"steel",.020);
    }
  }
  const archive=part("link-library","外存目标模块","A、B、C 的大小分别为 4、3、2 教学单位",group(root,"01 / backing object library",0,0,-1.02));
  feet(archive,5.05,1.03);
  const deck=rect(5.62,1.45,.13);for(const x of [-2.57,2.57])for(const z of [-.53,.53])bore(deck,x,z,.047);
  k.plate(archive,"Archive tray base casting","library-base",deck,.079,.010,"graphite",0,.111);
  const bezel=rect(5.62,1.45,.13);
  for(const id of ids)window(bezel,rect(size[id]*pitch+.11,.89,.066,sourceX[id],0));
  k.plate(archive,"Three open archive receiving apertures","library-bezel",bezel,.039,.007,"gunmetal",0,.206);
  for(const x of [-2.58,2.60])for(const z of [-.54,.54])k.screw(archive,x,.255,z);
  const src={} as Record<Id,Group>,dst={} as Record<Id,Group>,sourcePort={} as Record<Id,Group>,imagePort={} as Record<Id,Group>;
  for(const id of ids){
    const w=size[id]*pitch,well=part("link-source-"+id,"外存模块 "+id,id+" · "+size[id]+" 教学单位",group(archive,"External object "+id,sourceX[id],.193,0));
    k.box(well,"Archive liner",0,.019,0,w+.065,.038,.829,"carbon",.032);
    for(const x of [-w/2-.014,w/2+.014])k.box(well,"Side spring guide",x,.055,.039,.022,.045,.59,"steel",.007);
    const face=folio(well,"Persistent external module "+id,id);face.position.y=.044;face.userData.sourceModule=id;lift(face,.30);
    src[id]=face;sourcePort[id]=group(face,"Loading terminal / external "+id,w/2-.051,.169,.144);sourcePort[id].userData.loadSource=id;
  }

  const image=part("link-image","内存执行映像","只统计本例已装入的模块",group(root,"02 / contiguous execution image",0,0,1.00));
  feet(image,4.69,.99);
  const frame=rect(5.18,1.41,.11);for(const x of [-2.39,2.39])for(const z of [-.51,.51])bore(frame,x,z,.044);
  k.plate(image,"Execution image base","image-base",frame,.082,.008,"gunmetal",0,.111);
  const open=rect(5.18,1.41,.11);window(open,rect(4.24,.87,.055));
  k.plate(image,"Continuous image window / one open channel","image-window",open,.048,.006,"ivory",0,.204);
  for(const x of [-2.39,2.39])for(const z of [-.51,.51])k.screw(image,x,.259,z);
  const carriage=group(image,"Removable execution carrier",0,.193,0);lift(carriage,.39);
  k.box(carriage,"Single image bed",0,.014,0,4.20,.026,.834,"carbon",.022);
  for(const z of [-.412,.412])k.box(carriage,"Machined image guide edge",0,.052,z,4.21,.064,.025,"steel",.005);
  const scale:Bar[]=[];
  for(let i=0;i<=9;i++)scale.push([-2.07+pitch*i,.258,.536,.012,.005,i===0||i===4||i===7||i===9?.143:.081]);
  k.bars(image,"Nine teaching-unit graduations","image-ticks",scale,dark);
  for(const id of ids){
    const w=size[id]*pitch;
    const slot=part("link-image-"+id,"映像中的 "+id,id+" 尚未装入",group(carriage,"Execution image position "+id,imageX[id],0,0));
    k.box(slot,"Empty region liner",0,.031,0,w-.052,.013,.752,"lining",.014);
    const seams:Bar[]=[];for(let i=1;i<size[id];i++)seams.push([-w/2+i*pitch,.038,0,.012,.003,.55]);
    k.bars(slot,"Unoccupied unit divisions",id+"-empty-scale",seams,"gunmetal");
    const face=folio(slot,"Loaded image module "+id,id);face.position.y=.045;face.userData.imageModule=id;dst[id]=face;
    imagePort[id]=group(slot,"Loading terminal / image "+id,w/2-.051,.214,.144);imagePort[id].userData.loadTarget=id;
  }

  // The two independent splices show reference binding, even when the
  // execution image is empty. Neither splice counts as an invocation.
  const bindings=part("link-bindings","模块间引用","A 对 B、C 的调用关系分别连接",group(root,"03 / reference binding register",0,.222,-2.02));
  for(const x of [-2.17,2.17])k.box(bindings,"Reference rail foot",x,-.110,0,.19,.217,.39,"gunmetal",.023);
  k.plate(bindings,"Reference track mounting plate","reference-base",rect(5.12,.71,.067),.068,.006,"graphite");
  const movingSplices={} as Record<Target,Group>;
  const ends={} as Record<Target,Group>;
  const fixedInk=k.ink("Bound module reference","#ffdb80"),openInk=k.ink("Open reference contacts","#8e9c9f");
  const refSurfaces={} as Record<Target,Mesh[]>;
  const leads:{root:Group;start:Group;end:Group;rod:Mesh;arrow?:Mesh}[]=[];
  for(const [i,target] of targets.entries()){
    const z=i===0?.185:-.185,start=sourceX.A+(i===0?.51:-.44),end=sourceX[target];
    const branch=part("link-ref-"+target,"A → "+target+" 引用","尚未链接",group(bindings,"Independent symbol reference A to "+target,0,.075,z));
    branch.userData.linkTarget=target;lift(branch,.19);
    const stem=k.box(branch,"Reference stem",(start+end-.40)/2,.051,0,end-.40-start,.061,.079,openInk,.012);
    k.box(branch,"Symbol socket",end-.022,.054,0,.134,.099,.129,"gunmetal",.018);
    const contact=k.box(branch,"Target contact face",end-.097,.052,0,.018,.070,.066,openInk,.003);
    k.box(branch,"Reference origin seat",start,.040,0,.173,.082,.125,"gunmetal");
    const slider=group(branch,"Sliding reference tongue "+target,end-.44,.046,0);slider.userData.bindingTongue=target;
    const tongue=k.box(slider,"Brass binding tongue",0,.012,0,.311,.053,.074,openInk,.009);
    k.box(slider,"Reference keeper sleeve",-.035,.031,0,.104,.077,.116,"steel",.012);
    k.box(slider,"Connection witness",-.034,.072,0,.050,.005,.071,steelInk,.001);
    movingSplices[target]=slider;ends[target]=group(branch,"Contact / "+target,end-.094,.115,0);
    const finishes=[stem,contact,tongue];
    for(const output of [false,true]){
      const module=output?src[target]:src.A,x=output?0:start-sourceX.A;
      const seat=group(module,"Reference tab / "+(output?target:"A"+target),x,.164,-.322);
      const foot=k.box(seat,"Module-side reference contact",0,0,0,.103,.032,.098,openInk,.008);
      const entry=group(branch,"Binding terminal",output?end-.022:start,.062,0);
      const rod=k.mesh(branch,"Reference leg",k.geometry("reference-leg",()=>new CylinderGeometry(1,1,1,8)),openInk);
      const arrow=output?k.mesh(branch,"Resolved-reference direction",k.geometry("reference-arrow",()=>new ConeGeometry(.073,.139,6)),openInk):undefined;
      leads.push({root:branch,start:entry,end:seat,rod,arrow});finishes.push(foot,rod);if(arrow)finishes.push(arrow);
    }
    refSurfaces[target]=finishes;
  }
  const srcTag={id:"link-src",text:"外存目标模块",anchor:group(archive,"Library note on front bezel",-2.55,.253,.478),halfWidth:0,halfDepth:0};
  const destTag={id:"link-img",text:"执行映像 · 0 单位",anchor:group(image,"Image note on front bezel",2.33,.256,.429),halfWidth:0,halfDepth:0};
  const bindTag={id:"link-refs",text:"引用 · 未链接",anchor:group(bindings,"Reference note on carrier",-.32,.079,-.18),halfWidth:0,halfDepth:0};
  labels.push(srcTag,bindTag,destTag);

  const guides=group(root,"04 / schematic loading and invocation paths");guides.userData.presentationOnly=true;
  type Guide={g:Group;mesh:Mesh;arrow:Mesh;curve:CatmullRomCurve3;from:Group;to:Group;load:boolean};
  const guide=(name:string,from:Group,to:Group,loading:boolean):Guide=>{
    const g=group(guides,name);g.userData.guide=name;g.userData.kind=loading?"load":"call";
    const mesh=new Mesh(new BufferGeometry(),loading?blue:orange),arrow=new Mesh(k.geometry("arrow",()=>new ConeGeometry(.055,.137,7)),loading?arrowBlue:orange);
    mesh.name=loading?"Loading path":"Invocation trace";arrow.name="Forward direction";
    for(const node of [mesh,arrow]){node.userData.presentationOnly=true;node.raycast=()=>{};g.add(node);}
    return {g,mesh,arrow,curve:new CatmullRomCurve3(),from,to,load:loading};
  };
  const loadPaths={} as Record<Id,Guide>,fliers={} as Record<Id,Group>;
  for(const id of ids){
    loadPaths[id]=guide("load-"+id,sourcePort[id],imagePort[id],true);
    const moving=group(guides,"In-flight module "+id);moving.userData.movingModule=id;
    const body=folio(moving,"Moving logical copy",id);body.position.set(-(size[id]*pitch/2-.051),.029,-.144);
    moving.traverse(n=>{if(n instanceof Mesh){n.userData.presentationOnly=true;n.raycast=()=>{};}});fliers[id]=moving;
  }
  const caller=group(carriage,"A call site",imageX.A+.40,.217,.284),callee=group(carriage,"B entry point",imageX.B+.29,.217,.284);
  caller.userData.callSite="A";callee.userData.callSite="B";
  const invocation=guide("call-A-B",caller,callee,false),callMark=group(guides,"Finite A to B invocation marker");
  callMark.userData.callPulse=true;const markerMesh=new Mesh(k.geometry("pulse",()=>new SphereGeometry(.062,16,9)),orangeLight);
  markerMesh.userData.presentationOnly=true;markerMesh.raycast=()=>{};callMark.add(markerMesh);
  const routes=[...ids.map(id=>loadPaths[id]),invocation],up=pt(0,1,0),tangent=new Vector3();
  const colors=[new Color("#24529e"),new Color("#3797ff"),new Color("#daefff")];
  const instrument:LinkingInstrument={playback:null,cue:null};
  const airborne=new Map<Id,{u:number;scale:number}>();let callFraction:number|null=null;
  function pose(){
    for(const [id,{u,scale}] of airborne){
      const o=fliers[id];loadPaths[id].curve.getPointAt(u,o.position);o.scale.setScalar(scale);
    }
    if(callFraction!==null)invocation.curve.getPointAt(callFraction,callMark.position);
  }
  function refreshGuides(){
    for(const r of routes){
      const a=root.worldToLocal(r.from.getWorldPosition(new Vector3())),b=root.worldToLocal(r.to.getWorldPosition(new Vector3()));
      r.curve.points=r.load?[a,pt(a.x,a.y+.17,a.z+.29),pt((a.x+b.x)/2,Math.max(a.y,b.y)+.29,(a.z+b.z)/2),
        pt(b.x,b.y+.16,b.z-.29),b]:
        [a,pt(a.x+.045,a.y+.115,a.z+.335),pt(a.x+.22,a.y+.12,a.z+.556),
          pt(b.x-.21,b.y+.12,b.z+.556),pt(b.x-.043,b.y+.115,b.z+.335),b];
      r.curve.updateArcLengths();const segments=52,sides=7,g=new TubeGeometry(r.curve,segments,r.load?.024:.020,sides,false);
      if(r.load){
        const pos=g.getAttribute("normal"),v:number[]=[],tint=new Color();
        for(let i=0;i<pos.count;i++){const l=-.38*pos.getX(i)+.84*pos.getY(i)+.37*pos.getZ(i);
          if(l>.65)tint.copy(colors[1]!).lerp(colors[2]!,Math.min(1,(l-.65)/.34));
          else tint.copy(colors[0]!).lerp(colors[1]!,Math.max(0,Math.min(1,(l+.48)/.82)));
          v.push(tint.r,tint.g,tint.b);}
        g.setAttribute("color",new Float32BufferAttribute(v,3));
      }else{
        const original=g.index!.array,idx:number[]=[];
        for(let i=0;i<segments;i++)if(i%5<3)for(let j=0;j<sides*6;j++)idx.push(original[i*sides*6+j]!);
        g.setIndex(idx);
      }
      r.mesh.geometry.dispose();r.mesh.geometry=g;
      r.curve.getPointAt(.54,r.arrow.position);r.curve.getTangentAt(.54,tangent);r.arrow.quaternion.setFromUnitVectors(up,tangent);
    }
    pose();
  }
  function splice(target:Target,f:number){
    movingSplices[target].position.x=sourceX[target]-.44+.1785*f;
    for(const m of refSurfaces[target])m.material=f>=.998?fixedInk:openInk;
  }
  function showFacts(s:LinkingAssetState){
    root.userData.linkedTargets=[...s.linkedTargets];root.userData.loadedUnits=s.loadedUnits;image.userData.residentModules=[...s.residentModules];
    for(const id of ids){
      const present=s.residentModules.includes(id);
      src[id].userData.retained=true;dst[id].scale.setScalar(present?1:0);dst[id].userData.loadCount=s.loadCounts[id];
      parts.get("link-image-"+id)!.detail=id+" · "+size[id]+" 教学单位 · "+(present?"已装入":"未装入");
    }
    for(const target of targets){const linked=s.linkedTargets.includes(target);splice(target,linked?1:0);
      const p=parts.get("link-ref-"+target)!;p.object.userData.linked=linked;p.detail="A → "+target+" · "+(linked?"已链接":"尚未链接");}
    destTag.text="执行映像 · "+s.loadedUnits+" 单位";
    bindTag.text=s.linkedTargets.length?"已链接 "+s.linkedTargets.join("、"):"引用 · 未链接";
    parts.get("link-image")!.detail="本例已装入 "+s.loadedUnits+" 教学单位";
  }
  function clear(){airborne.clear();callFraction=null;callMark.visible=false;ids.forEach(id=>{fliers[id].visible=false;});
    instrument.playback=null;instrument.cue=null;}
  function presentation(s:LinkingAssetState){
    const loading=s.mode==="static"&&s.step===2||s.mode==="load"&&s.step===1;
    for(const id of ids)loadPaths[id].g.visible=loading||s.mode==="runtime"&&s.step===1&&id==="A";
    invocation.g.visible=s.mode==="static"?s.step===3:s.mode==="load"?s.step===2:s.step>=2;
  }
  let epoch=0,lastLift=-1;
  function update(s:CourseAssetState){
    if(s.topic!=="linking-modes")return;epoch++;clear();root.userData.mode=s.mode;showFacts(s);presentation(s);
  }
  const ease=(x:number)=>{const t=Math.max(0,Math.min(1,x));return t*t*(3-2*t);};
  function transition(before:CourseAssetState,after:CourseAssetState){
    if(before.topic!=="linking-modes"||after.topic!==before.topic||after.mode!==before.mode||after.step!==before.step+1)return;
    const add=after.residentModules.filter(id=>!before.residentModules.includes(id)),bind=after.linkedTargets.filter(id=>!before.linkedTargets.includes(id));
    const kind=add.length?"load":bind.length?"link":"call",firstB=after.mode==="runtime"&&after.step===2;
    const arrival=firstB?.73:.84,ticket=++epoch;let shown:boolean|undefined;
    return (t:number)=>{
      if(ticket!==epoch)return;
      if(t>=1){clear();showFacts(after);presentation(after);return;}
      const committed=t>=arrival-1e-10;
      if(shown!==committed){showFacts(committed?after:before);shown=committed;}
      airborne.clear();ids.forEach(id=>{fliers[id].visible=false;loadPaths[id].g.visible=false;});
      callFraction=null;callMark.visible=false;invocation.g.visible=false;instrument.cue=null;
      if(kind==="link"){
        instrument.playback=committed?null:{mode:after.mode,step:after.step,kind:"link",modules:[...bind]};
        bind.forEach((id,i)=>splice(id,ease((t-.09-i*.13)/(.64-i*.10))));
        if(!committed){
          const id=bind[Math.min(bind.length-1,Math.floor(t*bind.length/arrival))]!;
          instrument.cue={object:ends[id],text:"连接 "+id,kind:"link",module:id,progress:t};
        }
      }else if(kind==="load"&&!committed){
        instrument.playback={mode:after.mode,step:after.step,kind:"load",modules:[...add]};
        for(const [i,id] of add.entries()){
          const delay=firstB?.15:after.mode==="load"?.075+i*.094:.075;
          const u=ease((t-delay)/(arrival-delay));loadPaths[id].g.visible=!firstB||t>=delay;
          if(t<delay)continue;
          fliers[id].visible=true;airborne.set(id,{u,scale:.79+.055*Math.sin(Math.PI*u)});
        }
        for(const [i,id] of bind.entries())splice(id,ease((t-(firstB?.38:.24+i*.12))/(arrival-(firstB?.38:.24+i*.12))));
        const tracked=add.find(id=>airborne.has(id))??add[0]!;
        instrument.cue={object:airborne.has(tracked)?fliers[tracked]:firstB?caller:sourcePort[tracked],
          text:firstB&&t<.15?"首次调用 B":add.length===1?"装入 "+tracked:"装入 A、B、C",kind:"load",module:tracked,progress:t};
      }else if(kind==="call"||firstB&&committed){
        const raw=firstB?(t-arrival)/(1-arrival):t;
        invocation.g.visible=true;callMark.visible=true;callFraction=ease((raw-.07)/.84);
        instrument.playback={mode:after.mode,step:after.step,kind:"call",modules:["B"]};
        instrument.cue={object:callMark,text:"A 调用 B",kind:"call",module:"B",progress:t};
      }else{instrument.playback=null;presentation(after);}
      pose();
    };
  }
  function setExplode(amount:number){
    const t=Math.min(1,Math.max(0,amount));if(t===lastLift)return;lastLift=t;
    for(const m of moves)m.g.position.y=m.y+m.dy*t;
    for(const l of leads){
      const a=l.root.worldToLocal(l.start.getWorldPosition(new Vector3())),b=l.root.worldToLocal(l.end.getWorldPosition(new Vector3()));
      const axis=new Vector3().subVectors(b,a),len=axis.length();axis.normalize();
      l.rod.position.lerpVectors(a,b,.5);l.rod.quaternion.setFromUnitVectors(up,axis);l.rod.scale.set(.034,len,.034);
      if(l.arrow){l.arrow.position.lerpVectors(a,b,.78);l.arrow.quaternion.copy(l.rod.quaternion);}
    }
    refreshGuides();
  }
  setExplode(0);update(initial);
  return {root,parts,units:new Map(),datums:[],numerals:[],bankLabels:labels,signal:undefined,linkingInstrument:instrument,
    transitionDuration:1680,update,transition,setExplode,dispose(){epoch++;clear();for(const r of routes)r.mesh.geometry.dispose();k.dispose();root.clear();}};
}
