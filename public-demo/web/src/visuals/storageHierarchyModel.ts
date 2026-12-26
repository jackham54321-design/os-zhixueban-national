import {
  BoxGeometry, BufferGeometry, CatmullRomCurve3, Color, ConeGeometry, CylinderGeometry, DynamicDrawUsage, ExtrudeGeometry,
  Float32BufferAttribute, Group, LatheGeometry, Mesh, MeshBasicMaterial, MeshPhysicalMaterial, Path, Shape, ShapeUtils,
  SphereGeometry, TorusGeometry, Vector2, Vector3,
} from "three";
import { RoundedBoxGeometry } from "three/addons/geometries/RoundedBoxGeometry.js";
import type { CourseAssetState, HierarchyAssetState, StorageLevel } from "../courseAssetBridge";
import type { CopyMarker, CourseModel } from "./courseAssetModels";

type Point = [number,number];
type Solid = [number,number,number,number,number,number];
type Surface = "xy"|"xz";
type Finish = keyof typeof finishes;
// Surface finishes, not a colour code for storage speed or capacity.
const finishes = {
  laminate:["#24523e",.10,.46], mask:["#176244",.13,.39], maskBack:["#24523e",.12,.47],
  trace:["#3b7356",.30,.39], traceDark:["#174b36",.20,.48], laminateEdge:["#95835c",.27,.49],
  land:["#bd963d",.83,.26], flash:["#c9a04c",.71,.31], solder:["#b2b8b5",.79,.31],
  epoxy:["#232724",.06,.64], carbide:["#14191b",.31,.46], print:["#abb7a8",.06,.57],
  ceramic:["#9b7753",.08,.51], silicon:["#292c35",.31,.42], receiver:["#4c5660",.63,.32],
  aluminium:["#b3b7b6",.87,.33], nickel:["#c4c4bb",.91,.23], cut:["#b8bdbe",.86,.32],
  tim:["#81847e",.73,.46], copper:["#bf7337",.77,.30], dieGold:["#9b865c",.48,.43],
  dieA:["#46585a",.39,.44], dieB:["#47475f",.42,.46], dieC:["#766965",.45,.45],
  steel:["#9da5a6",.88,.27], blackSteel:["#353b3b",.77,.36], casting:["#333a3b",.68,.46],
  rubber:["#202323",.01,.80], media:["#b2b7bc",.98,.15], amber:["#c37a2d",.38,.35],
  cream:["#c6c6b7",.10,.49], ink:["#22292b",.26,.45], darkMetal:["#656f70",.81,.33],
} as const;

const addGroup=(parent:Group,name:string,x=0,y=0,z=0)=>{
  const g=new Group();g.name=name;g.position.set(x,y,z);parent.add(g);return g;
};
function contour(points:Point[],radius=.02) {
  const s=new Shape();
  const corners=points.map(([x,z],i)=>{
    const before=points[(i+points.length-1)%points.length]!,after=points[(i+1)%points.length]!;
    const l=Math.hypot(before[0]-x,before[1]-z),r=Math.hypot(after[0]-x,after[1]-z),t=Math.min(radius,.42*l,.42*r);
    return {x,z,a:[x+t*(before[0]-x)/l,z+t*(before[1]-z)/l],b:[x+t*(after[0]-x)/r,z+t*(after[1]-z)/r]};
  });
  const end=corners.at(-1)!;s.moveTo(end.b[0]!,-end.b[1]!);
  for(const c of corners){s.lineTo(c.a[0]!,-c.a[1]!);s.quadraticCurveTo(c.x,-c.z,c.b[0]!,-c.b[1]!);}
  s.closePath();return s;
}
function rect(w:number,d:number,r=.02,x=0,z=0){
  return contour([[x-w/2,z-d/2],[x+w/2,z-d/2],[x+w/2,z+d/2],[x-w/2,z+d/2]],r);
}
function roundHole(shape:Shape,x:number,z:number,r:number){
  const h=new Path();h.absarc(x,-z,r,0,Math.PI*2,true);shape.holes.push(h);
}
function roundOutline(r:number){const s=new Shape();s.absarc(0,0,r,0,Math.PI*2,false);return s;}

class Metalwork {
  materials=new Map<string,MeshPhysicalMaterial>();
  geometries=new Map<string,BufferGeometry>();
  finish(id:Finish){
    let m=this.materials.get(id);if(m)return m;
    const [color,metalness,roughness]=finishes[id];m=new MeshPhysicalMaterial({color,metalness,roughness});
    if(id==="mask"||id==="laminate"){m.clearcoat=.23;m.clearcoatRoughness=.41;}
    if(id==="silicon"){m.iridescence=.07;m.iridescenceThicknessMinimum=120;m.iridescenceThicknessMaximum=280;
      m.specularIntensity=.32;m.clearcoat=.045;m.clearcoatRoughness=.46;}
    if(id==="media"){m.clearcoat=.21;m.vertexColors=true;}
    m.name=id;this.materials.set(id,m);return m;
  }
  tint(key:string,base:Finish){
    const m=this.finish(base).clone();m.name=key;this.materials.set(key,m);return m;
  }
  form(key:string,build:()=>BufferGeometry){
    if(!this.geometries.has(key))this.geometries.set(key,build());return this.geometries.get(key)!;
  }
  mesh(p:Group,n:string,g:BufferGeometry,m:Finish|MeshPhysicalMaterial,x=0,y=0,z=0){
    const obj=new Mesh(g,typeof m==="string"?this.finish(m):m);obj.name=n;obj.position.set(x,y,z);
    obj.castShadow=true;obj.receiveShadow=true;p.add(obj);return obj;
  }
  box(p:Group,n:string,x:number,y:number,z:number,w:number,h:number,d:number,r:number,m:Finish|MeshPhysicalMaterial){
    const radius=Math.min(r,.46*w,.46*h,.46*d);
    return this.mesh(p,n,this.form(["b",w,h,d,radius].join("/"),()=>radius?new RoundedBoxGeometry(w,h,d,1,radius):new BoxGeometry(w,h,d)),m,x,y,z);
  }
  cyl(p:Group,n:string,x:number,y:number,z:number,r:number,h:number,m:Finish,segments=32){
    return this.mesh(p,n,this.form(["c",r,h,segments].join("/"),()=>new CylinderGeometry(r,r,h,segments)),m,x,y,z);
  }
  plate(p:Group,n:string,key:string,s:Shape,h:number,bevel:number,m:Finish|MeshPhysicalMaterial,x=0,y=0,z=0,axis:Surface="xz"){
    return this.mesh(p,n,this.form(key,()=>{
      // ExtrudeGeometry normalizes hole winding only when it also reverses
      // the outer contour. A clockwise outer loop still needs inward-facing
      // cavity walls, including in Blender's single-sided glTF materials.
      const section=s.holes.length?s.clone():s;
      section.holes=section.holes.map(hole=>{
        const points=hole.getPoints(8);
        return ShapeUtils.isClockWise(points)?new Path(points.reverse()):hole;
      });
      const g=new ExtrudeGeometry(section,{depth:h,bevelEnabled:bevel>0,bevelSize:bevel,bevelThickness:bevel,bevelSegments:2,curveSegments:8});
      return axis==="xz"?g.rotateX(-Math.PI/2):g;
    }),m,x,y,z);
  }
  ring(p:Group,n:string,x:number,y:number,z:number,r:number,t:number,m:Finish){
    const o=this.mesh(p,n,this.form(["t",r,t].join("/"),()=>new TorusGeometry(r,t,7,48)),m,x,y,z);o.rotation.x=-Math.PI/2;return o;
  }
  batch(p:Group,n:string,key:string,items:Solid[],m:Finish|MeshPhysicalMaterial){
    const geo=this.form(key,()=>{
      const cube=new BoxGeometry(),v=cube.getAttribute("position"),normal=cube.getAttribute("normal");
      const positions:number[]=[],normals:number[]=[],indices:number[]=[];
      items.forEach(([x,y,z,w,h,d],i)=>{
        for(let j=0;j<v.count;j++){
          positions.push(x+w*v.getX(j),y+h*v.getY(j),z+d*v.getZ(j));
          normals.push(normal.getX(j),normal.getY(j),normal.getZ(j));
        }
        for(const ix of cube.index!.array)indices.push(i*v.count+ix);
      });
      cube.dispose();const g=new BufferGeometry();g.setAttribute("position",new Float32BufferAttribute(positions,3));
      g.setAttribute("normal",new Float32BufferAttribute(normals,3));g.setIndex(indices);return g;
    });
    return this.mesh(p,n,geo,m);
  }
  tracks(p:Group,n:string,key:string,lines:Point[][],width:number,altitude:number,m:Finish|MeshPhysicalMaterial,axis:Surface="xz"){
    const geo=this.form(key,()=>{
      const pos:number[]=[],normal:number[]=[],idx:number[]=[];
      for(const line of lines)for(let i=1;i<line.length;i++){
        const [x0,y0]=line[i-1]!,[x1,y1]=line[i]!,dx=x1-x0,dy=y1-y0,len=Math.hypot(dx,dy);
        if(!len)continue;
        const ox=-dy*width/(2*len),oy=dx*width/(2*len),base=pos.length/3;
        for(const [x,y] of [[x0-ox,y0-oy],[x1-ox,y1-oy],[x1+ox,y1+oy],[x0+ox,y0+oy]]){
          if(axis==="xy"){pos.push(x!,y!,altitude);normal.push(0,0,1);}
          else{pos.push(x!,altitude,y!);normal.push(0,1,0);}
        }
        if(axis==="xy")idx.push(base,base+1,base+2,base,base+2,base+3);
        else idx.push(base,base+2,base+1,base,base+3,base+2);
      }
      const g=new BufferGeometry();g.setAttribute("position",new Float32BufferAttribute(pos,3));
      g.setAttribute("normal",new Float32BufferAttribute(normal,3));g.setIndex(idx);return g;
    });return this.mesh(p,n,geo,m);
  }
  bumps(p:Group,n:string,key:string,centres:Vector3[],r:number,m:Finish){
    const geo=this.form(key,()=>{
      const sphere=new SphereGeometry(r,8,5),v=sphere.getAttribute("position"),no=sphere.getAttribute("normal");
      const pos:number[]=[],nor:number[]=[],idx:number[]=[];
      centres.forEach((c,i)=>{for(let k=0;k<v.count;k++){pos.push(c.x+v.getX(k),c.y+v.getY(k),c.z+v.getZ(k));nor.push(no.getX(k),no.getY(k),no.getZ(k));}
        for(const ix of sphere.index!.array)idx.push(i*v.count+ix);});
      sphere.dispose();const g=new BufferGeometry();g.setAttribute("position",new Float32BufferAttribute(pos,3));
      g.setAttribute("normal",new Float32BufferAttribute(nor,3));g.setIndex(idx);return g;
    });return this.mesh(p,n,geo,m);
  }
  screw(p:Group,n:string,x:number,y:number,z:number,r:number){
    const fixture=addGroup(p,n,x,y,z);
    const shell=roundOutline(r),star=new Path();
    for(let j=0;j<48;j++){
      const a=2*Math.PI*j/48,radius=r*(.34+.087*Math.cos(6*a));
      if(j)star.lineTo(radius*Math.cos(a),radius*Math.sin(a));else star.moveTo(radius,0);
    }
    star.closePath();shell.holes.push(star);
    this.plate(fixture,"Torx head with formed recess","torx/"+r,shell,r*.18,r*.033,"steel");
    this.cyl(fixture,"Dark recess floor",0,-r*.023,0,r*.54,r*.036,"ink",20);
  }
  dispose(){this.materials.forEach(m=>m.dispose());this.geometries.forEach(g=>g.dispose());}
}

