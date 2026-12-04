import {
  BoxGeometry, BufferGeometry, CatmullRomCurve3, Color, ConeGeometry, CylinderGeometry, ExtrudeGeometry,
  Float32BufferAttribute, Group, Mesh, MeshBasicMaterial, MeshStandardMaterial, Path, Shape, ShapeUtils,
  SphereGeometry, TubeGeometry, Vector3, type Material,
} from "three";
import { RoundedBoxGeometry } from "three/addons/geometries/RoundedBoxGeometry.js";
import { mergeGeometries } from "three/addons/utils/BufferGeometryUtils.js";
import type { CourseAssetState, FaultPage, PageFaultAssetState } from "../courseAssetBridge";
import type { BenchPart, CourseModel, FaultInstrument } from "./courseAssetModels";

type Point=[number,number];
type Piece=[number,number,number,number,number,number];
const finishes={
  silver:["#b1bab9",.84,.32],steel:["#687679",.69,.36],graphite:["#333e43",.53,.44],
  epoxy:["#23292b",.09,.58],laminate:["#20564d",.13,.46],edge:["#97805a",.22,.50],copper:["#ba7850",.66,.36],
  blue:["#326dab",.29,.43],violet:["#80549f",.26,.44],amber:["#b17939",.39,.44],die:["#3a4050",.43,.39],
  gold:["#bea05a",.73,.31],silk:["#b6bdad",.12,.55],traces:["#4c8071",.35,.46],rail:["#678293",.58,.39],
  page:["#e8e5ce",.09,.54],ink:["#243945",.14,.46],gate:["#457a74",.30,.44],
} as const;
type Finish=keyof typeof finishes;
const point=(x:number,y:number,z:number)=>new Vector3(x,y,z);
const pages:FaultPage[]=["A","B"];
function group(p:Group,name:string,x=0,y=0,z=0){const o=new Group();o.name=name;o.position.set(x,y,z);p.add(o);return o;}
function polygon(points:Point[]){
  const s=new Shape();points.forEach(([x,z],i)=>i?s.lineTo(x,-z):s.moveTo(x,-z));s.closePath();return s;
}
function bevelRect(w:number,d:number,c=.06,x=0,z=0){
  const a=w/2,b=d/2;return polygon([[-a+c+x,-b+z],[a-c+x,-b+z],[a+x,-b+c+z],[a+x,b-c+z],
    [a-c+x,b+z],[-a+c+x,b+z],[-a+x,b-c+z],[-a+x,-b+c+z]]);
}
function cut(plan:Shape,opening:Shape){const p=opening.getPoints();plan.holes.push(new Path(ShapeUtils.isClockWise(p)?p.reverse():p));}
function bore(s:Shape,x:number,z:number,r:number){const p=new Path();p.absarc(x,-z,r,0,2*Math.PI,false);s.holes.push(p);}
const lettering:Record<string,Point[][]>={
  "0":[[[.15,0],[.85,0],[1,.18],[1,1.28],[.85,1.45],[.15,1.45],[0,1.28],[0,.18],[.15,0]]],
  "1":[[[.18,.31],[.51,0],[.51,1.43]],[[.14,1.43],[.87,1.43]]],
  "4":[[[.83,1.45],[.83,0],[0,1.00],[1,1.00]]],"-":[[[.12,.74],[.90,.74]]],
  A:[[[0,1.45],[.45,0],[.56,0],[1,1.45]],[[.22,.91],[.79,.91]]],
  B:[[[0,1.45],[0,0],[.62,0],[.93,.18],[.93,.51],[.62,.70],[0,.70]],
    [[.62,.70],[1,.90],[1,1.25],[.75,1.45],[0,1.45]]],
  P:[[[0,1.45],[0,0],[.73,0],[.97,.22],[.97,.63],[.73,.78],[.06,.78]]],
  C:[[[1,.18],[.79,0],[.19,0],[0,.20],[0,1.26],[.19,1.45],[.80,1.45],[1,1.25]]],
};

