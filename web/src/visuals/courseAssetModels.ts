import {
  BoxGeometry, BufferGeometry, Color, CylinderGeometry, ExtrudeGeometry, Float32BufferAttribute,
  Group, Mesh, MeshStandardMaterial, Path, Shape, TorusGeometry,
} from "three";
import { RoundedBoxGeometry } from "three/addons/geometries/RoundedBoxGeometry.js";
import type { BufferAssetState, CourseAssetState, PartitionAssetState } from "../courseAssetBridge";

const COLORS = {
  chassis: "#343c5c", graphite: "#263046", enamel: "#cbd5db", alloy: "#b0c2cf",
  satin: "#8193a6", brass: "#c99754", copper: "#b66b48", ceramic: "#f0f1e5",
  teal: "#428c8c", jade: "#80bbb3", violet: "#7a74b1", lime: "#cbea81",
  amber: "#ddad61", navy: "#46527e", lavender: "#a198c6", ink: "#253451",
} as const;
type Finish = keyof typeof COLORS;
type Block = PartitionAssetState["segments"][number];
type Bar = [number, number, number, number, number, number];
export interface BenchPart { id: string; label: string; detail: string; object: Group }
const ORIGIN = -2.95, SPAN = 5.90;
const addressX = (kb: number) => ORIGIN + SPAN * kb / 512;

function group(parent: Group, name: string, x = 0, y = 0, z = 0) {
  const node = new Group(); node.name = name; node.position.set(x,y,z); parent.add(node); return node;
}

// Geometry only: the browser and the offline GLB exporter use the same parts.
// All upper faces lie in XZ, and positive Z is the readable front of a bench.
class BenchTools {
  geometries = new Map<string, BufferGeometry>();
  materials = new Map<string, MeshStandardMaterial>();
  finish(id: Finish) {
    let m = this.materials.get(id);
    if (!m) {
      const bare = ["alloy","satin","brass","copper"].includes(id);
      m = new MeshStandardMaterial({ color: COLORS[id], metalness: bare ? .78 : .26, roughness: bare ? .29 : .42 });
      m.name = id; this.materials.set(id,m);
    }
    return m;
  }
  geom(key: string, build: () => BufferGeometry) {
    if (!this.geometries.has(key)) this.geometries.set(key,build());
    return this.geometries.get(key)!;
  }
  mesh(parent: Group, name: string, geometry: BufferGeometry, finish: Finish, x=0,y=0,z=0) {
    const m = new Mesh(geometry,this.finish(finish));
    m.name=name; m.position.set(x,y,z); m.castShadow=true; m.receiveShadow=true; parent.add(m); return m;
  }
  box(p: Group,n: string,x: number,y: number,z: number,w: number,h: number,d: number,r: number,f: Finish) {
    const radius=Math.max(0,Math.min(r,w/2-.0001,h/2-.0001,d/2-.0001));
    const geo=this.geom(["box",w,h,d,radius].join("/"),()=>radius
      ? new RoundedBoxGeometry(w,h,d,radius>.075?2:1,radius) : new BoxGeometry(w,h,d));
    return this.mesh(p,n,geo,f,x,y,z);
  }
  cylinder(p: Group,n: string,x: number,y: number,z: number,r: number,h: number,f: Finish,segments=32) {
    return this.mesh(p,n,this.geom(["cylinder",r,h,segments].join("/"),()=>new CylinderGeometry(r,r,h,segments)),f,x,y,z);
  }
  ring(p: Group,n: string,x: number,y: number,z: number,r: number,t: number,f: Finish) {
    const m=this.mesh(p,n,this.geom(["ring",r,t].join("/"),()=>new TorusGeometry(r,t,8,40)),f,x,y,z);
    m.rotation.x=-Math.PI/2; return m;
  }
  slab(p: Group,n: string,key: string,shape: Shape,h: number,bevel: number,f: Finish,x=0,y=0,z=0) {
    const geo=this.geom(key,()=>new ExtrudeGeometry(shape,{depth:h,bevelEnabled:bevel>0,
      bevelThickness:bevel,bevelSize:bevel,bevelSegments:2,curveSegments:6}).rotateX(-Math.PI/2));
    return this.mesh(p,n,geo,f,x,y,z);
  }
  bars(p: Group,n: string,key: string,bars: Bar[],f: Finish) {
    const geo=this.geom(key,()=>{
      const unit=new BoxGeometry(), pos=unit.getAttribute("position"), norm=unit.getAttribute("normal");
      const vertices:number[]=[], normals:number[]=[], indices:number[]=[];
      bars.forEach(([x,y,z,w,h,d],i)=>{
        for(let j=0;j<pos.count;j++){
          vertices.push(x+pos.getX(j)*w,y+pos.getY(j)*h,z+pos.getZ(j)*d);
          normals.push(norm.getX(j),norm.getY(j),norm.getZ(j));
        }
        for(const v of unit.index!.array)indices.push(i*pos.count+v);
      });
      unit.dispose();
      const g=new BufferGeometry();g.setAttribute("position",new Float32BufferAttribute(vertices,3));
      g.setAttribute("normal",new Float32BufferAttribute(normals,3));g.setIndex(indices);return g;
    });
    return this.mesh(p,n,geo,f);
  }
  screw(p: Group,n: string,x: number,y: number,z: number,r=.075) {
    const s=group(p,n,x,y,z);
    this.cylinder(s,"Countersunk steel head",0,0,0,r,.03,"satin",24);
    this.cylinder(s,"Hex recess",0,.016,0,r*.45,.006,"graphite",6);
  }
  dispose() {
    this.geometries.forEach(g=>g.dispose());this.materials.forEach(m=>m.dispose());
  }
}