interface Feature { id:string; label:string; detail:string; object:Group }
interface TeachingTag { id:string; text:string; anchor:Group; halfWidth:number; halfDepth:number; resident:boolean; level:StorageLevel }
interface Lift { object:Group; start:Vector3; delta:Vector3 }
const levelNames:Record<StorageLevel,string>={register:"寄存器",cache:"Cache",memory:"主存",disk:"外存"};
const arrived=(progress:number)=>progress>=.86-1e-10;

// Three explicitly schematic connections. The two inter-device routes enter
// the open observation aisles; the short third link stays over the die.
function routePoints(source:StorageLevel,a:Vector3,b:Vector3){
  const at=(x:number,y:number,z:number)=>new Vector3(x,y,z);
  if(source==="disk")return [a,at(a.x-.18,a.y+.14,a.z-.14),at(a.x-.68,a.y+.22,a.z-.39),
    at(.58,Math.max(a.y+.08,b.y+.36),-2.125),at(.12,b.y+.39,-2.16),
    at(b.x+.41,b.y+.37,-2.12),at(b.x+.04,b.y+.30,b.z-.34),at(b.x,b.y+.13,b.z-.10),b];
  if(source==="memory")return [a,at(a.x+.04,a.y+.13,a.z+.18),at(a.x+.27,a.y+.15,-.70),
    at(-.60,Math.max(a.y+.13,b.y+.22),-.60),at(-.20,b.y+.24,-.35),
    at(-.19,b.y+.22,.47),at(-.45,b.y+.16,.79),at(b.x+.34,b.y+.085,b.z-.014),b];
  return [a,at(a.x-.13,a.y+.035,a.z+.023),at(a.x-.36,Math.max(a.y,b.y)+.047,b.z-.014),
    at(b.x+.15,b.y+.027,b.z),b];
}

function tubeBuffer(segments:number,sides:number){
  const size=(segments+1)*sides*3,indices:number[]=[];
  const g=new BufferGeometry();
  g.setAttribute("position",new Float32BufferAttribute(new Float32Array(size),3).setUsage(DynamicDrawUsage));
  g.setAttribute("normal",new Float32BufferAttribute(new Float32Array(size),3).setUsage(DynamicDrawUsage));
  for(let i=0;i<segments;i++)for(let j=0;j<sides;j++){
    const a=i*sides+j,b=i*sides+(j+1)%sides,c=a+sides,d=b+sides;
    indices.push(a,b,c,b,d,c);
  }
  g.setIndex(indices);return g;
}