class Kit{
  materials=new Map<string,Material>();forms=new Map<string,BufferGeometry>();
  mat(id:Finish){
    if(!this.materials.has(id)){const[color,metalness,roughness]=finishes[id];const m=new MeshStandardMaterial({color,metalness,roughness});m.name=id;this.materials.set(id,m);}
    return this.materials.get(id)!;
  }
  light(name:string,color:string){const m=new MeshBasicMaterial({color,toneMapped:false});m.name=name;this.materials.set(name,m);return m;}
  form(key:string,build:()=>BufferGeometry){if(!this.forms.has(key))this.forms.set(key,build());return this.forms.get(key)!;}
  mesh(p:Group,n:string,g:BufferGeometry,f:Finish|Material,x=0,y=0,z=0){
    const m=new Mesh(g,typeof f==="string"?this.mat(f):f);m.name=n;m.position.set(x,y,z);m.castShadow=true;m.receiveShadow=true;p.add(m);return m;
  }
  box(p:Group,n:string,x:number,y:number,z:number,w:number,h:number,d:number,f:Finish|Material,r=.014){
    const v=Math.min(r,w*.42,h*.42,d*.42);
    return this.mesh(p,n,this.form(["box",w,h,d,v].join("/"),()=>v?new RoundedBoxGeometry(w,h,d,1,v):new BoxGeometry(w,h,d)),f,x,y,z);
  }
  plate(p:Group,n:string,key:string,s:Shape,h:number,r:number,f:Finish,x=0,y=0,z=0){
    return this.mesh(p,n,this.form(key,()=>new ExtrudeGeometry(s,{depth:h,curveSegments:8,bevelEnabled:r>0,bevelSize:r,bevelThickness:r,bevelSegments:2}).rotateX(-Math.PI/2)),f,x,y,z);
  }
  cylinder(p:Group,n:string,x:number,y:number,z:number,r:number,h:number,f:Finish,segs=24){
    return this.mesh(p,n,this.form(["lathe",r,h,segs].join("/"),()=>new CylinderGeometry(r,r,h,segs)),f,x,y,z);
  }
  screw(p:Group,x:number,y:number,z:number,r=.066){
    const s=new Shape();s.absarc(0,0,r,0,Math.PI*2,true);const path=new Path();
    for(let i=0;i<36;i++){const a=i*Math.PI/18,b=r*(.37+.075*Math.cos(a*6));if(i)path.lineTo(b*Math.cos(a),b*Math.sin(a));else path.moveTo(b,0);}
    path.closePath();s.holes.push(path);this.plate(p,"Recessed six-lobe screw","screw/"+r,s,.015,.002,"silver",x,y,z);
    this.cylinder(p,"Recess floor",x,y-.003,z,r*.50,.005,"graphite");
  }
  bars(p:Group,n:string,key:string,items:Piece[],f:Finish){
    return this.mesh(p,n,this.form(key,()=>{
      const units=items.map(([x,y,z,w,h,d])=>new BoxGeometry(w,h,d).translate(x,y,z));
      const result=mergeGeometries(units);units.forEach(g=>g.dispose());return result;
    }),f);
  }
  glyph(p:Group,text:string,x:number,y:number,z:number,height:number,f:Finish|Material){
    const g=this.form("glyph/"+text,()=>{
      const pieces:BufferGeometry[]=[],pitch=1.34;
      [...text].forEach((ch,i)=>{for(const line of lettering[ch]??[])for(let j=1;j<line.length;j++){
        const [ax,az]=line[j-1]!,[bx,bz]=line[j]!,dx=bx-ax,dz=bz-az;
        pieces.push(new BoxGeometry(Math.hypot(dx,dz)+.075,.040,.108).rotateY(-Math.atan2(dz,dx))
          .translate((ax+bx)/2+(i-(text.length-1)/2)*pitch-.5,0,(az+bz)/2-.725));
      }});
      const result=mergeGeometries(pieces);pieces.forEach(part=>part.dispose());return result;
    });
    const m=this.mesh(p,"Mark "+text,g,f,x,y,z);m.scale.setScalar(height/1.45);m.castShadow=false;return m;
  }
  dispose(){this.materials.forEach(m=>m.dispose());this.forms.forEach(g=>g.dispose());}
}
type Port="cpu"|"resume"|"saved"|"process"|"external"|"source-A"|"source-B"|"memory-A"|"memory-B";
type Lane={id:string;source:Port;target:Port;data:boolean;object:Group;mesh:Mesh;arrow:Mesh;curve:CatmullRomCurve3;
  through:(a:Vector3,b:Vector3)=>Vector3[]};

