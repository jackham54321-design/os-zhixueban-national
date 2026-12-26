import {
  BoxGeometry, BufferGeometry, CatmullRomCurve3, Color, ConeGeometry, CylinderGeometry, ExtrudeGeometry,
  Float32BufferAttribute, Group, Mesh, MeshBasicMaterial, MeshStandardMaterial, Path, Shape,
  SphereGeometry, TubeGeometry, Vector3, type Material,
} from "three";
import { RoundedBoxGeometry } from "three/addons/geometries/RoundedBoxGeometry.js";
import type { CourseAssetState, IoControlAssetState, IoMode } from "../courseAssetBridge";
import type { BenchPart, CourseModel, IoInstrument } from "./courseAssetModels";

type Bar=[number,number,number,number,number,number];
type Point=[number,number];
const surface={
  pcb:["#244c48",.12,.49],boardEdge:["#9b8251",.28,.49],trace:["#41716a",.40,.48],silk:["#b8c3af",.06,.58],
  epoxy:["#22272a",.08,.57],substrate:["#405c49",.17,.47],die:["#3c4353",.42,.37],gold:["#bd9854",.78,.30],
  silver:["#afb9b9",.81,.30],solder:["#899697",.73,.37],ceramic:["#9c8462",.10,.55],
  dark:["#344342",.63,.44],black:["#212927",.12,.64],foil:["#ae714b",.68,.34],mark:["#849997",.25,.46],
  cpuCarrier:["#326daf",.18,.45],blueFrame:["#487db1",.56,.38],memoryMask:["#8656a8",.14,.46],
  dmaMask:["#b47727",.18,.45],channelMask:["#9d455a",.16,.46],
} as const;
type Finish=keyof typeof surface;
function group(parent:Group,name:string,x=0,y=0,z=0){const g=new Group();g.name=name;g.position.set(x,y,z);parent.add(g);return g;}
function outline(points:Point[],r=.025){
  const s=new Shape();
  for(let i=0;i<points.length;i++){
    const [x,z]=points[i]!,a=points[(i+points.length-1)%points.length]!,b=points[(i+1)%points.length]!;
    const da=Math.hypot(a[0]-x,a[1]-z),db=Math.hypot(b[0]-x,b[1]-z),cut=Math.min(r,da*.42,db*.42);
    const x1=x+(a[0]-x)*cut/da,z1=z+(a[1]-z)*cut/da,x2=x+(b[0]-x)*cut/db,z2=z+(b[1]-z)*cut/db;
    if(i)s.lineTo(x1,-z1);else s.moveTo(x1,-z1);s.quadraticCurveTo(x,-z,x2,-z2);
  }
  s.closePath();return s;
}
function rectangle(w:number,d:number,r=.04){return outline([[-w/2,-d/2],[w/2,-d/2],[w/2,d/2],[-w/2,d/2]],r);}
function hole(s:Shape,x:number,z:number,r:number){const p=new Path();p.absarc(x,-z,r,0,2*Math.PI,false);s.holes.push(p);}