function buildCopyRoutes(root:Group,tags:TeachingTag[]){
  const group=addGroup(root,"04 Teaching data paths / logical copy order");
  group.userData={representation:"Logical copy paths between storage levels; not electrical wiring",presentationOnly:true};
  const idle=new MeshBasicMaterial({color:"#73928c",toneMapped:false});
  const active=new MeshBasicMaterial({color:"#08786e",toneMapped:false});
  const arrowIdle=new MeshBasicMaterial({color:"#546f69",toneMapped:false});
  const arrowActive=new MeshBasicMaterial({color:"#075c53",toneMapped:false});
  const amber=new MeshBasicMaterial({color:"#ffbd52",toneMapped:false,depthTest:false,depthWrite:false});
  const light=new MeshBasicMaterial({color:"#fff4c5",toneMapped:false,depthTest:false,depthWrite:false});
  [idle,active,arrowIdle,arrowActive,amber,light].forEach((material,i)=>{
    material.name=["Quiet schematic route","Current teaching route","Direction marker","Current direction marker","Moving data pulse","Pulse leading edge"][i]!;
  });
  const arrowForm=new ConeGeometry(1,1,6),pulseForm=new SphereGeometry(1,16,10);
  function cueMesh(parent:Group,name:string,geometry:BufferGeometry,material:MeshBasicMaterial){
    const m=new Mesh(geometry,material);m.name=name;m.userData.presentationOnly=true;
    m.raycast=()=>{};parent.add(m);return m;
  }
  const head=addGroup(group,"Data pulse / transient teaching cue");
  head.userData.presentationOnly=true;
  const pulse=cueMesh(head,"Leading packet envelope",pulseForm,amber);
  pulse.scale.set(.048,.048,.100);pulse.renderOrder=22;
  const cap=cueMesh(head,"Luminous packet tip",pulseForm,light);
  cap.position.z=.039;cap.scale.set(.032,.032,.064);cap.renderOrder=23;
  head.visible=false;
  const segments=80,sides=8,tag=(level:StorageLevel)=>tags.find(t=>t.level===level)!.anchor;
  const edges=([["disk","memory"],["memory","cache"],["cache","register"]] as const).map(([source,target])=>{
    const internal=source==="cache",edge=addGroup(group,(internal?"On-die":"Inter-device")+" copying / "+source+" to "+target);
    edge.userData={source,target,internal,presentationOnly:true};
    const path=cueMesh(edge,"Directed route centreline",tubeBuffer(segments,sides),idle);
    const trail=cueMesh(edge,"Finite luminous trace",tubeBuffer(segments,sides),amber);
    trail.renderOrder=21;trail.visible=false;
    const arrows=(internal?[.53]:[.34,.70]).map((t,i)=>{
      const mesh=cueMesh(edge,"Forward arrow "+(i+1),arrowForm,arrowIdle);
      const r=internal?.041:.057;mesh.scale.set(r,internal?.101:.146,r);
      return {t,mesh};
    });
    return {source,target,edge,path,trail,arrows,curve:new CatmullRomCurve3(),internal};
  });
  type Edge=typeof edges[number];
  const up=new Vector3(0,1,0),forward=new Vector3(0,0,1),normal=new Vector3(),center=new Vector3(),tangent=new Vector3();
  const semantic:NonNullable<CourseModel["copyFlow"]>={duration:1520,playback:null,marker:null};
  let flying:Edge|undefined,fraction=0,arrivalScale=1;
  function placePulse(){
    if(!flying)return;
    const {curve,trail,internal}=flying;
    curve.getPointAt(fraction,head.position);curve.getTangentAt(fraction,tangent);
    head.quaternion.setFromUnitVectors(forward,tangent);
    head.scale.setScalar((internal?.73:1)*arrivalScale);head.visible=arrivalScale>0;
    const first=Math.max(0,Math.floor(segments*(fraction-(internal?.17:.098))));
    const last=Math.min(segments,Math.round(segments*fraction));
    trail.geometry.setDrawRange(first*sides*6,(last-first)*sides*6);
    trail.visible=last>first&&arrivalScale>.35;
  }
  function reshape(){
    for(const edge of edges){
      const {curve,path,trail,internal}=edge;
      const from=root.worldToLocal(tag(edge.source).getWorldPosition(new Vector3()));
      const to=root.worldToLocal(tag(edge.target).getWorldPosition(new Vector3()));
      curve.points=routePoints(edge.source,from,to);curve.updateArcLengths();
      const frames=curve.computeFrenetFrames(segments,false);
      for(const [mesh,r] of [[path,internal?.014:.021],[trail,internal?.026:.038]] as const){
        const p=mesh.geometry.getAttribute("position"),n=mesh.geometry.getAttribute("normal");
        for(let i=0;i<=segments;i++){
          const u=i/segments;curve.getPointAt(u,center);
          const radius=r*Math.min(1,.10+24*Math.min(u,1-u));
          for(let j=0;j<sides;j++){
            const angle=j/sides*2*Math.PI;
            normal.copy(frames.normals[i]!).multiplyScalar(Math.cos(angle)).addScaledVector(frames.binormals[i]!,Math.sin(angle));
            const k=i*sides+j;p.setXYZ(k,center.x+radius*normal.x,center.y+radius*normal.y,center.z+radius*normal.z);
            n.setXYZ(k,normal.x,normal.y,normal.z);
          }
        }
        p.needsUpdate=true;n.needsUpdate=true;mesh.geometry.computeBoundingSphere();mesh.geometry.computeBoundingBox();
      }
      for(const {mesh,t} of edge.arrows){
        curve.getPointAt(t,mesh.position);curve.getTangentAt(t,tangent);mesh.quaternion.setFromUnitVectors(up,tangent);
      }
    }
    placePulse();
  }
  function stop(){
    if(flying)flying.trail.visible=false;
    flying=undefined;head.visible=false;semantic.marker=null;semantic.playback=null;
  }
  function showRoute(state:HierarchyAssetState){
    stop();
    for(const edge of edges){
      const i=state.route.indexOf(edge.source);
      edge.edge.visible=i>=0&&state.route[i+1]===edge.target;
      const current=edge.edge.visible&&state.step>0&&i===state.step-1;
      edge.edge.userData.active=current;edge.path.material=current?active:idle;
      for(const a of edge.arrows)a.mesh.material=current?arrowActive:arrowIdle;
    }
  }
  function transfer(state:HierarchyAssetState,source:StorageLevel,target:StorageLevel,t:number){
    const edge=edges.find(e=>e.source===source&&e.target===target);
    if(!edge||t>=1){stop();return;}
    flying=edge;
    const travel=Math.min(1,Math.max(0,(t-.10)/.76));
    fraction=travel*travel*(3-2*travel);
    const phase:CopyMarker["phase"]=t<.10?"departure":arrived(t)?"arrival":"transit";
    arrivalScale=phase==="arrival"?Math.max(0,(1-t)/.14):1;
    semantic.marker={source,target,progress:fraction,phase,object:head};
    semantic.playback=phase==="arrival"?null:{mode:state.mode,step:state.step,target};
    placePulse();
  }
  return {semantic,showRoute,transfer,reshape,
    dispose(){stop();for(const edge of edges){edge.path.geometry.dispose();edge.trail.geometry.dispose();}
      arrowForm.dispose();pulseForm.dispose();for(const mat of [idle,active,arrowIdle,arrowActive,amber,light])mat.dispose();},
  };
}