function outline(w:number,d:number,c:number) {
  const x=w/2,z=d/2,s=new Shape();
  s.moveTo(-x+c,-z);s.lineTo(x-c,-z);s.quadraticCurveTo(x-c*.55,-z,x,-z+c);
  s.lineTo(x,z-c);s.quadraticCurveTo(x,z-c*.6,x-c,z);s.lineTo(-x+c,z);
  s.quadraticCurveTo(-x+c*.6,z,-x,z-c);s.lineTo(-x,-z+c);s.quadraticCurveTo(-x,-z+c*.6,-x+c,-z);s.closePath();
  return s;
}
function slotHole(s: Shape, x:number,z:number,w:number,d:number) {
  const path=new Path(),r=Math.min(w,d)*.45,a=x-w/2,b=x+w/2,c=z-d/2,e=z+d/2;
  path.moveTo(a+r,c);path.lineTo(b-r,c);path.quadraticCurveTo(b,c,b,c+r);path.lineTo(b,e-r);
  path.quadraticCurveTo(b,e,b-r,e);path.lineTo(a+r,e);path.quadraticCurveTo(a,e,a,e-r);path.lineTo(a,c+r);path.quadraticCurveTo(a,c,a+r,c);
  path.closePath();s.holes.push(path);
}
const seven:Record<string,string> = {
  "0":"abcdef","1":"bc","2":"abged","3":"abgcd","4":"fgbc","5":"afgcd","6":"afgecd","7":"abc","8":"abcdefg","9":"abfgcd",
  O:"abcdef",S:"afgcd",J:"bcde",C:"afed",P:"abfge",U:"bcdef",
};
function digitBars(value:string,x:number,y:number,z:number,height:number):Bar[] {
  const result:Bar[]=[];const advance=.73*height,w=.49*height,t=.079*height,h=.4*height;
  const specs:Record<string,[number,number,number,number]>={
    a:[0,.46*height,w,t],g:[0,0,w,t],d:[0,-.46*height,w,t],
    b:[w/2,.23*height,t,h],c:[w/2,-.23*height,t,h],e:[-w/2,-.23*height,t,h],f:[-w/2,.23*height,t,h],
  };
  [...value].forEach((char,i)=>{
    for(const segment of seven[char]??""){
      const [dx,dy,sx,sz]=specs[segment]!;
      result.push([x+(i-(value.length-1)/2)*advance+dx,y,z-dy,sx,.008,sz]);
    }
  });return result;
}