class Assembly {
  finishes=new Map<string,Material>();
  forms=new Map<string,BufferGeometry>();
  mat(f:Finish){
    if(!this.finishes.has(f)){const [color,metalness,roughness]=surface[f];const m=new MeshStandardMaterial({color,metalness,roughness});
      m.name=f;this.finishes.set(f,m);}
    return this.finishes.get(f)! as MeshStandardMaterial;
  }
  ink(name:string,color:string){const m=new MeshBasicMaterial({color,toneMapped:false});m.name=name;this.finishes.set(name,m);return m;}
  form(key:string,make:()=>BufferGeometry){if(!this.forms.has(key))this.forms.set(key,make());return this.forms.get(key)!;}
  mesh(p:Group,n:string,g:BufferGeometry,m:Finish|Material,x=0,y=0,z=0){
    const o=new Mesh(g,typeof m==="string"?this.mat(m):m);o.name=n;o.position.set(x,y,z);o.castShadow=true;o.receiveShadow=true;p.add(o);return o;
  }
  box(p:Group,n:string,x:number,y:number,z:number,w:number,h:number,d:number,f:Finish|Material,r=.016){
    const radius=Math.min(r,.45*w,.45*h,.45*d);
    return this.mesh(p,n,this.form(["b",w,h,d,radius].join("/"),()=>radius?new RoundedBoxGeometry(w,h,d,1,radius):new BoxGeometry(w,h,d)),f,x,y,z);
  }
  cyl(p:Group,n:string,x:number,y:number,z:number,r:number,h:number,f:Finish,segs=28){
    return this.mesh(p,n,this.form(["c",r,h,segs].join("/"),()=>new CylinderGeometry(r,r,h,segs)),f,x,y,z);
  }
  plate(p:Group,n:string,k:string,s:Shape,h:number,r:number,f:Finish|Material,x=0,y=0,z=0){
    return this.mesh(p,n,this.form(k,()=>new ExtrudeGeometry(s,{depth:h,bevelEnabled:r>0,bevelSize:r,bevelThickness:r,bevelSegments:2,curveSegments:7}).rotateX(-Math.PI/2)),f,x,y,z);
  }
  bars(p:Group,n:string,k:string,bars:Bar[],f:Finish|Material){
    const g=this.form(k,()=>{
      const box=new BoxGeometry(),pos=box.getAttribute("position"),norm=box.getAttribute("normal"),v:number[]=[],ns:number[]=[],idx:number[]=[];
      bars.forEach(([x,y,z,w,h,d],i)=>{for(let j=0;j<pos.count;j++){
        v.push(x+w*pos.getX(j),y+h*pos.getY(j),z+d*pos.getZ(j));ns.push(norm.getX(j),norm.getY(j),norm.getZ(j));
      }for(const id of box.index!.array)idx.push(id+i*pos.count);});
      box.dispose();const out=new BufferGeometry();out.setAttribute("position",new Float32BufferAttribute(v,3));out.setAttribute("normal",new Float32BufferAttribute(ns,3));out.setIndex(idx);return out;
    });return this.mesh(p,n,g,f);
  }
  foil(p:Group,n:string,k:string,lines:Point[][],w:number,y:number,f:Finish){
    const g=this.form(k,()=>{
      const v:number[]=[],idx:number[]=[];
      for(const line of lines)for(let j=1;j<line.length;j++){const a=line[j-1]!,b=line[j]!,dx=b[0]-a[0],dz=b[1]-a[1],len=Math.hypot(dx,dz);
        if(!len)continue;const nx=-dz*w/(2*len),nz=dx*w/(2*len),i=v.length/3;
        v.push(a[0]-nx,y,a[1]-nz,b[0]-nx,y,b[1]-nz,b[0]+nx,y,b[1]+nz,a[0]+nx,y,a[1]+nz);
        idx.push(i,i+2,i+1,i,i+3,i+2);
      }
      const out=new BufferGeometry();out.setAttribute("position",new Float32BufferAttribute(v,3));out.setIndex(idx);out.computeVertexNormals();return out;
    });return this.mesh(p,n,g,f);
  }
  screw(p:Group,n:string,x:number,y:number,z:number,r=.065){
    const s=new Shape();s.absarc(0,0,r,0,Math.PI*2,true);const h=new Path();
    for(let j=0;j<30;j++){const a=j*Math.PI/15,rh=(.36+.068*Math.cos(6*a))*r;
      if(j)h.lineTo(rh*Math.cos(a),rh*Math.sin(a));else h.moveTo(rh,0);}
    h.closePath();s.holes.push(h);this.plate(p,n,"screw/"+r,s,.015,.002,"silver",x,y,z);
    this.cyl(p,"Recess floor",x,y-.003,z,r*.46,.004,"dark",16);
  }
  component(p:Group,n:string,k:string,x:number,y:number,z:number,w:number,d:number,h:number){
    const chip=group(p,n,x,y,z);this.box(chip,"Moulded package",0,h/2+.016,0,w,h,d,"epoxy",.033);
    const feet:Bar[]=[];for(let j=0;j<12;j++)for(const s of [-1,1]){
      feet.push([(j-5.5)*w*.076,.012,s*(d/2+.018),w*.032,.018,.080],
        [s*(w/2+.018),.012,(j-5.5)*d*.076,.080,.018,d*.032]);
    }
    this.bars(chip,"Peripheral formed contacts",k+"-leads",feet,"solder");
    this.cyl(chip,"Pin-one depression",-w*.34,h+.017,-d*.31,.020,.004,"mark",16);
    this.foil(chip,"Laser orientation bars",k+"-laser",[[[-w*.24,-d*.20],[w*.11,-d*.20]],[[-w*.24,-d*.12],[w*.02,-d*.12]]],.009,h+.018,"mark");
    return chip;
  }
  dispose(){this.finishes.forEach(m=>m.dispose());this.forms.forEach(g=>g.dispose());}
}