export function buildStorageHierarchy(initial:HierarchyAssetState):CourseModel{
  const w=new Metalwork(),root=new Group();root.name="Storage hierarchy / independent hardware cutaways";
  const parts=new Map<string,Feature>(),labels:TeachingTag[]=[],lifts:Lift[]=[];
  const activeMaterials=new Map<StorageLevel,MeshPhysicalMaterial[]>();
  const inspect=(id:string,label:string,detail:string,g:Group,levels:StorageLevel[])=>{
    g.userData={...g.userData,partId:id,feature:label,levels};parts.set(id,{id,label,detail,object:g});return g;
  };
  const lift=(g:Group,dx:number,dy:number,dz:number)=>{lifts.push({object:g,start:g.position.clone(),delta:new Vector3(dx,dy,dz)});};
  function label(level:StorageLevel,anchor:Group){labels.push({id:"level-"+level,text:levelNames[level],anchor,halfWidth:0,halfDepth:0,resident:false,level});}

  // A section through a package, not a photo-derived floor plan for a named CPU.
  const cpu=inspect("cpu-package","CPU 封装","有机基板、硅片、STIM 与镀镍散热盖",addGroup(root,"01 CPU / section through package",-1.80,.03,.76),["register","cache"]);
  cpu.rotation.y=-.075;
  const pcb=addGroup(cpu,"Organic laminate package and contact lands");
  const packagePlan=contour([[-1.35,-1.05],[-.91,-1.05],[-.87,-.998],[-.74,-.998],[-.70,-1.05],[1.23,-1.05],
    [1.35,-.92],[1.35,1.05],[.80,1.05],[.76,.995],[.62,.995],[.58,1.05],[-1.35,1.05]],.014);
  w.plate(pcb,"Laminated package edge","cpu-lam-edge",packagePlan,.070,.004,"laminateEdge");
  w.plate(pcb,"Top organic substrate solder mask","cpu-top-mask",packagePlan,.006,.001,"laminate",0,.075,0);
  w.plate(pcb,"Land-side solder mask","cpu-land-mask",packagePlan,.004,.001,"maskBack",0,-.009,0);
  const lands:Solid[]=[];
  for(let ix=0;ix<33;ix++)for(let iz=0;iz<25;iz++){
    const x=(ix-16)*.077,z=(iz-12)*.078;
    if(Math.abs(x)<.51&&Math.abs(z)<.43||Math.abs(x)>1.14&&Math.abs(z)>.85)continue;
    lands.push([x,-.0125,z,.046,.005,.050]);
  }
  w.batch(pcb,"LGA contact field / illustrative grid","cpu-lands",lands,"land");
  const cpuCaps:Solid[]=[],cpuEnds:Solid[]=[];
  for(let ix=-3;ix<=3;ix++)for(let iz=-2;iz<=2;iz++){
    const x=ix*.132,z=iz*.14;cpuCaps.push([x,-.022,z,.074,.024,.039]);
    for(const s of [-1,1])cpuEnds.push([x+s*.033,-.0225,z,.012,.025,.041]);
  }
  w.batch(pcb,"Land-side decoupling capacitors","cpu-passives",cpuCaps,"ceramic");w.batch(pcb,"Capacitor solder ends","cpu-passive-ends",cpuEnds,"solder");
  const die=inspect("cpu-die","处理器硅片","同一硅片上的课程功能区示意",addGroup(cpu,"Monolithic processor die and functional overlay",0,.082,.04),["register","cache"]);
  lift(die,0,.22,0);
  w.box(die,"Underfill fillet",0,.0145,0,1.80,.029,1.11,.013,"rubber");
  w.box(die,"Single silicon substrate",0,.056,0,1.76,.054,1.075,.011,"silicon");
  const passivation=w.box(die,"Passivated silicon face",0,.0865,0,1.744,.007,1.055,.002,"silicon");passivation.userData.layout="Teaching illustration, not an SKU die photograph";
  const logic:Solid[]=[],routing:Point[][]=[];
  for(let row=0;row<2;row++)for(let col=0;col<4;col++){
    const x=-.752+col*.203,z=-.368+row*.238;
    for(let j=0;j<5;j++)logic.push([x,.093,z+j*.027,.163-(j%3)*.018,.004,.018]);
    for(let j=0;j<7;j++)routing.push([[x-.073+j*.019,z+.145],[x-.073+j*.019,z+.198],[x-.042+j*.019,z+.229]]);
  }
  w.batch(die,"Core logic blocks on passivation","cpu-logic-pattern",logic,"dieC");
  w.tracks(die,"Illustrative cell interconnect","cpu-core-wires",routing,.006,.096,"dieGold");
  const reg=inspect("register","寄存器","CPU 硅片内的寄存器功能区",addGroup(die,"Integrated register-file functional area",-.37,.091,.285),["register"]);
  const rm=w.tint("Register file active metallization","dieGold"),regLines:Solid[]=[];
  w.box(reg,"Register file region in the die plane",0,.002,0,.708,.004,.345,.0018,"dieA");
  for(let bank=0;bank<3;bank++)for(let row=0;row<9;row++)regLines.push([-.232+bank*.232,.006,-.127+row*.032,.191,.004,.009]);
  w.batch(reg,"Register file lanes / schematic","cpu-reg-lanes",regLines,rm);
  label("register",addGroup(reg,"Register functional anchor",0,.013,0));activeMaterials.set("register",[rm]);
  const cache=inspect("cache","Cache","CPU 硅片内的 SRAM 缓存功能区",addGroup(die,"Integrated SRAM macro bank",.435,.091,.073),["cache"]);
  const cm=w.tint("SRAM active metallization","dieA"),mats:Solid[]=[],wordLines:Solid[]=[];
  w.box(cache,"SRAM region in the die plane",0,.002,0,.755,.005,.829,.002,"silicon");
  for(let i=0;i<3;i++)for(let j=0;j<4;j++){
    const x=-.246+i*.248,z=-.302+j*.203;mats.push([x,.006,z,.223,.004,.169]);
    for(let k=0;k<8;k++)wordLines.push([x-.091+k*.025,.010,z,.007,.004,.152]);
  }
  w.batch(cache,"SRAM mats and sense-amplifier lanes","cpu-cache-mats",mats,"dieB");w.batch(cache,"SRAM word-line pattern","cpu-cache-words",wordLines,cm);
  activeMaterials.set("cache",[cm]);label("cache",addGroup(cache,"Cache functional anchor",0,.016,0));
  const keepMask:Point[]=[[-1.18,-.91],[1.15,-.91],[1.15,-.63],[.54,-.63],[.36,-.47],[-.78,-.47],[-.78,.49],[-.96,.69],[-1.18,.69]];
  const spreader=inspect("cpu-ihs","CPU 散热盖与导热层","剖开处露出芯片。STIM 在硅片和 IHS 之间",addGroup(cpu,"Sectioned nickel-plated heat spreader",0,.087,0),["register","cache"]);
  lift(spreader,-.10,.65,-.15);
  const rimShape=contour([[-1.21,-.935],[1.18,-.935],[1.18,-.72],[-.987,-.72],[-.987,.72],[-1.21,.72]],.047);
  w.plate(spreader,"Bonded flange and adhesive line","cpu-ihs-seal",rimShape,.024,.005,"rubber");
  w.plate(spreader,"Stepped IHS sidewall","cpu-ihs-flange",rimShape,.070,.008,"nickel",0,.037,0);
  const plating=w.tint("Nickel plating and cut copper interior","nickel");plating.vertexColors=true;
  const lid=w.plate(spreader,"Cut nickel-plated copper cap","cpu-ihs-section",contour(keepMask,.039),.075,.012,plating,0,.107,0);
  const wallPos=lid.geometry.getAttribute("position"),wallNormal=lid.geometry.getAttribute("normal"),crossSection:number[]=[];
  const exposedCopper=new Color("#d08b5a");
  for(let i=0;i<wallPos.count;i++){
    const x=wallPos.getX(i),z=wallPos.getZ(i),innerFace=Math.abs(wallNormal.getY(i))<.45&&(
      Math.abs(x+.78)<.038&&z>-.475||Math.abs(z+.47)<.04&&x>-.8&&x<.38||
      x>.34&&x<.565&&z>-.65&&z<-.45||Math.abs(z+.63)<.04&&x>.52);
    crossSection.push(...(innerFace?exposedCopper.toArray():[1,1,1]));
  }
  lid.geometry.setAttribute("color",new Float32BufferAttribute(crossSection,3));
  const tim=addGroup(cpu,"Solder thermal interface / retained section",0,.173,0);lift(tim,-.025,.43,-.045);
  w.plate(tim,"STIM thin layer above die, below IHS","cpu-stim-section",contour([[-.86,-.482],[.36,-.482],[.35,-.472],[-.783,-.472],[-.783,.43],[-.86,.43]],.004),.008,.001,"tim");
  const bypass:Solid[]=[];for(let i=0;i<10;i++)bypass.push([-.68+i*.155,.098,.801,.075,.026,.040]);
  w.batch(pcb,"Top-side substrate bypass capacitors","cpu-top-passives",bypass,"ceramic");

  // Local axes below are millimetres in the board drawing: X across, Y up,
  // positive Z on the FBGA side. Only this product's display scale is changed.
  const dimm=inspect("memory","主存 · DDR4 UDIMM","单面八颗 FBGA，双面共 288 个接点",addGroup(root,"02 DDR4 UDIMM / 1Rx8", -1.54,.348,-1.41),["memory"]);
  dimm.rotation.set(-1.04,-.016,.018);dimm.scale.setScalar(.0333);
  dimm.userData.mechanicalReference="Kingston KVR26N19S8/8, mechanical drawing p.2; original unbranded teaching reconstruction";
  const mainBoard=inspect("dimm-pcb","UDIMM 电路板","133.35 × 31.25 mm；非对称键位和双侧锁扣槽",
    addGroup(dimm,"FR-4 PCB / 133.35 × 31.25 mm"),["memory"]);
  const wide=133.35,high=31.25,hw=wide/2,hh=high/2,keyX=5.55;
  const edgeY=(x:number)=>-.5*high+.56*Math.min(1,Math.max(0,(Math.abs(x)-34)/27));
  const points:Point[]=[[-hw,-hh+1.16],[-hw+.72,-hh+.56],[-41,-hh+.56],[-31,-hh],[keyX-.83,-hh],
    [keyX-.83,-hh+2.60],[keyX-.63,-hh+3.12],[keyX+.63,-hh+3.12],[keyX+.83,-hh+2.60],[keyX+.83,-hh],
    [32,-hh],[42,-hh+.56],[hw-.72,-hh+.56],[hw,-hh+1.16],[hw,-hh+8.0],[hw-1.76,-hh+8.0],
    [hw-2.10,-hh+8.41],[hw-2.10,-hh+10.56],[hw-1.75,-hh+11.0],[hw,-hh+11.0],
    [hw,-hh+14.6],[hw-1.75,-hh+14.6],[hw-2.10,-hh+15.02],[hw-2.10,-hh+17.17],[hw-1.75,-hh+17.60],
    [hw,-hh+17.60],[hw,hh],[-hw,hh],[-hw,-hh+17.60],[-hw+1.75,-hh+17.60],[-hw+2.10,-hh+17.17],
    [-hw+2.10,-hh+15.02],[-hw+1.75,-hh+14.6],[-hw,-hh+14.6],[-hw,-hh+11.0],[-hw+1.75,-hh+11.0],
    [-hw+2.10,-hh+10.56],[-hw+2.10,-hh+8.41],[-hw+1.76,-hh+8.0],[-hw,-hh+8.0]];
  const boardShape=contour(points.map(([x,y])=>[x,-y]),.09);
  for(const x of [-64.775,64.775]){const hole=new Path();hole.absarc(x,-hh+2.7,.72,0,2*Math.PI,true);boardShape.holes.push(hole);}
  w.plate(mainBoard,"Glass epoxy milled perimeter and retention holes","dimm-fibre",boardShape,1.10,0,"laminateEdge",0,0,-.55,"xy");
  w.plate(mainBoard,"Front green solder mask","dimm-mask-a",boardShape,.045,0,"mask",0,0,.55,"xy");
  w.plate(mainBoard,"Back green solder mask","dimm-mask-b",boardShape,.045,0,"maskBack",0,0,-.595,"xy");
  for(const side of [1,-1]){
    const fingers:Solid[]=[];
    for(let i=0;i<144;i++){
      // 76 gaps × 0.85 = 64.60 mm; 66 gaps × 0.85 = 56.10 mm.
      const x=i<77?-hw+3.35+i*.85:hw-3.35-(143-i)*.85;
      fingers.push([x,edgeY(x)+1.49,side*.615,.588,2.67,.034]);
    }
    const fingerBank=w.batch(mainBoard,(side>0?"Front":"Back")+" / 144 gold fingers","dimm-contacts-"+side,fingers,"land");
    fingerBank.userData={contacts:144,side:side>0?"front":"back"};
  }
  // The eight component positions and the central SPD follow the front view.
  const dramTint=w.tint("DRAM array / functional corner witness","darkMetal"),chipXs=[-52.45,-38.25,-24.05,-9.85,11.35,25.55,39.75,53.95];
  const frontRoutes:Point[][]=[],reverseRoutes:Point[][]=[],caps:Solid[]=[],ends:Solid[]=[],viaDots:Vector3[]=[];
  const silk:Point[][]=[],printed:Point[][]=[];
  function componentOutline(x:number,y:number,sx:number,sy:number){
    for(const a of [-1,1])for(const b of [-1,1])silk.push([[x+a*(sx-.68),y+b*sy],[x+a*sx,y+b*sy],[x+a*sx,y+b*(sy-.68)]]);
  }
  for(const [i,x] of chipXs.entries()){
    const packageGroup=inspect("dram-"+(i+1),"DRAM 颗粒 "+(i+1),"正面 1G × 8 FBGA 教学外形",addGroup(dimm,"U"+(i+1)+" / fine-pitch ball grid array",x,2.05,.60),["memory"]);
    lift(packageGroup,0,0,4.65);
    const balls:Vector3[]=[];for(const sx of [-1,1])for(let col=0;col<3;col++)for(let row=0;row<8;row++)
      balls.push(new Vector3(sx*(1.36+col*.82),(row-3.5)*.82,.173));
    w.bumps(packageGroup,"Representative FBGA standoffs, not a pinout","dimm-solder-balls",balls,.178,"solder");
    w.box(packageGroup,"Organic FBGA carrier",0,0,.456,9.56,11.3,.21,.09,"laminate");
    w.box(packageGroup,"Matte epoxy package",0,0,.9435,9.51,11.24,.765,.22,"epoxy");
    w.tracks(packageGroup,"DRAM functional corner marks","dimm-residency-edge",[[[-4.06,-3.99],[-4.06,-4.92],[-3.00,-4.92]],
      [[4.06,3.99],[4.06,4.92],[3.00,4.92]]],.13,1.329,dramTint,"xy");
    const dimple=w.cyl(packageGroup,"Package pin-one laser dot",-3.82,4.65,1.337,.27,.022,"darkMetal",16);dimple.rotation.x=Math.PI/2;
    w.tracks(packageGroup,"Laser-marked component orientation","dram-laser",[[[-2.9,3.63],[-.18,3.63]],[[-2.9,3.24],[-1.12,3.24]]],.105,1.353,"print","xy");
    componentOutline(x,2.05,5.04,5.94);
    for(let pin=0;pin<9;pin++){
      const entry=x-3.5+pin*.83,terminal=x-2.66+pin*.66,low=-11.39+(pin%3)*.35;
      frontRoutes.push([[entry,low],[entry,-8.72+pin*.16],[terminal,-7.1+pin*.14],[terminal,-3.63]]);
      reverseRoutes.push([[entry,-10.94],[entry,-7.0+pin*.19],[entry+2.64,-4.36+pin*.19],[entry+2.64,7.7]]);
      viaDots.push(new Vector3(terminal,-4.85+(pin%2)*.50,.595));
    }
    for(const dx of [-2.43,.92]){
      const px=x+dx,y=10.40;caps.push([px,y,.88,1.22,.62,.56]);
      for(const sign of [-1,1])ends.push([px+sign*.53,y,.88,.23,.66,.57]);
    }
    printed.push([[x-2.54,10.80],[x-2.54,11.88],[x+1.47,11.88]]);
  }
  activeMaterials.set("memory",[dramTint]);
  w.tracks(mainBoard,"Front solder-masked fanout","dimm-front-routes",frontRoutes,.145,.604,"trace","xy");
  const reverse=w.tracks(mainBoard,"Back solder-masked signal fanout","dimm-back-routes",reverseRoutes,.115,.604,"trace","xy");reverse.rotation.y=Math.PI;
  w.tracks(mainBoard,"Assembly silkscreen corner marks","dimm-outline",silk,.13,.614,"print","xy");
  w.tracks(mainBoard,"Capacitor field return routing","dimm-cap-routing",printed,.16,.604,"trace","xy");
  w.bumps(mainBoard,"Plated microvia land field","dimm-vias",viaDots,.133,"flash");
  w.batch(mainBoard,"SMD decoupling bodies","dimm-caps",caps,"ceramic");w.batch(mainBoard,"Tinned MLCC terminations","dimm-cap-ends",ends,"solder");
  const reverseSmd:Solid[]=[],reverseEnds:Solid[]=[];
  for(const x of chipXs)for(const dx of [-2,1.1]){
    reverseSmd.push([x+dx,-1.7,-.84,1.20,.61,.49]);
    for(const sign of [-1,1])reverseEnds.push([x+dx+sign*.51,-1.7,-.85,.22,.64,.51]);
  }
  w.batch(mainBoard,"Underside decouplers","dimm-back-caps",reverseSmd,"ceramic");w.batch(mainBoard,"Underside solder ends","dimm-back-solder",reverseEnds,"solder");
  const spd=inspect("spd","SPD EEPROM","独立的串行存在检测 EEPROM",addGroup(dimm,"SPD / serial presence-detect EEPROM",2.35,-3.09,.60),["memory"]);
  lift(spd,0,0,3.12);w.box(spd,"Eight-lead EEPROM moulding",0,0,.65,3.18,3.48,1.04,.18,"epoxy");
  const spdPins:Solid[]=[];for(let i=0;i<4;i++)for(const sign of [-1,1])spdPins.push([-.99+i*.66,sign*1.82,.23,.29,.77,.34]);
  w.batch(spd,"EEPROM leads","dimm-spd-leads",spdPins,"solder");
  label("memory",addGroup(parts.get("dram-4")!.object,"Main memory annotation / FBGA array",0,0,1.37));

  const drive=buildOpenDrive(w,root,inspect,lift);
  activeMaterials.set("disk",[drive.recorded]);label("disk",drive.anchor);
  const baseColors=new Map<MeshPhysicalMaterial,Color>();
  const baseDetails=new Map([...parts].map(([id,p])=>[id,p.detail]));
  for(const materials of activeMaterials.values())for(const material of materials){
    material.userData.courseResidentSurface=true;baseColors.set(material,material.color.clone());
  }
  const accent=new Color("#4b9b90"),glow=new Color("#35877b"),restingGlow=.064;
  const routes=buildCopyRoutes(root,labels);
  let generation=0,lastLift=-1;
  function showCopies(state:HierarchyAssetState,pending?:StorageLevel){
    for(const tag of labels){
      const level=tag.level,present=state.residentLevels.includes(level)&&level!==pending,part=parts.get(level)!;
      tag.resident=present;tag.text=levelNames[level]+(present?" · D":"");
      tag.anchor.userData={annotation:level,resident:present};
      part.object.userData.hasD=present;part.object.userData.courseSelected=state.selectedLevel===level;
      part.detail=baseDetails.get(level)!+" · "+(level===pending?"正在接收 D":present?"已有数据 D":"暂无数据 D")+
        (level==="register"&&state.cpuReady&&present?" · CPU 已取得 D":"");
      for(const material of activeMaterials.get(level)!){
        material.color.copy(baseColors.get(material)!);
        if(present)material.color.lerp(accent,level==="disk"?.26:level==="memory"?.43:.25);
        material.emissive.copy(glow);material.emissiveIntensity=present?restingGlow:0;
      }
    }
  }
  function update(state:CourseAssetState){
    if(state.topic!=="storage-hierarchy")return;
    generation++;routes.showRoute(state);showCopies(state);
  }
  function transition(before:CourseAssetState,after:CourseAssetState){
    if(before.topic!=="storage-hierarchy"||after.topic!==before.topic||before.mode!==after.mode||after.step!==before.step+1)return;
    const source=after.route[after.step-1],target=after.route[after.step];
    if(!source||!target||!before.residentLevels.includes(source)||before.residentLevels.includes(target)||!after.residentLevels.includes(target))return;
    const ticket=++generation;let pending:boolean|undefined;
    return (t:number)=>{
      if(ticket!==generation)return;
      const travelling=!arrived(t);
      if(pending!==travelling){showCopies(after,travelling?target:undefined);pending=travelling;}
      routes.transfer(after,source,target,t);
      if(!travelling)for(const mat of activeMaterials.get(target)!)
        mat.emissiveIntensity=restingGlow+(t>=1?0:.22*Math.sin(Math.PI*(t-.86)/.14));
    };
  }
  root.userData={lesson:initial.topic,layout:"Independent component display scales",dieLayout:"Illustrative functional regions",
    dataEncoding:"Surface highlights and projected state annotations"};
  function setExplode(amount:number){
    const t=Math.min(1,Math.max(0,amount));if(t===lastLift)return;lastLift=t;
    for(const item of lifts)item.object.position.copy(item.start).addScaledVector(item.delta,t);
    routes.reshape();
  }
  setExplode(0);update(initial);
  return {root,parts,units:new Map(),datums:[],numerals:[],bankLabels:labels,signal:undefined,update,transition,copyFlow:routes.semantic,setExplode,
    dispose(){generation++;routes.dispose();w.dispose();root.clear();},
  };
}