export function buildPageFault(initial:PageFaultAssetState):CourseModel{
  const k=new Kit(),root=new Group();root.name="Page fault / restartable instruction cutaway";
  root.userData={lesson:"page-fault-interrupt",representation:"Logical page copies, saved context and CPU dispatch"};
  const parts=new Map<string,BenchPart>(),ports={} as Record<Port,Group>,moves:{g:Group;y:number;dy:number}[]=[];
  const part=(id:string,label:string,detail:string,g:Group)=>{g.userData.partId=id;parts.set(id,{id,label,detail,object:g});return g;};
  const terminal=(id:Port,g:Group,x:number,y:number,z:number)=>{const a=group(g,"Teaching terminal / "+id,x,y,z);a.userData.terminal=id;ports[id]=a;return a;};
  const lift=(g:Group,amount:number)=>moves.push({g,y:g.position.y,dy:amount});
  const bright=k.light("Ivory readout","#fff4d6"),pageInk=k.light("Page lettering","#223444");
  const pcGreen=k.light("Instruction register digits","#b7eddf"),savedGold=k.light("Saved return address digits","#ffdc92");
  function footing(p:Group,w:number,d:number){
    for(const x of [-w/2,w/2])for(const z of [-d/2,d/2]){
      k.cylinder(p,"Isolated mount",x,.049,z,.09,.094,"graphite",20);k.cylinder(p,"Seat washer",x,.101,z,.104,.014,"steel");
    }
  }
  function chip(p:Group,n:string,key:string,x:number,y:number,z:number,w:number,d:number){
    const a=group(p,n,x,y,z);k.box(a,"Epoxy IC body",0,.067,0,w,.109,d,"epoxy",.036);
    const leads:Piece[]=[];for(let i=0;i<10;i++)for(const s of [-1,1])leads.push([(i-4.5)*w*.089,.015,s*(d/2+.015),w*.035,.021,.065]);
    k.bars(a,"Package solder leads",key+"-leads",leads,"silver");k.cylinder(a,"Pin-one mark",-w*.34,.122,-d*.32,.018,.003,"steel",12);return a;
  }
  function readout(p:Group,name:string,x:number,y:number,z:number,color:Material){
    const g=group(p,name,x,y,z);k.box(g,"Display housing",0,.019,0,1.13,.038,.37,"graphite",.033);
    k.box(g,"Recessed reading face",0,.042,0,1.02,.012,.285,"ink",.016);
    const variants=new Map<string,Group>();
    for(const val of ["100","104","-"]){
      const value=group(g,"Display "+val,0,.051,0);value.userData.reading=val;k.glyph(value,val,0,0,0,.228,color);variants.set(val,value);
    }
    return {object:g,show(val:number|null){const code=val===null?"-":String(val);g.userData.display=code;
      for(const [name,obj] of variants)obj.scale.setScalar(name===code?1:0);}};
  }
  function pageCard(parent:Group,n:string,id:FaultPage){
    const g=group(parent,n);g.userData.page=id;
    const shape=polygon([[-.38,-.22],[-.325,-.28],[.254,-.28],[.38,-.15],[.38,.24],[.328,.28],[-.38,.28]]);
    k.plate(g,"Logical page laminate","logical-page",shape,.028,.004,"page");
    k.box(g,"Page edge stripe",-.332,.032,.001,.039,.006,.41,"blue",.002);
    k.glyph(g,id,-.108,.036,-.002,.294,pageInk);
    k.bars(g,"Page contents / schematic text lines","page-record-lines",[[.174,.034,-.101,.221,.004,.015],
      [.145,.034,-.037,.164,.004,.015],[.176,.034,.028,.226,.004,.015],[.121,.034,.093,.116,.004,.015]],"rail");
    return g;
  }

  // Two adjacent instruments keep the live instruction register distinct
  // from the return address held in P's saved software context.
  const cpu=part("fault-cpu","CPU 与当前 PC","当前执行的位置",group(root,"01 / processor and live PC",-.95,0,-1.10));
  footing(cpu,1.95,.83);
  const host=bevelRect(2.38,1.18,.12);for(const x of [-1.05,1.05])for(const z of [-.42,.42])bore(host,x,z,.049);
  k.plate(cpu,"Processor card laminate","cpu-core",host,.062,.003,"edge",0,.108);
  k.plate(cpu,"Blue CPU carrier","cpu-mask",host,.010,.002,"blue",0,.175);
  for(const x of [-1.04,1.04])for(const z of [-.42,.42])k.screw(cpu,x,.187,z,.059);
  const pkg=group(cpu,"Socket, retained die and live register",0,.194,0);lift(pkg,.30);
  k.box(pkg,"Socket insulator",-.63,.033,0,.79,.066,.72,"epoxy",.045);
  const socket=bevelRect(.75,.69,.055);cut(socket,bevelRect(.57,.50,.025));
  k.plate(pkg,"Pressed load frame","cpu-frame",socket,.036,.005,"silver",-.63,.074);
  k.box(pkg,"Passivated die",-.63,.093,0,.54,.055,.45,"die",.014);
  const cap=polygon([[-.335,-.265],[.335,-.265],[.335,-.135],[-.115,-.135],[-.151,-.10],[-.151,.145],[-.245,.245],[-.335,.245]]);
  k.plate(pkg,"Sectioned heat spreader","cpu-cap",cap,.053,.008,"silver",-.63,.114);
  k.bars(pkg,"Register array conductors","cpu-conductors",Array.from({length:7},(_,i)=>[-.604,.125,-.11+i*.038,.203,.005,.013] as Piece),"gold");
  const pc=readout(pkg,"Live instruction address",.365,.015,.05,pcGreen);
  k.glyph(pkg,"PC",.358,.009,-.299,.115,bright);
  terminal("cpu",pkg,-.348,.135,.081);
  terminal("resume",pkg,.978,.048,.374);
  const pcRim=group(pkg,"Live PC label / bare carrier beside readout",.955,.022,-.265);
  const context=part("fault-context","保存返回 PC","保存发生缺页的指令地址或外部中断的返回地址",group(root,"02 / saved context register",1.38,0,-1.10));
  footing(context,1.60,.80);
  const frame=bevelRect(1.96,1.14,.105);for(const x of [-.81,.81])for(const z of [-.394,.394])bore(frame,x,z,.042);
  k.plate(context,"Context cassette machined base","save-base",frame,.076,.011,"graphite",0,.109);
  const latch=group(context,"Removable saved-context carrier",0,.196,0);lift(latch,.42);
  k.plate(latch,"Amber context carrier","save-carrier",bevelRect(1.80,.96,.076),.038,.003,"amber");
  for(const x of [-.80,.80])for(const z of [-.36,.36])k.screw(latch,x,.047,z,.054);
  const saved=readout(latch,"Saved return address",0,.058,-.078,savedGold);
  const stateRail=part("fault-process","进程 P 状态","P 由阻塞变就绪后还要等待调度",group(latch,"Process state / three detents",0,.062,.285));
  k.box(stateRail,"Inlaid state track",0,.008,0,1.25,.016,.092,"graphite",.012);
  for(const [i,x] of [-.45,0,.45].entries())k.box(stateRail,["Running detent","Blocked detent","Ready detent"][i]!,x,.019,0,.020,.006,.116,"silver",.002);
  const pointer=group(stateRail,"P state selector");k.box(pointer,"State pointer",0,.040,0,.151,.035,.115,"gate");k.glyph(pointer,"P",0,.061,0,.080,bright);
  terminal("saved",latch,-.714,.072,-.233);terminal("process",stateRail,0,.066,0);
  const savedRim=group(latch,"Saved PC label / bare carrier beside readout",.684,.050,-.267);

  const store=part("fault-store","外存","调入后，外存仍保留源页",group(root,"03 / open flash backing store",-2.14,0,.68));
  footing(store,1.79,1.39);
  const tray=bevelRect(2.12,1.83,.13),rim=bevelRect(2.12,1.83,.13);cut(rim,bevelRect(1.91,1.59,.085));
  for(const x of [-.955,.955])for(const z of [-.785,.785])bore(rim,x,z,.032);
  k.plate(store,"Machined drive pan","drive-pan",tray,.089,.009,"graphite",0,.111);
  k.plate(store,"Open die-cast perimeter","drive-rim",rim,.156,.008,"steel",0,.202);
  k.plate(store,"Drive PCB substrate","drive-board-edge",bevelRect(1.86,1.51,.072),.031,.002,"edge",0,.207);
  k.plate(store,"Drive PCB solder mask","drive-board-mask",bevelRect(1.86,1.51,.072),.008,.001,"laminate",0,.241);
  for(const x of [-.955,.955])for(const z of [-.785,.785])k.screw(store,x,.365,z,.047);
  chip(store,"Flash controller","flash-ctrl",-.63,.252,-.405,.33,.39);
  chip(store,"NAND package","flash-nand",-.60,.252,.197,.38,.51);
  const connector=group(store,"Keyed external storage interface",0,.19,.91);
  k.box(connector,"Device-edge connector housing",0,.036,0,1.12,.13,.19,"epoxy",.019);
  const fingers:Piece[]=[];for(let i=0;i<19;i++)if(i!==7)fingers.push([-.50+i*.055,.101,.03,.031,.005,.096]);
  k.bars(connector,"Gold interface pins","store-pins",fingers,"gold");
  const originDeck=group(store,"Source record observation deck",.20,.262,0);lift(originDeck,.24);
  const sourceCards={} as Record<FaultPage,Group>;
  for(const [i,id] of pages.entries()){
    const row=part("fault-source-"+id,"外存页 "+id,"外存中的源页",group(originDeck,"Backing record "+id,0,.01,(i-.5)*.68));
    k.box(row,"Record package support",0,.045,0,.95,.09,.625,"epoxy",.026);
    const card=pageCard(row,"Persistent source copy "+id,id);card.position.y=.093;card.userData.sourcePage=id;sourceCards[id]=card;
    terminal(`source-${id}`,row,0,.141,0);
  }

  const memory=part("fault-memory","内存页承载体","页调入后才驻留在内存",group(root,"04 / resident-page carrier",2.10,0,.73));
  footing(memory,1.83,1.44);
  k.plate(memory,"Memory carrier FR-4 edge","ram-core",bevelRect(2.16,1.87,.125),.064,.003,"edge",0,.111);
  k.plate(memory,"Violet memory solder mask","ram-mask",bevelRect(2.16,1.87,.125),.009,.002,"violet",0,.180);
  for(const x of [-.94,.94])for(const z of [-.79,.79])k.screw(memory,x,.192,z,.052);
  for(const [i,z] of [-.57,-.18,.22,.59].entries())chip(memory,"Memory array package "+(i+1),"memory-ic",.683,.194,z,.282,.231);
  const carriage=group(memory,"Releasable twin page-window frame",-.20,.196,0);lift(carriage,.36);
  const mt=bevelRect(1.26,1.54,.065);for(const z of [-.35,.35])cut(mt,bevelRect(.85,.584,.029,0,z));
  k.plate(carriage,"Milled observation retainer with two open windows","memory-retainer",mt,.080,.006,"silver",0,.070);
  const destinations={} as Record<FaultPage,Group>;
  for(const [i,id] of pages.entries()){
    const slot=part("fault-resident-"+id,"内存页 "+id,"本题的页驻留位置",group(carriage,"Resident observation window "+id,0,0,(i-.5)*.70));
    k.box(slot,"Dark socket floor",0,.032,0,.84,.064,.562,"graphite",.025);
    for(const x of [-.472,.472])k.box(slot,"Retaining spring tongue",x,.16,0,.042,.029,.414,"rail");
    const card=pageCard(slot,"In-memory copy "+id,id);card.position.y=.082;card.userData.residentPage=id;destinations[id]=card;
    terminal(`memory-${id}`,slot,0,.120,0);
  }
  const device=part("fault-notify","外部通知","在指令完成边界响应外部中断",group(root,"05 / external interrupt contact",-.07,0,-.20));
  k.box(device,"Notification terminal body",0,.11,0,.36,.15,.22,"graphite");
  k.box(device,"Isolated interrupt contact",0,.198,0,.186,.028,.098,"copper");terminal("external",device,0,.218,0);

  const schematic=group(root,"06 / page-in and exception paths");schematic.userData.presentationOnly=true;
  const blue=k.light("Page-in blue route","#ffffff");blue.vertexColors=true;
  const arrowBlue=k.light("Page-in direction","#278bff"),orange=k.light("Control or notification","#f29647");
  const signalInk=k.light("Control pulse","#ffd19a");signalInk.depthTest=false;signalInk.depthWrite=false;
  const signal=group(schematic,"Finite exception or notification pulse");signal.userData.signalPulse=true;
  const pin=k.mesh(signal,"Signal pulse tip",k.form("pulse",()=>new SphereGeometry(.057,14,9)),signalInk);
  pin.castShadow=false;pin.receiveShadow=false;pin.renderOrder=18;
  const moving={} as Record<FaultPage,Group>;
  for(const id of pages){moving[id]=pageCard(schematic,"Travelling page copy "+id,id);moving[id].userData.transferPage=id;}
  const lanes:Lane[]=[],up=point(0,1,0),forward=point(0,0,1),tangent=new Vector3();
  const guide=(id:string,src:Port,dst:Port,data:boolean,through:Lane["through"])=>{
    const object=group(schematic,id);object.userData={route:id,source:src,target:dst,kind:data?"page":"control",presentationOnly:true};
    const mesh=new Mesh(new BufferGeometry(),data?blue:orange),arrow=new Mesh(k.form("arrow",()=>new ConeGeometry(.058,.142,7)),data?arrowBlue:orange);
    mesh.name=data?"Blue page-in route":"Dashed control route";arrow.name="Direction marker";
    for(const node of [mesh,arrow]){node.userData.presentationOnly=true;node.raycast=()=>{};object.add(node);}
    lanes.push({id,source:src,target:dst,data,object,mesh,arrow,curve:new CatmullRomCurve3(),through});
  };
  for(const id of pages){
    const offset=id==="A"?-.065:.065;
    guide("page-"+id,`source-${id}`,`memory-${id}`,true,(a,b)=>[a,point(a.x+.27,a.y+.15,a.z),point(a.x+.88,a.y+.24,a.z+offset),
      point(b.x-.91,b.y+.24,b.z+offset),point(b.x-.27,b.y+.15,b.z),b]);
    guide("read-"+id,"cpu",`source-${id}`,false,(a,b)=>[a,point(a.x-.24,a.y+.135,a.z+.13),
      point(-1.85,Math.max(a.y,b.y)+.23,-.29),point(b.x-.13,b.y+.20,b.z-.13),b]);
    guide("wake-"+id,`memory-${id}`,"process",false,(a,b)=>[a,point(a.x+.13,a.y+.18,a.z-.16),
      point(2.00,Math.max(a.y,b.y)+.24,-.23),point(b.x+.16,b.y+.16,b.z+.07),b]);
  }
  guide("save","cpu","saved",false,(a,b)=>[a,point(a.x+.14,a.y+.14,a.z-.09),point((a.x+b.x)/2,Math.max(a.y,b.y)+.25,-1.43),point(b.x-.11,b.y+.14,b.z-.05),b]);
  guide("dispatch","process","cpu",false,(a,b)=>[a,point(a.x-.16,a.y+.13,a.z+.05),point(-.02,Math.max(a.y,b.y)+.24,-.52),point(b.x+.17,b.y+.13,b.z+.10),b]);
  guide("interrupt","external","saved",false,(a,b)=>[a,point(a.x+.12,a.y+.15,a.z-.08),point(.68,Math.max(a.y,b.y)+.18,-.55),point(b.x+.06,b.y+.12,b.z+.12),b]);
  guide("return","saved","resume",false,(a,b)=>[a,point(a.x-.13,a.y+.061,a.z+.13),
    point(.42,Math.max(a.y,b.y)+.12,-.77),point(.19,b.y+.076,b.z+.077),b]);
  const accent=[new Color("#23559a"),new Color("#419cff"),new Color("#d6eeff")];
  const io:FaultInstrument={playback:null,cue:null};
  let flying:{line:Lane;u:number;obj:Group;size:number;card:boolean}|null=null;
  function place(){
    if(!flying)return;const {line,u,obj,size,card}=flying;
    line.curve.getPointAt(u,obj.position);obj.scale.setScalar(size);
    if(card){obj.rotation.z=.065*Math.sin(Math.PI*u);obj.rotation.y=.038*Math.sin(2*Math.PI*u);}
    else{line.curve.getTangentAt(u,tangent);obj.quaternion.setFromUnitVectors(forward,tangent);}
  }
  function reshape(){
    for(const l of lanes){
      const a=root.worldToLocal(ports[l.source].getWorldPosition(new Vector3())),b=root.worldToLocal(ports[l.target].getWorldPosition(new Vector3()));
      l.curve.points=l.through(a,b);l.curve.updateArcLengths();const segments=52,sides=7;
      const g=new TubeGeometry(l.curve,segments,l.data?.025:.017,sides,false);
      if(l.data){
        const n=g.getAttribute("normal"),values:number[]=[],clr=new Color();
        for(let i=0;i<n.count;i++){const light=-.38*n.getX(i)+.84*n.getY(i)+.37*n.getZ(i);
          if(light>.65)clr.copy(accent[1]!).lerp(accent[2]!,Math.min(1,(light-.65)/.34));
          else clr.copy(accent[0]!).lerp(accent[1]!,Math.max(0,Math.min(1,(light+.48)/.82)));
          values.push(clr.r,clr.g,clr.b);}
        g.setAttribute("color",new Float32BufferAttribute(values,3));
      }else{
        const old=g.index!.array,idx:number[]=[];for(let i=0;i<segments;i++)if(i%4<2)for(let j=0;j<sides*6;j++)idx.push(old[i*sides*6+j]!);g.setIndex(idx);
      }
      l.mesh.geometry.dispose();l.mesh.geometry=g;l.curve.getPointAt(.55,l.arrow.position);
      l.curve.getTangentAt(.55,tangent);l.arrow.quaternion.setFromUnitVectors(up,tangent);
    }
    place();
  }
  const labels:CourseModel["bankLabels"]=[];
  const label=(id:string,anchor:Group,text:string)=>({id,anchor,text,halfWidth:0,halfDepth:0});
  const cpuLabel=label("fault-pc",pcRim,""),contextLabel=label("fault-saved",savedRim,"");
  const storeLabel=label("fault-source",ports["source-A"],"外存源页"),memLabel=label("fault-memory",ports["memory-A"],"");
  const extLabel=label("fault-notification",ports.external,"外部通知");const allParts=[...parts.entries()];
  let epoch=0,lastLift=-1;
  function settled(){flying=null;signal.visible=false;for(const id of pages)moving[id].visible=false;io.cue=null;io.playback=null;}
  function display(s:PageFaultAssetState){
    const shown=s.residentPages,status=s.processState;
    for(const id of pages){
      destinations[id].scale.setScalar(shown.includes(id)?1:0);destinations[id].userData.resident=shown.includes(id);
      sourceCards[id].userData.retained=true;
      const p=parts.get("fault-resident-"+id);if(p)p.detail=shown.includes(id)?"页 "+id+" 已驻留":"页 "+id+" 未驻留";
    }
    memory.userData.residentPages=[...shown];stateRail.userData.processState=status;pointer.position.x=status==="运行"?-.45:status==="阻塞"?0:.45;
    cpuLabel.text="当前 PC "+s.pc;contextLabel.text="保存 "+(s.savedPC??"—")+" · P "+status;
    memLabel.text="内存 · "+(shown.length?shown.join("、"):"无驻留");
    parts.get("fault-cpu")!.detail=s.cpuPhase+" · 指令重试 "+s.retried+" 次";
    parts.get("fault-context")!.detail="保存返回 PC "+(s.savedPC??"—");
    parts.get("fault-process")!.detail=status==="就绪"?"P 就绪，尚未获得 CPU":status==="阻塞"?"P 阻塞，等待外存 I/O":"P 运行";
    pc.show(s.pc);saved.show(s.savedPC);
  }
  function control(s:PageFaultAssetState){
    if(s.phase==="fault")return "save";if(s.phase==="io")return "read-"+s.activePage;
    if(s.phase==="ready")return "wake-"+s.activePage;if(s.phase==="retry")return "dispatch";
    if(s.phase==="external")return "interrupt";if(s.mode==="external"&&s.phase==="complete")return "return";return "";
  }
  function showRoutes(s:PageFaultAssetState,pending=false){
    for(const l of lanes){
      const page=l.id.endsWith("-A")?"A":"B";
      l.object.visible=l.data?s.mode!=="external"&&(s.mode==="double"||page==="A")&&
        (s.activePage===page||s.phase==="start"||s.phase==="complete"):l.id===control(s)&&!pending;
    }
  }
  function update(s:CourseAssetState){
    if(s.topic!=="page-fault-interrupt")return;epoch++;settled();root.userData.mode=s.mode;
    const external=s.mode==="external";store.visible=memory.visible=!external;device.visible=external;
    parts.clear();for(const [id,p] of allParts){
      if(external&&(p.object===store||p.object===memory||id.startsWith("fault-source-")||id.startsWith("fault-resident-"))||!external&&p.object===device)continue;
      parts.set(id,p);
    }
    labels.splice(0,labels.length,cpuLabel,contextLabel,...(external?[extLabel]:[storeLabel,memLabel]));
    storeLabel.anchor=ports[s.activePage==="B"?"source-B":"source-A"];memLabel.anchor=ports[s.activePage==="B"?"memory-B":"memory-A"];
    display(s);showRoutes(s);
  }
  function transition(before:CourseAssetState,after:CourseAssetState){
    if(before.topic!=="page-fault-interrupt"||after.topic!==before.topic||before.mode!==after.mode||after.step!==before.step+1)return;
    const id=after.activePage;
    const transfer=!!id&&after.phase==="ready"&&before.phase==="io"&&before.activePage===id
      &&!before.residentPages.includes(id)&&after.residentPages.includes(id);
    const route=transfer?"page-"+id:control(after),line=lanes.find(l=>l.id===route);
    if(!line)return;
    const ticket=++epoch;let previousPending:boolean|undefined;
    return (t:number)=>{
      if(ticket!==epoch)return;
      if(t>=1){settled();display(after);showRoutes(after);return;}
      const arrived=t>=.84-1e-10,pending=transfer&&!arrived;
      if(pending!==previousPending){display(pending?before:after);showRoutes(after,pending);previousPending=pending;}
      const raw=Math.max(0,Math.min(1,(t-.08)/.76)),u=raw*raw*(3-2*raw);
      const marker=transfer?moving[id!]:signal;
      marker.visible=transfer?!arrived:true;
      flying={line,u,obj:marker,size:transfer?.72*(.78+.22*Math.sin(Math.PI*u)):arrived?(1-t)/.16:1,card:transfer};place();
      io.playback=pending?{mode:after.mode,step:after.step,page:id!}:null;
      const text=transfer?"页 "+id:after.phase==="fault"?"保存 100":after.phase==="io"?"读页 "+id:
        after.phase==="retry"?"调度 P":after.phase==="external"?"保存 104":"返回 104";
      io.cue=marker.visible?{object:marker,text,kind:transfer?"page":"control",page:id,route,progress:t,stage:arrived?"arrival":t<.08?"departure":"transit"}:null;
    };
  }
  function setExplode(amount:number){
    const t=Math.min(1,Math.max(0,amount));if(t===lastLift)return;lastLift=t;
    moves.forEach(({g,y,dy})=>{g.position.y=y+dy*t;});reshape();
  }
  setExplode(0);update(initial);
  return {root,parts,units:new Map(),datums:[],numerals:[],bankLabels:labels,signal:undefined,faultInstrument:io,transitionDuration:1480,
    update,transition,setExplode,dispose(){epoch++;settled();lanes.forEach(l=>l.mesh.geometry.dispose());k.dispose();root.clear();}};
}