type Port="deviceData"|"deviceStatus"|"cpuData"|"cpuControl"|"memoryData"|"dmaData"|"dmaControl"|"channelData"|"channelProgram";
type Role="cpu"|"dma"|"channel";
interface Wire {
  id:string;source:Port;target:Port;role:Role;kind:"data"|"control"|"notice";
  group:Group;mesh:Mesh;arrows:Mesh[];curve:CatmullRomCurve3;waypoints:(a:Vector3,b:Vector3)=>Vector3[];
}
const pt=(x:number,y:number,z:number)=>new Vector3(x,y,z);
const roleFor=(mode:IoMode):Role=>mode==="dma"?"dma":mode==="channel"?"channel":"cpu";
function eventFor(s:IoControlAssetState){
  if(s.cpuState==="启动")return "command";
  if(s.cpuState==="反复查询")return "poll";
  if(s.notification==="收到中断"||s.notification==="完成中断"||s.notification==="完成通知")return "notice";
  if(s.cpuState==="搬运数据"||s.mode==="dma"&&s.step===3||s.mode==="channel"&&(s.step===2||s.step===3))return "data";
  return "idle";
}

export function buildIoControl(initial:IoControlAssetState):CourseModel{
  const k=new Assembly(),root=new Group();root.name="I-O control / functional transfer instrument";
  root.userData={lesson:"io-control",representation:"Functional hardware teaching model"};
  const allParts=new Map<string,BenchPart>(),parts=new Map<string,BenchPart>(),ports={} as Record<Port,Group>;
  const stageMoves:{g:Group;y:number;dy:number}[]=[];
  const part=(id:string,name:string,detail:string,g:Group)=>{
    g.userData={...g.userData,partId:id};allParts.set(id,{id,label:name,detail,object:g});return g;
  };
  const port=(id:Port,g:Group,x:number,y:number,z:number)=>{
    const a=group(g,"Functional terminal / "+id,x,y,z);a.userData.terminal=id;ports[id]=a;return a;
  };
  const lift=(g:Group,dy:number)=>stageMoves.push({g,y:g.position.y,dy});
  const board=group(root,"01 / open system backplane");
  const plan=outline([[-3.36,-1.69],[-3.16,-1.86],[-1.05,-1.86],[-.96,-1.75],[1.09,-1.75],[1.19,-1.86],
    [3.18,-1.86],[3.39,-1.67],[3.39,1.55],[3.15,1.78],[1.58,1.78],[1.47,1.69],[-1.48,1.69],[-1.58,1.78],[-3.19,1.78],[-3.36,1.60]],.07);
  for(const x of [-3.08,3.1])for(const z of [-1.54,1.46])hole(plan,x,z,.091);
  k.plate(board,"Milled FR-4 perimeter","main-fr4",plan,.064,.003,"boardEdge",0,.132);
  k.plate(board,"Petrol solder mask","main-mask",plan,.006,.001,"pcb",0,.199);
  k.plate(board,"Solder side protection","main-bottom",plan,.004,.001,"pcb",0,.124);
  for(const x of [-3.08,3.1])for(const z of [-1.54,1.46]){
    k.cyl(board,"Hex standoff",x,.067,z,.113,.126,"silver",6);k.cyl(board,"Isolating washer",x,.207,z,.116,.009,"dark");k.screw(board,"Captive board mounting screw",x,.219,z,.083);
  }
  const routing:Point[][]=[],silk:Point[][]=[];
  for(let i=0;i<11;i++){
    const dz=i*.033;
    routing.push([[-2.84,.68+dz],[-2.26,.68+dz],[-1.91,1.03+dz],[-1.28,1.03+dz]],
      [[1.11,1.05+dz],[1.43,1.05+dz],[1.85,.63+dz],[2.80,.63+dz]],
      [[-.96,-1.36+dz],[-1.30,-1.36+dz],[-1.68,-.98+dz],[-2.37,-.98+dz]]);
  }
  for(const [x,z,w,d] of [[-2.40,-.06,1.50,1.02],[-.08,-.98,1.58,1.02],[2.32,-.15,1.50,1.01],[.05,.92,1.83,.99]])
    for(const sx of [-1,1])for(const sz of [-1,1])silk.push([[x!+sx*(w!/2-.12),z!+sz*d!/2],[x!+sx*w!/2,z!+sz*d!/2],[x!+sx*w!/2,z!+sz*(d!/2-.12)]]);
  k.foil(board,"Buried signal fanouts visible through solder mask","main-routing",routing,.012,.206,"trace");
  k.foil(board,"Assembly footprints and fiducials","main-silk",silk,.014,.207,"silk");
  const mlcc:Bar[]=[],solder:Bar[]=[];
  for(const [ox,oz] of [[-2.06,-.94],[1.19,-1.24],[1.37,.93],[-1.43,.54]])for(let i=0;i<5;i++){
    const x=ox!+i*.10;mlcc.push([x,.235,oz!,.059,.048,.104]);
    for(const dz of [-.044,.044])solder.push([x,.235,oz!+dz,.061,.048,.019]);
  }
  k.bars(board,"Decoupling capacitor field","main-caps",mlcc,"ceramic");k.bars(board,"Tinned terminations","main-ends",solder,"solder");
  const frontEdge=group(board,"Front service edge / test points",0,.208,1.53);
  const testpads:Bar[]=[];for(let i=0;i<32;i++)testpads.push([-.92+i*.061,0,0,.036,.006,.093]);
  k.bars(frontEdge,"Board test fingers","edge-pads",testpads,"gold");

  const device=part("io-device","输入设备","设备控制器对外提供数据和状态寄存器",group(root,"02 / input device and controller",-2.37,.208,-.03));
  const front=group(device,"Shielded input receptacle",-.42,.016,.05);lift(front,.30);
  k.box(front,"Connector insulating base",0,.032,0,.70,.064,.74,"black",.025);
  for(const x of [-.336,.336])k.box(front,"Folded shell side",x,.19,0,.028,.289,.72,"silver",.006);
  k.box(front,"Shroud rear wall",0,.19,-.349,.69,.30,.025,"silver",.006);
  k.box(front,"Stamped shell roof",0,.343,-.018,.70,.032,.70,"silver",.012);
  k.box(front,"Keyed contact tongue",0,.17,.093,.493,.046,.47,"black",.012);
  const inputPins:Bar[]=[];for(let i=0;i<10;i++)inputPins.push([-.197+i*.044,.195,.107,.025,.007,.327]);
  k.bars(front,"Interface gold contacts","input-pins",inputPins,"gold");
  const controller=part("io-device-regs","设备寄存器","CPU 可查询状态，也可从数据寄存器取一个单位",group(device,"Device controller / status and data registers",.31,.004,-.01));
  lift(controller,.25);k.component(controller,"Device interface ASIC","device-ic",0,0,0,.57,.66,.112);
  const registerBars:Bar[]=[];for(let i=0;i<4;i++)registerBars.push([-.145+i*.095,.135,.15,.055,.006,.145]);
  k.bars(controller,"Four bus lanes, schematic","device-registers",registerBars,"mark");
  port("deviceData",controller,.214,.151,.104);port("deviceStatus",controller,-.145,.150,-.214);
  const xtal=group(device,"Crystal oscillator",-.04,.018,-.43);
  k.box(xtal,"Ceramic pad",0,.019,0,.231,.038,.137,"black");k.box(xtal,"Hermetic metal lid",0,.054,0,.208,.051,.121,"silver",.024);

  const cpu=part("io-cpu","CPU","启动输入，按方式查询、搬运或处理通知",group(root,"03 / processor and host registers",-.075,.209,-1.01));
  k.box(cpu,"Socket body",0,.051,0,1.56,.101,1.06,"black",.044);
  const socket=rectangle(1.52,1.02,.060),opening=rectangle(1.22,.79,.035);
  socket.holes.push(new Path(opening.getPoints(7).reverse()));
  k.plate(cpu,"Pressed steel load frame around package","cpu-load-frame",socket,.035,.004,"blueFrame",0,.103);
  const packageP=part("io-cpu-package","CPU 封装","封装上的输入端口和执行区为功能示意",group(cpu,"Processor substrate and sectioned cap",-.035,.102,0));
  lift(packageP,.42);
  k.box(packageP,"Organic package substrate",0,.023,0,1.18,.046,.74,"cpuCarrier",.021);
  k.box(packageP,"Passivated silicon",0,.070,.008,.84,.052,.51,"die",.014);
  const capShape=outline([[-.53,-.32],[.53,-.32],[.53,-.126],[.272,-.126],[.224,-.17],[-.30,-.17],[-.30,.217],[-.42,.302],[-.53,.302]],.031);
  k.plate(packageP,"Sectioned heat-spreader rim","cpu-spreader",capShape,.063,.009,"silver",0,.074);
  const cpuLines:Bar[]=[];for(let i=0;i<7;i++)for(let lane=0;lane<3;lane++)cpuLines.push([-.22+lane*.216,.099,-.124+i*.043,.165,.006,.016]);
  k.bars(packageP,"Execution and register metallization","cpu-lanes",cpuLines,"gold");
  const lever=k.cyl(cpu,"Socket retention lever",.738,.157,.015,.023,.81,"silver");lever.rotation.x=Math.PI/2;
  k.box(cpu,"Retention hook",.697,.174,.386,.13,.032,.044,"dark");
  port("cpuData",packageP,.24,.137,.096);port("cpuControl",packageP,-.24,.139,-.111);

  const memory=part("io-memory","内存","设备输入的四个逻辑单位在观察窗中依次或成块写入",group(root,"04 / memory bank and logical destination window",2.33,.208,-.04));
  const socketM=group(memory,"Low-profile module socket",0,.012,-.18);
  k.box(socketM,"Polarised socket",- .01,.058,0,1.54,.116,.25,"black",.024);
  for(const x of [-.75,.75])k.box(socketM,"Retention clip",x,.116,.018,.08,.18,.27,"ceramic",.021);
  const ram=part("io-memory-module","内存模块","电路板上的存储器封装",group(memory,"Installed memory module",0,.123,-.18));lift(ram,.46);
  ram.rotation.x=-.36;
  k.box(ram,"Memory module fibre edge",0,.014,0,1.46,.028,.61,"boardEdge",.010);
  k.box(ram,"Memory module solder mask",0,.033,0,1.46,.012,.61,"memoryMask",.004);
  for(const [i,x] of [-.512,-.17,.171,.512].entries())k.box(ram,"FBGA package "+(i+1),x,.087,-.036,.27,.095,.313,"epoxy",.019);
  const gold:Bar[]=[];for(let i=0;i<38;i++){if(i===21)continue;gold.push([-.671+i*.036,.041,.253,.025,.005,.081]);}
  k.bars(ram,"Keyed module contact fingers","ram-edge",gold,"gold");
  const window=part("io-memory-window","内存接收区","四格对应原例的四个数据单位",group(memory,"Logical observation window / four received units",0,.006,.38));
  k.box(window,"Observation window dark substrate",0,.035,0,1.49,.070,.28,"memoryMask",.035);
  const empty=k.ink("Empty logical cell","#536568"),filled=k.ink("Delivered logical cell","#4ab09b");
  const cells=Array.from({length:4},(_,i)=>{
    const x=(i-1.5)*.331;
    k.box(window,"Empty destination field "+(i+1),x,.077,0,.272,.014,.127,empty,.005);
    const m=k.box(window,"Logical destination unit "+(i+1),x,.086,0,.261,.003,.116,filled,.001);
    m.userData.unit=i+1;return m;
  });
  port("memoryData",window,-.578,.090,-.052);

  const bay=group(board,"Removable controller edge socket",.02,.207,1.36);
  k.box(bay,"Socket housing",0,.063,0,1.93,.126,.221,"black",.025);
  k.box(bay,"Keyway",0,.128,0,1.72,.009,.088,"dark",.003);
  const springContacts:Bar[]=[];for(let i=0;i<30;i++)if(i!==17)springContacts.push([-.81+i*.056,.130,.013,.031,.009,.060]);
  k.bars(bay,"Bus spring contacts","aux-socket-contacts",springContacts,"gold");
  function auxiliary(id:"dma"|"channel"){
    const isDMA=id==="dma",base=part("io-"+id,isDMA?"DMA 控制器":"I/O 通道",isDMA?"CPU 设置传送后，由 DMA 控制器负责成块搬运":"I/O 专用执行单元读取通道程序",group(root,(isDMA?"05 / DMA register controller":"06 / programmable I-O channel"),.02,.341,.91));
    lift(base,.57);
    const outlineP=outline([[-.96,-.43],[-.87,-.51],[.82,-.51],[.97,-.37],[.97,.35],[.79,.47],[-.85,.47],[-.96,.352]],.046);
    for(const x of [-.83,.83])hole(outlineP,x,.27,.045);
    k.plate(base,"Mezzanine board core",id+"-core",outlineP,.044,.002,"boardEdge");
    k.plate(base,"Top solder mask",id+"-mask",outlineP,.006,.001,isDMA?"dmaMask":"channelMask",0,.047);
    const fingers:Bar[]=[];for(let i=0;i<30;i++)if(i!==17)fingers.push([-.81+i*.056,.055,.412,.034,.007,.086]);
    k.bars(base,"Mezzanine edge contacts",id+"-edge",fingers,"gold");
    const exec=k.component(base,isDMA?"Block transfer control ASIC":"Dedicated channel execution unit",id+"-asic",isDMA?-.08:.23,.055,-.072,isDMA?.73:.58,.47,.10);
    const slots:Bar[]=[];for(let i=0;i<5;i++)slots.push([-.22+i*.106,.175,.05,.061,.008,.102]);
    if(isDMA){
      k.bars(exec,"Address and count register field","dma-internal-registers",slots,"gold");
      for(const [i,x] of [-.68,.63].entries())k.component(base,"Register interface "+(i+1),"dma-reg-"+i,x,.054,-.06,.183,.259,.061);
      port("dmaData",exec,.245,.181,.072);port("dmaControl",exec,-.20,.181,-.14);
    }else{
      part("io-channel-engine","通道执行单元","I/O 专用处理机执行通道程序，与控制器协作搬运数据",exec);
      const program=part("io-channel-program","通道程序","CPU 交给通道的一组操作，由专用执行单元执行",group(base,"Channel program store and instruction bus",-.53,.055,-.04));
      k.component(program,"Program store","channel-program",0,0,0,.39,.44,.091);
      k.foil(base,"Instruction bus",id+"-program-bus",Array.from({length:5},(_,i)=>[[-.31,-.15+i*.042],[-.07,-.15+i*.042]]),.015,.055,"foil");
      port("channelData",exec,.14,.178,.074);port("channelProgram",program,-.08,.118,-.13);
    }
    for(const x of [-.83,.83])k.screw(base,"Mezzanine hold-down",x,.054,.27,.052);
    return base;
  }
  const dma=auxiliary("dma"),channel=auxiliary("channel");

  const overlay=group(root,"07 / schematic data and signalling paths");overlay.userData.presentationOnly=true;
  const dataMuted=k.ink("Available data direction","#609cf4"),dataActive=k.ink("Active data direction","#187dff");
  const dataSurface=k.ink("Two-tone blue data route","#ffffff");dataSurface.vertexColors=true;
  const blueFinishes=[[new Color("#2859a3"),new Color("#66aaff"),new Color("#bad9ff")],
    [new Color("#06378f"),new Color("#1989ff"),new Color("#e0f3ff")]] as const;
  const controlMuted=k.ink("Control and status path","#e59a4d"),controlActive=k.ink("Current command or notification","#ff842e");
  const beam=k.ink("Teaching packet / luminous envelope","#ffbd50"),core=k.ink("Packet leading face","#fff2c2");
  for(const m of [beam,core]){m.depthTest=false;m.depthWrite=false;}
  const wires:Wire[]=[],up=pt(0,1,0),tangent=new Vector3();
  const arrowG=k.form("flow-arrow",()=>new ConeGeometry(.053,.135,6));
  function cueMesh(parent:Group,name:string,g:BufferGeometry,m:Material){
    const mesh=new Mesh(g,m);mesh.name=name;mesh.userData.presentationOnly=true;mesh.raycast=()=>{};parent.add(mesh);return mesh;
  }
  function wire(id:string,source:Port,target:Port,role:Role,kind:Wire["kind"],waypoints:Wire["waypoints"]){
    const mount=group(overlay,id+" / "+source+" to "+target);
    mount.userData={wire:id,source,target,kind,role,presentationOnly:true};
    const m=kind==="data"?dataMuted:controlMuted,mesh=cueMesh(mount,kind==="data"?"Continuous data path":"Dashed signalling path",new BufferGeometry(),m);
    const arrows=[cueMesh(mount,"Transfer direction",arrowG,m)];
    wires.push({id,source,target,role,kind,group:mount,mesh,arrows,curve:new CatmullRomCurve3(),waypoints});
  }
  for(const role of ["cpu","dma","channel"] as const){
    const actor:Port=role==="cpu"?"cpuData":role==="dma"?"dmaData":"channelData";
    const destination:Port=role==="cpu"?"deviceStatus":role==="dma"?"dmaControl":"channelProgram";
    const lane=role==="cpu"?-.76:.62;
    wire(role+"-in","deviceData",actor,role,"data",(a,b)=>[a,pt(a.x+.25,a.y+.113,a.z+(role==="cpu"?-.12:.18)),
      pt(-1.14,Math.max(a.y,b.y)+.098,lane),pt(b.x-.29,b.y+.112,b.z+(role==="cpu"?.06:-.045)),b]);
    wire(role+"-out",actor,"memoryData",role,"data",(a,b)=>[a,pt(a.x+.31,a.y+.115,a.z+(role==="cpu"?.04:.064)),
      pt(1.10,Math.max(a.y,b.y)+.115,lane),pt(b.x-.28,b.y+.14,b.z+.04),b]);
    wire(role+"-command","cpuControl",destination,role,"control",(a,b)=>role==="cpu"?
      [a,pt(a.x-.14,a.y+.12,-1.41),pt(-1.40,Math.max(a.y,b.y)+.08,-1.60),pt(-2.26,b.y+.14,-.84),b]:
      [a,pt(-.86,a.y+.12,-.91),pt(-1.03,Math.max(a.y,b.y)+.11,-.03),pt(b.x-.24,b.y+.12,b.z-.21),b]);
    wire(role+"-notice",destination,"cpuControl",role,"notice",(a,b)=>role==="cpu"?
      [a,pt(-2.36,a.y+.14,-.78),pt(-1.40,Math.max(a.y,b.y)+.13,-1.46),pt(b.x-.16,b.y+.13,-1.37),b]:
      [a,pt(a.x+.10,a.y+.17,a.z-.18),pt(.87,Math.max(a.y,b.y)+.16,.055),pt(.91,b.y+.15,-1.46),
        pt(b.x+.17,b.y+.21,-1.45),b]);
  }
  const packet=group(overlay,"Input transfer / single transient signal");packet.userData={presentationOnly:true,ioPacket:true};
  const envelope=cueMesh(packet,"Packet body",k.form("packet-ellipsoid",()=>new SphereGeometry(1,16,10)),beam);
  envelope.scale.set(.059,.050,.111);envelope.renderOrder=21;
  const tip=cueMesh(packet,"Packet tip",envelope.geometry,core);tip.scale.set(.034,.035,.073);tip.position.z=.041;tip.renderOrder=22;
  const unitMarks=Array.from({length:4},(_,i)=>{
    const m=cueMesh(packet,"Packet constituent "+(i+1),k.form("packet-mark",()=>new SphereGeometry(.025,10,6)),core);
    m.position.set((i-1.5)*.057,.024,0);m.renderOrder=23;return m;
  });
  packet.visible=false;
  const io:IoInstrument={playback:null,cue:null};
  let transmission:{wire:Wire;fraction:number;scale:number}|null=null;
  function placePacket(){
    if(!transmission)return;
    const {wire,fraction,scale}=transmission;
    wire.curve.getPointAt(fraction,packet.position);wire.curve.getTangentAt(fraction,tangent);
    packet.quaternion.setFromUnitVectors(forward,tangent);packet.scale.setScalar(scale);packet.visible=scale>0;
  }
  const forward=pt(0,0,1);
  function resetPacket(){transmission=null;packet.visible=false;io.cue=null;io.playback=null;}
  function shadeDataTube(w:Wire,active:boolean){
    const g=w.mesh.geometry;if(g.userData.activeBlue===active)return;
    const n=g.getAttribute("normal"),colors=g.getAttribute("color")??new Float32BufferAttribute(new Float32Array(n.count*3),3);
    const [dark,blue,light]=blueFinishes[active?1:0],tint=new Color();
    for(let i=0;i<n.count;i++){
      const side=-.38*n.getX(i)+.84*n.getY(i)+.37*n.getZ(i);
      if(side>.65)tint.copy(blue).lerp(light,Math.min(1,(side-.65)/.34));
      else tint.copy(dark).lerp(blue,Math.max(0,Math.min(1,(side+.48)/.82)));
      colors.setXYZ(i,tint.r,tint.g,tint.b);
    }
    g.setAttribute("color",colors);colors.needsUpdate=true;g.userData.activeBlue=active;w.mesh.material=dataSurface;
  }
  function reshape(){
    for(const w of wires){
      const a=root.worldToLocal(ports[w.source].getWorldPosition(new Vector3())),b=root.worldToLocal(ports[w.target].getWorldPosition(new Vector3()));
      w.curve.points=w.waypoints(a,b);w.curve.updateArcLengths();
      const segments=52,sides=6,geo=new TubeGeometry(w.curve,segments,w.kind==="data"?.022:.016,sides,false);
      if(w.kind!=="data"){
        const old=geo.index!.array,idx:number[]=[];
        for(let i=0;i<segments;i++)if(i%4<2)for(let j=0;j<6*sides;j++)idx.push(old[i*sides*6+j]!);
        geo.setIndex(idx);
      }
      w.mesh.geometry.dispose();w.mesh.geometry=geo;
      if(w.kind==="data")shadeDataTube(w,!!w.group.userData.active);
      for(const arrow of w.arrows){w.curve.getPointAt(.56,arrow.position);w.curve.getTangentAt(.56,tangent);arrow.quaternion.setFromUnitVectors(up,tangent);}
    }
    placePacket();
  }
  const bankLabels:CourseModel["bankLabels"]=[];
  const memoryTag={id:"io-memory",text:"",anchor:ports.memoryData,halfWidth:0,halfDepth:0};
  const cpuTag={id:"io-cpu",text:"",anchor:ports.cpuData,halfWidth:0,halfDepth:0};
  const deviceTag={id:"io-device",text:"输入设备",anchor:ports.deviceStatus,halfWidth:0,halfDepth:0};
  const dmaTag={id:"io-dma",text:"DMA 控制器",anchor:ports.dmaData,halfWidth:0,halfDepth:0};
  const channelTag={id:"io-channel",text:"I/O 通道",anchor:ports.channelProgram,halfWidth:0,halfDepth:0};
  function showDelivered(count:number){
    memoryTag.text="内存 "+count+"/4";memory.userData.delivered=count;
    cells.forEach((cell,i)=>{cell.scale.setScalar(i<count?1:0);cell.userData.delivered=i<count;});
    allParts.get("io-memory-window")!.detail="已传送 "+count+" / 4 单位";
  }
  function selectRoute(s:IoControlAssetState){
    const role=roleFor(s.mode),event=eventFor(s);
    for(const w of wires){
      const data=w.kind==="data",reverse=w.kind==="notice";
      w.group.visible=w.role===role&&(data||(reverse?event==="notice"||event==="poll":event!=="notice"));
      const active=w.group.visible&&(data?event==="data":reverse?event==="notice"||event==="poll":event==="command"||event==="poll");
      w.group.userData.active=active;
      const finish=data?(active?dataActive:dataMuted):(active?controlActive:controlMuted);
      if(data)shadeDataTube(w,active);else w.mesh.material=finish;
      w.arrows.forEach(arrow=>{arrow.material=finish;arrow.scale.setScalar(data&&active?1.18:1);});
    }
  }
  let generation=0,lastLift=-1;
  function update(state:CourseAssetState){
    if(state.topic!=="io-control")return;
    generation++;resetPacket();root.userData.mode=state.mode;
    dma.visible=state.mode==="dma";channel.visible=state.mode==="channel";
    parts.clear();for(const [id,p] of allParts){
      if(id==="io-dma"&&!dma.visible||id.startsWith("io-channel")&&!channel.visible)continue;parts.set(id,p);
    }
    cpuTag.text="CPU · "+state.cpuState;allParts.get("io-cpu")!.detail="CPU · "+state.cpuState;
    allParts.get("io-device-regs")!.detail="通知 / 完成 · "+state.notification;
    bankLabels.splice(0,bankLabels.length,deviceTag,cpuTag,memoryTag);
    if(dma.visible)bankLabels.push(dmaTag);if(channel.visible)bankLabels.push(channelTag);
    const current=eventFor(state);
    deviceTag.text=state.notification==="未就绪"?"设备 · 未就绪":state.notification==="查询发现就绪"||state.notification==="收到中断"?"设备 · 已就绪":"输入设备";
    cpu.userData.role=state.cpuState;root.userData.transferBy=state.transferBy;root.userData.event=current;
    showDelivered(state.transferred);selectRoute(state);
  }
  function transition(before:CourseAssetState,after:CourseAssetState){
    if(before.topic!=="io-control"||after.topic!==before.topic||before.mode!==after.mode||after.step!==before.step+1)return;
    const event=eventFor(after);if(event==="idle")return;
    const role=roleFor(after.mode),prefix=role+"-";
    const ids=event==="data"?["in","out"]:event==="poll"?["command","notice"]:[event];
    const legs=ids.map(id=>wires.find(w=>w.id===prefix+id)!);
    const units=after.transferred-before.transferred;if(event==="data"&&units<=0)return;
    const ticket=++generation;
    return (t:number)=>{
      if(ticket!==generation)return;
      if(t>=1){resetPacket();showDelivered(after.transferred);return;}
      const arrived=t>=.86-1e-10;
      const atActor=legs.length===2&&t>=.45&&t<.54;
      const leg=legs.length===2&&t>=.54?1:0;
      const start=leg===1?.54:.08,end=legs.length===2&&leg===0?.45:.86;
      const raw=Math.max(0,Math.min(1,(t-start)/(end-start))),fraction=raw*raw*(3-2*raw);
      transmission={wire:legs[leg]!,fraction,scale:arrived?(1-t)/.14:1};
      const data=event==="data",text=data?units+"单位":event==="poll"?(leg?"查询结果":"查询"):
        event==="notice"?(after.notification==="收到中断"?"中断":after.notification):after.mode==="channel"?"通道程序":"启动";
      io.cue={object:packet,text,kind:data?"data":event==="notice"?"notice":"control",stage:arrived?"arrival":atActor?"actor":t<.08?"departure":"transit",
        units:data?units:0,wire:transmission.wire.id,progress:t};
      io.playback=data&&!arrived?{mode:after.mode,step:after.step,delivered:before.transferred}:null;
      if(data)showDelivered(arrived?after.transferred:before.transferred);
      unitMarks.forEach((mark,i)=>{mark.visible=data&&units>1&&i<units;mark.position.x=(i-(units-1)/2)*.057;});
      envelope.scale.x=units>1?.033+units*.028:.059;beam.color.set(data?"#ffc15c":"#f7aa5d");
      placePacket();
    };
  }
  function setExplode(amount:number){
    const t=Math.min(1,Math.max(0,amount));if(t===lastLift)return;lastLift=t;
    stageMoves.forEach(({g,y,dy})=>{g.position.y=y+dy*t;});reshape();
  }
  setExplode(0);update(initial);
  return {root,parts,units:new Map(),datums:[],numerals:[],bankLabels,ioInstrument:io,transitionDuration:1360,
    update,transition,setExplode,signal:undefined,dispose(){generation++;resetPacket();for(const w of wires)w.mesh.geometry.dispose();k.dispose();root.clear();},
  };
}