type Inspect=(id:string,label:string,detail:string,object:Group,levels:StorageLevel[])=>Group;
type MoveLayer=(group:Group,dx:number,dy:number,dz:number)=>void;

// Original geometry of a two-platter mechanism. Y is the spindle axis. Each
// suspension and its neighbouring media retain clearance throughout the lift.
function buildOpenDrive(w:Metalwork,root:Group,inspect:Inspect,lift:MoveLayer){
  const drive=inspect("disk","外存 · 机械硬盘","开盖双盘片硬盘，底部为控制板与 SATA 接口",
    addGroup(root,"03 HDD / exposed head disk assembly",2.25,.225,-.08),["disk"]);
  drive.rotation.y=-.075;
  const part=(id:string,name:string,detail:string,english:string,parent=drive,x=0,y=0,z=0)=>
    inspect(id,name,detail,addGroup(parent,english,x,y,z),["disk"]);
  const base=part("hdd-casting","硬盘铸铝底座","机加工密封面、盖板螺孔和腔体","Die-cast aluminium base and machined land");
  lift(base,0,.33,0);
  const outline:Point[]=[[-1.41,-1.86],[-1.28,-2.01],[1.25,-2.01],[1.43,-1.83],[1.43,1.78],
    [1.30,1.99],[-1.20,1.99],[-1.42,1.81]];
  const inside:Point[]=[[-1.315,-1.60],[-1.08,-1.91],[.99,-1.91],[1.33,-1.59],[1.33,1.35],
    [1.18,1.48],[1.18,1.81],[.97,1.90],[-1.04,1.90],[-1.32,1.62]];
  const coverBolts:Point[]=[[-1.20,-1.826],[1.20,-1.826],[-1.365,-.21],[1.38,-.21],[-1.21,1.77],[1.27,1.7]];
  const floorPlan=contour(outline,.119);
  w.plate(base,"Cast HDA bottom pan","hdd-base",floorPlan,.106,.017,"casting");
  const wall=contour(outline,.119);wall.holes.push(contour(inside,.148));
  for(const [x,z] of coverBolts)roundHole(wall,x,z,.036);
  w.plate(base,"Open perimeter wall with tapped cover holes","hdd-case-wall",wall,.469,.010,"casting",0,.109,0);
  w.plate(base,"Machined aluminium sealing face","hdd-rim",wall,.012,.004,"cut",0,.587,0);
  for(const [index,[x,z]] of coverBolts.entries()){
    w.cyl(base,"Thread shadow "+(index+1),x,.132,z,.033,.014,"ink",16);
  }
  const ribs:Point[][]=[];
  for(const x of [-1,1])for(let k=0;k<4;k++){
    const z=.82+k*.19;
    ribs.push([[x*1.29,z],[x*1.12,z-.12],[x*.99,z-.13]]);
  }
  w.tracks(base,"Cast reinforcement ribs in actuator pocket","hdd-pan-ribs",ribs,.042,.123,"darkMetal");

  const pz=-.535,outer=1.245,inner=.254;
  const motor=part("hdd-spindle","无刷主轴与夹环","同轴定位盘片的轮毂、隔圈及有沉孔的压盘","Spindle motor / hub, spacers and clamp",drive,0,0,pz);
  const rotor=addGroup(motor,"Motor base and lower hub shoulder");lift(rotor,0,.42,0);
  const profile=[new Vector2(.02,.126),new Vector2(.365,.126),new Vector2(.365,.181),new Vector2(.340,.203),
    new Vector2(.275,.212),new Vector2(.271,.300),new Vector2(.249,.313),new Vector2(.249,.342),new Vector2(.12,.342)];
  w.mesh(rotor,"Turned aluminium rotor",w.form("hdd-hub-turn",()=>new LatheGeometry(profile,64)),"aluminium");
  const barrel=addGroup(motor,"Between-platter spacing collar");lift(barrel,0,.73,0);
  const spacer=roundOutline(.284);roundHole(spacer,0,0,.225);
  w.plate(barrel,"Machined cylindrical disc spacer","hdd-spacer",spacer,.151,.003,"nickel",0,.354,0);
  const pack=part("hdd-media","磁记录盘片","两个盘片共轴安装。着色区表示本题的数据位置","Magnetic platter stack",drive,0,0,pz);
  const record=w.tint("Magnetic recording region / data D","steel");
  // Both faces of each annulus, the edge and the bore are editable surfaces.
  // Broad, weak colour variation approximates radial brushing at this scale.
  const diskFace=w.form("hdd-recording-medium",()=>mediaGeometry(inner,outer));
  const media:Group[]=[];
  for(const [i,y] of [.335,.523].entries()){
    const disk=addGroup(pack,"Platter "+(i+1)+" / magnetic coating",0,y,0);
    lift(disk,0,i===0?.64:.91,0);media.push(disk);
    w.mesh(disk,"Polished magnetic medium "+(i+1),diskFace,"media");
  }
  const recordingSector=w.mesh(media[1]!,"Recording region on upper face",
    w.form("hdd-sector",()=>annularSector(.82,1.075,-2.29,-2.01)) ,record,0,.0152,0);
  record.polygonOffset=true;record.polygonOffsetFactor=-1;record.polygonOffsetUnits=-1;
  recordingSector.userData.representation="Abstract area on the magnetic surface, not a drawn physical sector";
  const anchor=addGroup(media[1]!,"External storage annotation / recording region",.955*Math.cos(-2.15),.019,.955*Math.sin(-2.15));
  const clamp=addGroup(motor,"Upper retaining spring and clamp screws");lift(clamp,0,1.08,0);
  const clampShape=roundOutline(.319);roundHole(clampShape,0,0,.116);
  for(let i=0;i<6;i++){
    const a=i*Math.PI/3,x=.235*Math.cos(a),z=.235*Math.sin(a);
    roundHole(clampShape,x,z,.038);
    const b=a+Math.PI/6;roundHole(clampShape,.253*Math.cos(b),.253*Math.sin(b),.023);
    w.screw(clamp,"Clamp screw "+(i+1),x,.5755,z,.046);
  }
  w.plate(clamp,"Stamped spindle clamp with twelve recesses","hdd-spindle-clamp",clampShape,.028,.004,"nickel",0,.542,0);
  w.ring(clamp,"Turned centre lip",0,.576,0,.126,.010,"aluminium");
  w.cyl(clamp,"Recessed spindle end",0,.549,0,.112,.030,"steel",48);
  w.cyl(clamp,"Axial bore",0,.566,0,.035,.006,"ink",24);

  const pivot=part("hdd-actuator","磁头执行器与轴承","铝合金转臂、薄片悬架和磁头绕同一轴承摆动",
    "Rotary head actuator and suspension stack",drive,-.36,0,.94);pivot.rotation.y=.90;
  const bearing=addGroup(pivot,"Actuator pivot and bearing seats");lift(bearing,0,.65,0);
  w.cyl(bearing,"Stationary bearing boss",0,.185,0,.199,.122,"blackSteel",48);
  w.cyl(bearing,"Bearing spindle through arm bores",0,.431,0,.113,.354,"steel",48);
  const rotorCap=addGroup(pivot,"Upper bearing retainer");lift(rotorCap,0,.99,0);
  w.ring(rotorCap,"Bright bearing bevel",0,.670,0,.133,.020,"steel");w.screw(rotorCap,"Actuator bearing retainer",0,.662,0,.091);
  const arms:Point[]=[[-.17,-.083],[-.087,-.166],[.093,-.173],[.253,-.143],[.476,-.128],[.659,-.102],
    [.945,-.070],[1.008,-.051],[1.008,.056],[.868,.074],[.670,.109],[.375,.147],[.173,.173],[-.068,.172],[-.172,.092]];
  const armPlan=contour(arms,.039);roundHole(armPlan,0,0,.123);
  armPlan.holes.push(rect(.251,.116,.049,.377,0),rect(.192,.086,.039,.671,0));roundHole(armPlan,.891,0,.036);
  const terminations:Group[]=[];
  for(const [index,y] of [.252,.434,.621].entries()){
    const arm=addGroup(pivot,["Lower actuator arm","Intermediate actuator arm","Upper actuator arm"][index]!,0,y,0);
    lift(arm,0,[.60,.78,.95][index]!,0);
    w.plate(arm,"Aluminium arm with pierced lightening holes","hdd-arm",armPlan,.025,.004,"aluminium");
    for(const facing of (index===0?[1]:index===2?[-1]:[-1,1])){
      const spring=addGroup(arm,(facing>0?"Upper-facing":"Lower-facing")+" head gimbal assembly",.899,facing>0?.020:.002,facing>0?.005:-.005);
      spring.rotation.z=facing*(facing>0?.020:.101);
      const springPlan=contour([[-.01,-.067],[.123,-.068],[.17,-.050],[.33,-.032],[.45,-.028],
        [.55,-.019],[.58,0],[.55,.019],[.45,.028],[.33,.035],[.17,.050],[.123,.068],[-.01,.067]],.008);
      springPlan.holes.push(contour([[.14,-.026],[.325,-.013],[.41,0],[.325,.013],[.14,.026]],.010));
      w.plate(spring,"Etched stainless load beam and flexure","hdd-load-beam",springPlan,.008,.0015,"steel");
      w.tracks(spring,"Head trace on polyimide gimbal","hdd-head-trace",[[[.02,-.044],[.115,-.044],[.25,-.027],[.48,-.013],[.54,0]]],.009,.012,"amber");
      const tip=addGroup(spring,"Head slider and transducer",.535,facing>0?.014:-.012,0);
      w.box(tip,"Ceramic slider, flying gap enlarged for display",0,0,0,.065,.020,.047,.004,"carbide");
      w.box(tip,"Trailing edge head metallization",.029,0,0,.007,.021,.047,.001,"dieGold");terminations.push(tip);
    }
    w.tracks(arm,"Head circuit routed along arm flank","hdd-arm-signal",[[[.005,.145],[.22,.145],[.4,.126],[.66,.094],[.902,.064]]],.012,.032,"amber");
  }
  terminations.forEach((g,i)=>{g.userData.head=i+1;});

  const vcm=part("hdd-vcm","音圈电机","铜绕组在上下磁轭之间摆动；上磁轭作局部剖切","Voice-coil motor / sectioned upper yoke",pivot);
  const yokeOutline:Point[]=[[-.27,-.16],[-.61,-.35],[-.89,-.315],[-.989,-.14],[-.995,.152],[-.881,.337],[-.619,.365],[-.27,.17]];
  const magnetOutline:Point[]=[[-.469,-.141],[-.657,-.266],[-.830,-.227],[-.90,-.12],[-.91,.094],[-.838,.207],[-.661,.257],[-.474,.150]];
  const lowerYoke=addGroup(vcm,"Lower flux return plate and magnet");lift(lowerYoke,0,.49,0);
  w.plate(lowerYoke,"Lower steel pole shoe","hdd-yoke-lower",contour(yokeOutline,.052),.051,.012,"steel",0,.215,0);
  w.plate(lowerYoke,"Curved permanent pole magnet","hdd-magnet",contour(magnetOutline,.049),.06,.009,"darkMetal",0,.275,0);
  const coil=addGroup(vcm,"Moving coil and former");lift(coil,0,.78,0);
  const former=contour([[-.115,-.092],[-.657,-.274],[-.849,-.191],[-.876,.13],[-.721,.275],[-.119,.094]],.044);
  former.holes.push(contour([[-.353,-.011],[-.68,-.166],[-.775,-.097],[-.77,.077],[-.684,.153]],.045));
  w.plate(coil,"Coil bobbin attached to actuator","hdd-bobbin",former,.043,.006,"epoxy",0,.390,0);
  for(let t=0;t<7;t++){
    const offset=t*.009,turn=contour([[-.275-offset,-.022],[-.662,-.244+offset],[-.823+offset,-.161],
      [-.846+offset,.128],[-.710,.245-offset],[-.288-offset,.052]],.037);
    turn.holes.push(contour([[-.285-offset,-.019],[-.663,-.236+offset],[-.817+offset,-.155],[-.839+offset,.121],[-.708,.238-offset],[-.297-offset,.048]],.033));
    w.plate(coil,"Copper winding "+(t+1),"hdd-winding-"+t,turn,.012,.0015,"copper",0,.437,0);
  }
  const upperYoke=addGroup(vcm,"Cut upper yoke / fixed columns and screws");lift(upperYoke,0,1.09,0);
  const yokeCut=contour([[-.486,-.21],[-.62,-.352],[-.90,-.316],[-.99,-.138],[-.996,.152],[-.888,.337],
    [-.648,.359],[-.448,.235],[-.559,.153],[-.715,.212],[-.845,.107],[-.844,-.088],[-.715,-.202],[-.563,-.131]],.046);
  const posts:Point[]=[[-.907,-.161],[-.889,.216],[-.607,.281]];
  for(const [x,z] of posts)roundHole(yokeCut,x,z,.031);
  w.plate(upperYoke,"Zinc-plated upper flux return, cutaway","hdd-yoke-cut",yokeCut,.063,.011,"nickel",0,.553,0);
  for(const [i,[x,z]] of posts.entries()){
    w.cyl(lowerYoke,"Fixed yoke support "+(i+1),x,.408,z,.055,.265,"blackSteel",24);
    w.screw(upperYoke,"Yoke screw "+(i+1),x,.625,z,.047);
  }

  const flex=part("hdd-flex","执行器柔性排线","弯曲的聚酰亚胺排线把磁头信号引向底部控制板","Head preamplifier and folded flexible circuit");
  lift(flex,0,.78,0);
  const path=new CatmullRomCurve3([new Vector3(-.235,.391,1.069),new Vector3(-.128,.395,1.24),
    new Vector3(.10,.390,1.49),new Vector3(.43,.389,1.59),new Vector3(.68,.386,1.49),new Vector3(.77,.361,1.31)]);
  w.mesh(flex,"Curved polyimide ribbon substrate",w.form("hdd-fpc",()=>flexGeometry(path,.169,.010)),"amber");
  for(let i=0;i<6;i++)w.mesh(flex,"FPC conductor "+(i+1),w.form("hdd-fpc-trace-"+i,
    ()=>flexGeometry(path,.006,.0015,-.054+i*.021,.0062)),"land");
  w.box(flex,"Head connector stiffener",.77,.351,1.30,.239,.148,.103,.01,"laminate");
  w.box(flex,"Preamplifier package",-.184,.394,1.138,.098,.09,.04,.007,"epoxy");
  const flexPins:Solid[]=[];for(let i=0;i<12;i++)flexPins.push([.676+i*.017,.305,1.341,.010,.052,.025]);
  w.batch(flex,"Controller feed-through contacts","hdd-flex-pins",flexPins,"land");
  const ramp=addGroup(base,"Off-media head unloading ramp",.716,0,.596);
  // The actual air-bearing clearance is deliberately enlarged, as are the
  // reliefs on the suspension, so their relative positions survive orbiting.
  for(let i=0;i<3;i++)w.box(ramp,"Load ramp ledge "+(i+1),.009*i,.282+i*.117,.035,.138,.037,.164,.015,"cream");
  w.box(ramp,"Injection-moulded ramp spine",.064,.371,.104,.061,.275,.067,.014,"cream");

  buildDriveElectronics(w,drive,part);
  return {recorded:record,anchor};
}