function chassis(k:BenchTools,root:Group,variant:"address"|"transfer"){
  const p=group(root,"01 / instrument chassis");
  const d=variant==="address"?2.95:3.05;
  k.slab(p,"Powder-coated lower casting","lower/"+d,outline(7.80,d,.31),.26,.055,"chassis",0,.16,0);
  k.slab(p,"Continuous dark gasket","seal/"+d,outline(7.74,d-.04,.28),.047,.023,"graphite",0,.448,0);
  const lid=outline(7.68,d-.09,.29);
  for(const x of [-3.56,3.56])for(let n=0;n<3;n++)slotHole(lid,x,(n-1)*.24,.19,.09);
  k.slab(p,"Beveled instrument deck","deck/"+d,lid,.128,.031,"enamel",0,.505,0);
  for(const x of [-3.56,3.56])k.box(p,"Recessed ventilation lining",x,.539,0,.26,.039,.69,.018,"graphite");
  for(const x of [-3.38,3.38])for(const z of [-1.12,1.12]){
    k.cylinder(p,"Foot / isolator",x,.104,z,.20,.172,"graphite");
    k.cylinder(p,"Foot / metallic collar",x,.148,z,.205,.031,"satin");
    k.screw(p,"Captive screw",x,.671,z);
  }
  const face=group(p,"Front access strip",0,.334,d/2+.059);
  k.box(face,"Recessed front service cover",0,0,0,5.96,.18,.076,.038,"navy");
  const vents:Bar[]=[];
  for(const side of [-1,1])for(let i=0;i<8;i++)vents.push([side*(1.66+i*.135),0,.042,.073,.067,.018]);
  k.bars(face,"Laser-cut vent recesses","skirt-vents",vents,"graphite");
  k.box(face,"Front brass witness mark",.02,0,.042,.88,.024,.016,.007,"brass");
}