function mediaGeometry(inner:number,outer:number){
  const profile:Vector2[]=[new Vector2(inner,-.012),new Vector2(inner+.004,-.015),
    new Vector2(outer-.004,-.015),new Vector2(outer,-.011),new Vector2(outer,.011),new Vector2(outer-.004,.015)];
  for(let i=1;i<=18;i++)profile.push(new Vector2(outer-.004-(outer-inner-.008)*i/18,.015));
  profile.push(new Vector2(inner,.011),new Vector2(inner,-.012));
  const geometry=new LatheGeometry(profile,144),vertices=geometry.getAttribute("position"),colors:number[]=[];
  for(let i=0;i<vertices.count;i++){
    const x=vertices.getX(i),z=vertices.getZ(i),a=Math.atan2(z,x),r=Math.hypot(x,z);
    const reflected=.87+.062*Math.cos(2*a-.82)+.028*Math.cos(4*a+.31)+.009*Math.sin(70*r);
    colors.push(reflected+.016*Math.cos(a),reflected,reflected+.023*Math.sin(a-.21));
  }
  geometry.setAttribute("color",new Float32BufferAttribute(colors,3));return geometry;
}

function annularSector(inner:number,outer:number,start:number,end:number){
  const positions:number[]=[],indices:number[]=[];
  for(let n=0;n<=18;n++){
    const a=start+(end-start)*n/18;
    for(const r of [inner,outer])positions.push(r*Math.cos(a),0,r*Math.sin(a));
    if(n){const i=2*n;indices.push(i-2,i,i-1,i-1,i,i+1);}
  }
  const g=new BufferGeometry();g.setAttribute("position",new Float32BufferAttribute(positions,3));g.setIndex(indices);g.computeVertexNormals();return g;
}

function flexGeometry(curve:CatmullRomCurve3,width:number,thickness:number,upShift=0,normalShift=0){
  const pos:number[]=[],index:number[]=[];
  const p=new Vector3(),tan=new Vector3(),normal=new Vector3(),up=new Vector3(),vertical=new Vector3(0,1,0),v=new Vector3();
  for(let i=0;i<=40;i++){
    const t=i/40;curve.getPointAt(t,p);curve.getTangentAt(t,tan);
    normal.crossVectors(tan,vertical).normalize();up.crossVectors(normal,tan).normalize();
    for(const [h,d] of [[-1,-1],[1,-1],[1,1],[-1,1]]){
      v.copy(p).addScaledVector(normal,normalShift+d!*thickness/2).addScaledVector(up,upShift+h!*width/2);
      pos.push(v.x,v.y,v.z);
    }
    if(i)for(let side=0;side<4;side++){
      const j=i*4+side,k=i*4+(side+1)%4;index.push(j-4,k-4,j,k-4,k,j);
    }
  }
  index.push(0,2,1,0,3,2,160,161,162,160,162,163);
  const g=new BufferGeometry();g.setAttribute("position",new Float32BufferAttribute(pos,3));g.setIndex(index);g.computeVertexNormals();return g;
}

type DrivePart=(id:string,name:string,detail:string,english:string,parent?:Group,x?:number,y?:number,z?:number)=>Group;