interface MovingGroup { object:Group; base:number; lift:number }
export interface UnitPart { id:number; object:Group; targetX:number }
export function buildCourseAsset(initial: CourseAssetState) {
  const k=new BenchTools(),root=new Group();root.name=initial.topic==="partition-homework"?"Address space / section instrument":"FIFO / transfer instrument";
  const parts=new Map<string,BenchPart>(), lifted:MovingGroup[]=[], units=new Map<number,UnitPart>();
  const pick=(id:string,label:string,detail:string,object:Group)=>{
    object.userData={...object.userData,partId:id,label,detail};parts.set(id,{id,label,detail,object});return object;
  };
  function lift(obj:Group,amount:number){lifted.push({object:obj,base:obj.position.y,lift:amount});}
  function rail(p:Group,n:string,x:number,y:number,z:number,len:number,r:number,f:Finish){
    const m=k.cylinder(p,n,x,y,z,r,len,f,28);m.rotation.z=Math.PI/2;return m;
  }
  const baseType=initial.topic==="partition-homework"?"address":"transfer";chassis(k,root,baseType);
  const data=group(root,"03 / removable teaching assembly",0,.68,0);
  let update: (state:CourseAssetState)=>void;
  let signal: Mesh<BufferGeometry,MeshStandardMaterial> | undefined;
  if(initial.topic==="partition-homework"){
    const bed=group(root,"02 / address calibration fixture",0,.69,0);
    k.box(bed,"Recessed carrier bed",0,.026,-.12,6.27,.11,1.64,.042,"graphite");
    for(const z of [-.74,.48]){
      rail(bed,"Ground steel guide",0,.172,z,6.27,.076,"satin");
      for(const sign of [-1,1]){
        k.box(bed,"Machined end stop",sign*3.12,.133,z,.21,.27,.28,.04,"alloy");
        k.screw(bed,"Guide fastener",sign*3.12,.279,z,.047);
      }
    }
    const scale=group(bed,"Fixed 0–512 KB scale",0,.05,1.03);
    k.box(scale,"Anodized rule",0,0,0,6.42,.075,.58,.029,"alloy");
    const ticks:Bar[]=[],numbers:Bar[]=[];
    for(let a=0;a<=512;a+=8){
      const l=a%128===0?.186:a%32===0?.13:.072;
      ticks.push([addressX(a),.042,-.252+l/2,.014,.01,l]);
      if(a%128===0)numbers.push(...digitBars(String(a),addressX(a),.043,.096,.162));
    }
    k.bars(scale,"Engraved KB graduations","rule-ticks",ticks,"ink");
    k.bars(scale,"Permanent address numerals","rule-numbers",numbers,"ink");
    const lock=group(bed,"OS boundary keeper",addressX(126),.15,-.89);
    k.box(lock,"Brass indexing stop",0,.017,0,.088,.21,.19,.025,"brass");
    k.screw(lock,"Stop screw",0,.128,0,.031);
    const joists:Bar[]=[];
    for(let i=0;i<15;i++)joists.push([ORIGIN+(i+.5)*SPAN/15,.102,-.12,.066,.11,1.15]);
    k.bars(bed,"Support cross-members","address-joists",joists,"alloy");
    lift(data,.78);
    function segment(block:Block){
      const w=addressX(block.end)-addressX(block.start),cx=(addressX(block.end)+addressX(block.start))/2;
      const p=group(data,`${block.kind} / ${block.start}–${block.end} KB`,cx,.19,-.12);
      const id=block.kind==="free"?"free-"+block.start:block.kind;
      const label=block.kind==="free"?"空闲区":block.kind==="OS"?"OS 保护区":block.kind;
      pick(id,label,`[${block.start}, ${block.end}) KB · ${block.end-block.start} KB`,p);
      p.userData.addressStart=block.start;p.userData.addressEnd=block.end;
      const cw=w-.018;
      // The two datum shoes end at the exact KB boundaries. The upper cover
      // has a fine assembly seam without shortening the physical interval.
      for(const z of [-.54,.54])k.box(p,"Full-interval datum shoe",0,.026,z,w,.047,.11,.012,"satin");
      if(block.kind==="free"){
        const meshPlate=outline(cw-.03,1.12,.035);
        const columns=Math.max(1,Math.floor((cw-.15)/.20));
        const pitch=(cw-.18)/columns;
        for(let col=0;col<columns;col++)for(let row=0;row<3;row++){
          slotHole(meshPlate,-(cw-.18)/2+(col+.5)*pitch,(row-1)*.30,Math.min(pitch*.66,.15),.215);
        }
        k.slab(p,"Open perforated free-span tray","perforation/"+cw,meshPlate,.050,.008,"jade",0,.048,0);
        for(const z of [-.59,.59])k.box(p,"Teal frame lip",0,.111,z,cw,.145,.085,.022,"teal");
        for(const x of [-(cw-.048)/2,(cw-.048)/2])k.box(p,"Open frame end",x,.11,0,.047,.14,1.17,.011,"teal");
        k.box(p,"Brass range witness",0,.153,.63,Math.min(.29,cw*.4),.026,.035,.008,"brass");
      }else{
        const finish:Finish=({OS:"navy",J1:"teal",J2:"amber",J3:"lavender",J4:"violet",J5:"jade"} as const)[block.kind];
        k.box(p,"Lower cassette shoe",0,.105,0,cw,.21,1.20,.044,"graphite");
        k.box(p,"Anodized working volume",0,.335,0,cw-.012,.38,1.19,.062,finish);
        k.box(p,"Inset top plate",0,.535,-.02,cw-.080,.071,.99,.027,block.kind==="OS"?"chassis":finish);
        const ridges:Bar[]=[];
        const count=Math.max(2,Math.floor((cw-.10)/.13));
        for(let i=0;i<count;i++){
          const x=-cw/2+.11+(cw-.22)*(i+.5)/count;
          ridges.push([x,.590,-.11,.048,.065,.69]);
        }
        k.bars(p,"Milled dorsal grip ribs","ribs/"+cw,ridges,block.kind==="OS"?"satin":finish);
        k.bars(p,"Cassette engraving "+block.kind,"address-mark/"+block.kind,
          digitBars(block.kind,0,.576,.39,.137),block.kind==="OS"?"ceramic":"ink");
        for(const sign of [-1,1]){
          k.box(p,"Front retention clip",sign*(cw/2-.091),.21,.604,.084,.16,.037,.011,"alloy");
        }
        k.box(p,"Front identification inlay",0,.349,.607,Math.min(.44,cw*.44),.044,.028,.012,"graphite");
        k.box(p,"Inlay marker",0,.349,.624,Math.min(.16,cw*.22),.025,.014,.005,"brass");
      }
      return p;
    }
    update=state=>{
      if(state.topic!=="partition-homework")return;
      const keep=new Set(state.segments.map(b=>b.kind+":"+b.start+":"+b.end));
      for(const node of [...data.children])if(!keep.has(node.userData.key)){
        parts.delete(node.userData.partId);data.remove(node);
      }
      for(const b of state.segments){
        const key=b.kind+":"+b.start+":"+b.end;
        if(!data.children.some(n=>n.userData.key===key)){const p=segment(b);p.userData.key=key;}
      }
    };
  }else{
    const board=group(root,"02 / transfer backplane",0,.680,0);
    k.box(board,"Recessed backplane",0,.018,-.05,6.96,.10,1.76,.048,"navy");
    for(const z of [-.78,.76]){
      rail(board,"Process bus conduit",0,.16,z,6.94,.045,"brass");
      for(const x of [-2.93,-1.76,1.73,2.99])k.box(board,"Conduit saddle",x,.133,z,.12,.105,.17,.025,"alloy");
    }
    const cpu=pick("cpu","CPU","发送端",group(data,"CPU / supply package",-2.72,.12,-.03));lift(cpu,.39);
    k.box(cpu,"Ceramic socket",0,.08,0,1.42,.17,1.48,.087,"graphite");
    const pins:Bar[]=[];
    for(let i=0;i<9;i++){
      const q=(i-4)*.14;
      for(const sign of [-1,1])pins.push([q,.15,sign*.72,.046,.06,.24],[sign*.68,.15,q,.22,.06,.046]);
    }
    k.bars(cpu,"Thirty-six plated package leads","cpu-leads",pins,"brass");
    k.box(cpu,"Green laminate",0,.219,0,1.38,.113,1.38,.045,"teal");
    k.slab(cpu,"Chamfered heat spreader","cpu-spreader",outline(1.16,1.14,.13),.16,.045,"alloy",0,.277,0);
    for(let i=-3;i<=3;i++)k.box(cpu,"Heat sink fin",i*.139,.541,-.055,.068,.14,.79,.022,"satin");
    k.bars(cpu,"CPU marking","cpu-type-mark",digitBars("CPU",0,.486,.44,.13),"ink");
    k.cylinder(cpu,"Pin-one witness",-.53,.285,.52,.056,.019,"brass",20);
    const output=pick("device","输出设备","每次处理 1 单位",group(data,"Output / roller terminal",2.68,.09,-.05));lift(output,.39);
    k.box(output,"Bolted output pedestal",0,.102,0,1.58,.201,1.55,.078,"graphite");
    const cover=outline(1.44,1.36,.16);
    slotHole(cover,.03,-.22,1.09,.47);
    for(let i=-2;i<=2;i++)slotHole(cover,i*.17,.42,.08,.18);
    k.slab(output,"Milled shell with roller outlet","output-cover",cover,.28,.043,"enamel",0,.225,0);
    k.box(output,"Dark outlet well",0,.322,.22,1.10,.19,.54,.035,"graphite");
    rail(output,"Visible output roller",.02,.527,.22,1.07,.132,"graphite");
    for(const x of [-.37,-.20,.20,.37]){const ring=k.ring(output,"Roller traction ring",x,.527,.22,.134,.012,"satin");ring.rotation.set(0,Math.PI/2,0);}
    k.box(output,"Output guide lip",.015,.49,.49,1.18,.07,.085,.027,"alloy");
    for(const x of [-.58,.58])k.screw(output,"Housing screw",x,.555,-.38,.052);
    const bank=pick("bank","缓冲区","4 个暂存槽",group(data,"Queue / sectional magazine",0,.095,-.045));lift(bank,.55);
    const payload=group(data,"Physical data tokens",0,.095,-.045);lift(payload,.55);
    const lamp=k.box(board,"Output activity indicator",1.89,.124,.78,.31,.035,.095,.014,"lime");
    lamp.material=lamp.material.clone();lamp.material.emissive=new Color("#91c86b");
    lamp.material.emissiveIntensity=.1;signal=lamp;
    let capacity=0;
    const cellX=(i:number,n:number)=>n===1?0:(1.5-i)*.75;
    function fitMagazine(n:number){
      bank.clear();const w=n===1?1.05:3.17;
      k.box(bank,"Magazine plinth",0,.074,0,w,.19,1.25,.063,"graphite");
      k.box(bank,"Inset well floor",0,.18,0,w-.13,.065,1.12,.022,"teal");
      for(const z of [-.569,.569])k.box(bank,"Anodized magazine side",0,.291,z,w,.29,.10,.035,"alloy");
      for(let i=0;i<=n;i++){
        const x=n===1?(-.45+i*.90):(i-2)*.75;
        k.box(bank,"Divider "+i,x,.29,0,.063,.32,1.11,.018,"satin");
      }
      for(let i=0;i<n;i++){
        const x=cellX(i,n);
        for(const z of [-.28,.28])k.box(bank,"Spring contact",x,.24,z,.39,.042,.075,.013,"brass");
      }
      if(n===1){
        for(const sign of [-1,1])for(const z of [-.29,.29])rail(bank,"Direct handshake bridge",sign*1.14,.228,z,1.23,.049,"copper");
      }
      const entry=parts.get("bank")!;entry.label=n===1?"直接交接位":"缓冲区";entry.detail=n===1?"单单位握手":"4 个暂存槽";
      bank.name=n===1?"Direct handoff / single socket":"Four-slot FIFO magazine";bank.userData.label=entry.label;bank.userData.detail=entry.detail;
    }
    function token(id:number){
      const p=group(payload,"Data unit "+id,0,0,0);pick("unit-"+id,"单位 "+id,"队列中的数据单位",p);
      k.box(p,"Keyed lower plug",0,.307,0,.57,.17,.80,.044,"graphite");
      k.box(p,"Jade cartridge shell",0,.525,0,.623,.34,.93,.066,"jade");
      k.box(p,"Dark inset numeral plate",0,.71,.015,.47,.044,.65,.018,"navy");
      k.bars(p,"Raised number "+id,"token-no-"+id,digitBars(String(id),0,.737,.015,.40),"ceramic");
      for(const x of [-.19,.19])k.box(p,"Contact strip",x,.464,.468,.080,.135,.024,.008,"brass");
      return p;
    }
    update=state=>{
      if(state.topic!=="buffering-basics")return;
      if(capacity!==state.capacity){capacity=state.capacity;fitMagazine(capacity);}
      for(const [id,u] of units)if(!state.queue.includes(id)){parts.delete("unit-"+id);payload.remove(u.object);units.delete(id);}
      state.queue.forEach((id,i)=>{
        const targetX=cellX(i,capacity);
        let u=units.get(id);
        if(!u){const object=token(id);u={id,object,targetX};units.set(id,u);}
        u.targetX=targetX;u.object.position.x=targetX;u.object.position.y=0;
        const item=parts.get("unit-"+id)!;item.detail=i===0?"队首 · 下一单位由设备取出":"排在第 "+(i+1)+" 位";u.object.userData.detail=item.detail;
      });
      parts.get("cpu")!.detail="已发送 "+state.produced+" / 6 单位";
      parts.get("device")!.detail="已处理 "+state.consumed+" / 6 单位";
    };
  }
  update(initial);
  return { root, parts, units, update, signal,
    setExplode(amount:number){for(const item of lifted)item.object.position.y=item.base+item.lift*amount;},
    dispose(){if(signal)signal.material.dispose();k.dispose();root.clear();},
  };
}
export type CourseModel = ReturnType<typeof buildCourseAsset>;