function buildDriveElectronics(w:Metalwork,drive:Group,part:DrivePart){
  const board=part("hdd-electronics","硬盘底部控制板","底面可见主控、马达驱动、引脚和走线","Underside controller PCBA",drive);
  const boardPlan=contour([[-1.25,-.46],[-.79,-.46],[-.54,-.23],[-.36,-.23],[-.17,-.05],
    [.44,-.05],[.68,-.29],[1.24,-.29],[1.24,1.63],[.98,1.85],[-1.08,1.85],[-1.25,1.69]],.045);
  const mounts:Point[]=[[-1.13,-.28],[1.09,-.1],[-1.10,1.55],[1.12,1.59]];
  for(const [x,z] of mounts)roundHole(boardPlan,x,z,.041);
  w.plate(board,"Controller card fibreglass core","hdd-pcb-glass",boardPlan,.036,.002,"laminateEdge",0,-.105,0);
  w.plate(board,"Bottom side green solder mask","hdd-pcb-exposed-mask",boardPlan,.004,.001,"mask",0,-.110,0);
  w.plate(board,"Inside solder mask","hdd-pcb-inner-mask",boardPlan,.004,.001,"maskBack",0,-.069,0);
  for(const [i,[x,z]] of mounts.entries()){
    w.cyl(board,"PCBA mount spacer "+(i+1),x,-.036,z,.060,.066,"blackSteel",24);
    const fastener=addGroup(board,"Bottom PCB mounting screw "+(i+1),x,-.114,z);
    fastener.rotation.x=Math.PI;w.screw(fastener,"PCB Torx head",0,0,0,.066);
  }
  // The component side faces away from the base. One local coordinate system
  // keeps the package faces, lead bends and printed wiring on that same side.
  const side=addGroup(board,"Outward-facing component side",0,-.113,.72);side.rotation.z=Math.PI;
  const traces:Point[][]=[],silk:Point[][]=[],decouplers:Solid[]=[],solder:Solid[]=[];
  for(const [n,[x,z,sx,sz]] of [[-.30,-.094,.46,.46],[.48,-.223,.29,.31],[-.47,.514,.36,.253]].entries()){
    const ic=addGroup(side,["Motor / data controller","Motor power driver","Buffer memory package"][n]!,x,.007,z);
    w.box(ic,"Moulded IC body",0,.034,0,sx!,.065,sz!,.014,"epoxy");
    w.cyl(ic,"Pin-one depression",-sx!*.36,.069,-sz!*.34,.014,.003,"darkMetal",12);
    const leads:Solid[]=[];
    for(let i=0;i<10;i++)for(const s of [-1,1]){
      leads.push([(i-4.5)*sx!*.079,.006,s*(sz!/2+.014),.013,.012,.052]);
      leads.push([s*(sx!/2+.014),.006,(i-4.5)*sz!*.079,.052,.012,.013]);
    }
    w.batch(ic,"Tinned package lands","hdd-ic-leads-"+n,leads,"solder");
    for(let i=0;i<9;i++){
      const start=x!+(i-4)*.034,endZ=z!-.22-(i%3)*.041;
      traces.push([[start,z!-sz!/2],[start,endZ],[start+.131,endZ-.131],[start+.292,endZ-.131]]);
    }
    for(const s of [-1,1])silk.push([[x!+sx!*.5,z!+s*sz!*.54],[x!-sx!*.53,z!+s*sz!*.54],[x!-sx!*.53,z!+s*sz!*.38]]);
  }
  for(let row=0;row<3;row++)for(let k=0;k<6;k++){
    const x=.37+k*.108,z=.33+row*.109;
    decouplers.push([x,.018,z,.051,.030,.03]);for(const s of [-1,1])solder.push([x+s*.021,.018,z,.013,.031,.033]);
  }
  for(let i=0;i<15;i++)traces.push([[-.97+i*.081,.948],[-.97+i*.081,.83],
    [-.87+i*.081,.73],[-.87+i*.081,.66-(i%5)*.045]]);
  w.tracks(side,"PCB signal routing and connector fanout","hdd-board-traces",traces,.009,.004,"trace");
  w.tracks(side,"Package orientation silkscreen","hdd-silk",silk,.007,.005,"print");
  w.batch(side,"SMD bypass field","hdd-caps",decouplers,"ceramic");w.batch(side,"Capacitor terminations","hdd-caps-solder",solder,"solder");
  const socket=part("hdd-sata","SATA 数据与电源接口","相邻的 L 形防呆插舌，数据 7 触点、电源 15 触点","SATA device edge / keyed mating tongues",drive);
  const connectors=[{x:-.59,width:.986,pins:15},{x:.274,width:.51,pins:7}];
  for(const {x,width,pins} of connectors){
    const plug=addGroup(socket,pins===7?"Seven-contact data interface":"Fifteen-contact power interface",x,-.076,1.915);
    w.box(plug,"Rear connector wall",0,.011,-.073,width+.065,.185,.076,.009,"carbide");
    for(const s of [-1,1])w.box(plug,"Connector sidewall",s*(width/2+.015),.009,.046,.028,.180,.189,.004,"carbide");
    w.box(plug,"Shroud roof",0,.095,.039,width+.053,.021,.183,.004,"ink");
    w.box(plug,"Keyed contact tongue",0,-.024,.071,width-.041,.032,.206,.004,"epoxy");
    w.box(plug,"L-shaped key return",-width/2+.034,.001,.066,.030,.071,.203,.004,"epoxy");
    const contacts:Solid[]=[];for(let i=0;i<pins;i++)contacts.push([(i-(pins-1)/2)*.061,-.005,.086,.038,.004,.146]);
    w.batch(plug,"Gold SATA contacts ("+pins+")","hdd-sata-"+pins,contacts,"land");
  }
}
