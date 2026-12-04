import {
  BoxGeometry, BufferGeometry, CatmullRomCurve3, Color, CubicBezierCurve3, CylinderGeometry, ExtrudeGeometry, Float32BufferAttribute,
  Group, Mesh, MeshStandardMaterial, Path, Shape, TorusGeometry, TubeGeometry, Vector3,
} from "three";
import { RoundedBoxGeometry } from "three/addons/geometries/RoundedBoxGeometry.js";
import type { BufferAssetState, CourseAssetState, PartitionAssetState, StorageLevel } from "../courseAssetBridge";

const COLORS = {
  chassis: "#343c5c", graphite: "#263046", enamel: "#cbd5db", alloy: "#b0c2cf",
  satin: "#8193a6", brass: "#c99754", copper: "#b66b48", ceramic: "#f0f1e5",
  teal: "#428c8c", jade: "#80bbb3", violet: "#7a74b1", lime: "#cbea81",
  amber: "#ddad61", navy: "#46527e", lavender: "#a198c6", ink: "#253451",
  pagingSource: "#283878", pagingRoute: "#43b79a",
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
  O:"abcdef",S:"afgcd",J:"bcde",C:"afed",P:"abfge",U:"bcdef",E:"afged",F:"afge",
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

function chassis(k:BenchTools,root:Group,variant:"address"|"transfer"|"paging"){
  const p=group(root,"01 / instrument chassis");
  const d=variant==="paging"?4.72:variant==="address"?2.95:3.05;
  k.slab(p,"Powder-coated lower casting","lower/"+d,outline(7.80,d,.31),.26,.055,"chassis",0,.16,0);
  k.slab(p,"Continuous dark gasket","seal/"+d,outline(7.74,d-.04,.28),.047,.023,"graphite",0,.448,0);
  const lid=outline(7.68,d-.09,.29);
  for(const x of [-3.56,3.56])for(let n=0;n<3;n++)slotHole(lid,x,(n-1)*.24,.19,.09);
  k.slab(p,"Beveled instrument deck","deck/"+d,lid,.128,.031,"enamel",0,.505,0);
  for(const x of [-3.56,3.56])k.box(p,"Recessed ventilation lining",x,.539,0,.26,.039,.69,.018,"graphite");
  const footZ=variant==="paging"?2.03:1.12;
  for(const x of [-3.38,3.38])for(const z of [-footZ,footZ]){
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
export interface OffsetDatum { id:"logical"|"physical"|"block"; tip:Group; text:string }
interface BankLabel { id:string; text:string; anchor:Group; halfWidth:number; halfDepth:number }
export function buildCourseAsset(initial: CourseAssetState) {
  const k=new BenchTools(),root=new Group();
  const titles={"partition-homework":"Address space / section instrument","address-homework":"Paged address / translation comparator",
    "file-linked":"Linked file / table and block locator","storage-hierarchy":"Storage / residency and copy bench","buffering-basics":"FIFO / transfer instrument"};
  root.name=titles[initial.topic];
  const parts=new Map<string,BenchPart>(), lifted:MovingGroup[]=[], units=new Map<number,UnitPart>();
  const datums:OffsetDatum[]=[],numerals:Mesh[]=[],bankLabels:BankLabel[]=[];
  const pick=(id:string,label:string,detail:string,object:Group)=>{
    object.userData={...object.userData,partId:id,label,detail};parts.set(id,{id,label,detail,object});return object;
  };
  function lift(obj:Group,amount:number){lifted.push({object:obj,base:obj.position.y,lift:amount});}
  function rail(p:Group,n:string,x:number,y:number,z:number,len:number,r:number,f:Finish){
    const m=k.cylinder(p,n,x,y,z,r,len,f,28);m.rotation.z=Math.PI/2;return m;
  }
  const baseType=initial.topic==="partition-homework"?"address":initial.topic==="address-homework"||initial.topic==="file-linked"?"paging":"transfer";chassis(k,root,baseType);
  const data=group(root,"03 / removable teaching assembly",0,.68,0);
  let update: (state:CourseAssetState)=>void;
  let signal: Mesh<BufferGeometry,MeshStandardMaterial> | undefined;
  let transition:((before:CourseAssetState,after:CourseAssetState)=>((progress:number)=>void)|undefined)|undefined;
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
  }else if(initial.topic==="address-homework"){
    // Two sloped teaching racks share one byte axis. The page-table cords lie
    // in the space between racks, not over their numbered faces.
    const pitch=.48,width=1.55,byteSpan=1.28,byteOrigin=-byteSpan/2;
    const pageX=-2.43,frameX=[.87,2.63];
    const deck=group(data,"02 / inclined comparator frame",0,.54,0);
    deck.rotation.x=.20;
    const liftDeck=group(deck,"03 / removable plates and page-table cords",0,.16,0);
    lift(liftDeck,.54);
    bankLabels.push(
      {id:"pages",text:"逻辑页",anchor:group(liftDeck,"Logical rack reference",pageX,.20,0),halfWidth:width/2,halfDepth:2*pitch},
      {id:"frames",text:"物理页框",anchor:group(liftDeck,"Physical rack reference",(frameX[0]!+frameX[1]!)/2,.20,0),
        halfWidth:(frameX[1]!-frameX[0]!+width)/2,halfDepth:4*pitch},
    );
    function rack(x:number,n:number,w:number,name:string){
      const depth=n*pitch+.16;
      k.box(deck,name+" / graphite cradle",x,.01,0,w+.12,.16,depth,.067,"graphite");
      for(const side of [-1,1])k.box(deck,name+" / polished rail",x+side*(w/2+.028),.107,0,.074,.09,depth-.085,.026,"satin");
      const contacts:Bar[]=[];
      for(let i=0;i<n;i++)for(const sign of [-1,1])
        contacts.push([x+sign*.40,.128,(i-(n-1)/2)*pitch,.25,.04,.075]);
      k.bars(deck,name+" / registered layer contacts","paging-contacts/"+name,contacts,"brass");
      for(const z of [-(depth/2-.17),depth/2-.17]){
        const supportHeight=.49-Math.sin(.2)*z;
        k.cylinder(root,name+" / standoff",x,.65+supportHeight/2,z*Math.cos(.2),.11,supportHeight,"satin",20);
      }
    }
    rack(pageX,4,width,"Logical bank");rack(frameX[0]!,8,width,"Physical bank 0–7");rack(frameX[1]!,8,width,"Physical bank 8–15");
    const channel=group(deck,"Recessed wiring channel",-.78,-.02,0);
    k.box(channel,"Graphite channel insert",0,0,0,1.50,.10,3.96,.055,"chassis");
    const slots:Bar[]=[];
    for(let i=0;i<13;i++)slots.push([0,.056,(i-6)*.276,1.25,.009,.019]);
    k.bars(channel,"Channel graduation grooves","paging-trough-lines",slots,"satin");
    function tile(side:"page"|"frame",i:number){
      const logical=side==="page",x=logical?pageX:frameX[Math.floor(i/8)]!;
      const z=logical?(i-1.5)*pitch:((i%8)-3.5)*pitch;
      const label=(logical?"逻辑页 ":"物理页框 ")+i;
      const object=pick(side+"-"+i,label,"",group(liftDeck,label,x,0,z));
      object.userData.byteOrigin=byteOrigin;object.userData.byteSpan=byteSpan;
      const lid=k.box(object,"Beveled address plate",0,.091,0,width,.173,pitch-.018,.033,logical?"lavender":"enamel");
      const tracks:Bar[]=[[0,.182,.150,byteSpan,.012,.012]];
      for(let tick=0;tick<=8;tick++)tracks.push([byteOrigin+byteSpan*tick/8,.182,.136,.012,.012,tick%4===0?.081:.033]);
      k.bars(object,"Byte datum / equal linear scale","paging-byte-scale",tracks,"satin");
      const number=k.bars(object,"Permanent numeral "+i,"paging-number/"+i,digitBars(String(i),0,0,0,.286),"ink");
      number.position.set(.412,.182,-.043);numerals.push(number);
      return {object,lid,number};
    }
    const pages=Array.from({length:4},(_,i)=>tile("page",i)),frames=Array.from({length:16},(_,i)=>tile("frame",i));
    const wireGroup=group(liftDeck,"Page-table patch cords");
    const wires:{mesh:Mesh<BufferGeometry,MeshStandardMaterial>;normal:BufferGeometry;lit:BufferGeometry}[]=[];
    let mapKey="";
    function wireTable(table:number[]){
      wireGroup.clear();wires.length=0;
      table.forEach((f,i)=>{
        const p=pages[i],target=frames[f];if(!p||!target)return;
        const outside=f>=8;
        const a=new Vector3(pageX+width/2,.105,p.object.position.z);
        const b=new Vector3(target.object.position.x+(outside?1:-1)*width/2,.105,target.object.position.z);
        const arch=[.07,.15,.37,.035][i]!;
        const curve=outside
          ? new CatmullRomCurve3([a,new Vector3(-1.35,.19,a.z),new Vector3(-.88,.22,-2.04-i*.035),
            new Vector3(3.54,.22,-2.04-i*.035),new Vector3(3.60,.20,b.z),b],false,"catmullrom",.055)
          : new CubicBezierCurve3(a,new Vector3(a.x+.63,.105+arch,a.z),new Vector3(b.x-.67,.105+arch,b.z),b);
        const form=(r:number)=>k.geom("paging-cord/"+i+"/"+f+"/"+r,()=>new TubeGeometry(curve,outside?64:32,r,8,false));
        const normal=form(.029),wire=k.mesh(wireGroup,"Page "+i+" → frame "+f,normal,"satin");
        wire.userData={partId:"page-"+i,sourcePage:i,destinationFrame:f};wires.push({mesh:wire,normal,lit:form(.048)});
        for(const point of [a,b]){
          const port=k.cylinder(wireGroup,"Patch socket",point.x,point.y,point.z,.062,.070,"brass",16);
          port.rotation.z=Math.PI/2;port.userData.partId="page-"+i;
        }
      });
    }
    const offsetMarker=(id:OffsetDatum["id"])=>{
      const tip=group(liftDeck,id+" / byte cursor");
      k.box(tip,"Exact byte hairline",0,.184,.004,.012,.020,.329,.003,"copper");
      k.box(tip,"Cursor sight post",0,.217,-.139,.028,.073,.048,.008,"brass");
      tip.visible=false;const datum={id,tip,text:""};datums.push(datum);return datum;
    };
    const logicalMark=offsetMarker("logical"),physicalMark=offsetMarker("physical");
    function mark(datum:OffsetDatum,cell:typeof pages[number]|undefined,value:number,size:number){
      datum.tip.visible=!!cell;
      if(!cell)return;
      const x=byteOrigin+byteSpan*value/size;
      cell.object.add(datum.tip);datum.tip.position.set(x,0,0);
      datum.tip.userData={byteOffset:value,byteSpan,byteOrigin,partId:cell.object.userData.partId};
      datum.text=value+" B";
    }
    update=state=>{
      if(state.topic!=="address-homework")return;
      const table=Array.isArray(state.pageTable)?state.pageTable:[],signature=table.join("/");
      if(mapKey!==signature){wireTable(table);mapKey=signature;}
      const address=state.mode==="paging"?state.paging:null;
      const showPage=!!address&&state.step>=2,showFrame=!!address&&state.step>=3;
      bankLabels[0]!.text=showPage?"逻辑页 "+address.page:"逻辑页";
      bankLabels[1]!.text=showFrame?"物理页框 "+address.frame:"物理页框";
      for(const [i,p] of pages.entries()){
        const active=showPage&&address.page===i;
        p.lid.material=k.finish(active?"pagingSource":"lavender");p.number.material=k.finish(active?"ceramic":"ink");
        const part=parts.get("page-"+i)!;
        part.detail=active?"页内偏移 "+address.offset+" B":state.step>=1?"每页 "+state.pageSize+" B":"逻辑地址空间";
        p.object.userData.detail=part.detail;
      }
      for(const [i,p] of frames.entries()){
        const active=showFrame&&address.frame===i;
        p.lid.material=k.finish(active?"jade":table.includes(i)?"alloy":"enamel");
        const part=parts.get("frame-"+i)!;
        part.detail=active?"页内偏移 "+address.offset+" B"+(state.step===4&&state.result!==null?" · 物理地址 "+state.result+" B":"")
          :state.step>=1?"每框 "+state.pageSize+" B":"物理地址空间";
        p.object.userData.detail=part.detail;
      }
      for(const {mesh,lit,normal} of wires){
        const active=showFrame&&mesh.userData.sourcePage===address.page;
        mesh.material=k.finish(active?"pagingRoute":"satin");mesh.geometry=active?lit:normal;mesh.userData.active=active;
      }
      mark(logicalMark,showPage?pages[address.page]:undefined,address?.offset??0,state.pageSize);
      mark(physicalMark,showFrame?frames[address.frame]:undefined,address?.offset??0,state.pageSize);
    };
  }else if(initial.topic==="file-linked"){
    const chain=initial.chain;
    const left=-1.98,right=1.63,rowPitch=.43,span=.76,origin=-span/2;
    const bed=group(data,"Link table / removable memory reader",left,.21,-.28);
    bed.rotation.x=.14;lift(bed,.38);
    const table=pick("link-table","内存链接表","",group(bed,"In-memory table cassette"));
    k.box(table,"Machined reader frame",0,.018,0,2.76,.18,2.48,.082,"graphite");
    const seats:Bar[]=[];
    for(let i=0;i<5;i++)for(let j=-2;j<=2;j++)seats.push([j*.40,.123,(i-2)*rowPitch,.21,.038,.085]);
    k.bars(table,"Bare memory socket contacts","link-socket-contacts",seats,"brass");
    for(const x of [-1.31,1.31])k.box(table,"Table guide rail",x,.15,0,.088,.24,2.34,.029,"alloy");
    const cassette=group(table,"Resident table / complete removable assembly",0,.14,0);
    k.box(cassette,"One-piece table carrier",0,.044,0,2.49,.10,2.26,.045,"teal");
    const rows=chain.map((block,i)=>{
      const object=group(cassette,"Table entry "+block,0,.14,(i-2)*rowPitch);
      const next=chain[i+1],id="link-"+block,label="表项 "+block+" → "+(next??"EOF");
      pick(id,label,"内存中的链接表项",object);const part=parts.get(id)!;
      const lid=k.box(object,"Indexed ledger row",0,.035,0,2.31,.10,rowPitch-.031,.027,"alloy");
      const bars=[...digitBars(String(block),-.62,.092,0,.27),...digitBars(String(next??"EOF"),.55,.092,0,.27)];
      const numbers=k.bars(object,"Current and successor / "+block,"linked-row-"+i+"-"+block+"-"+next,bars,"ink");
      const sign=outline(.22,.03,.008);
      k.slab(object,"Pointer direction stroke","linked-row-direction",sign,.011,.002,"brass",-.015,.091,0);
      const arrow=new Shape();arrow.moveTo(-.049,-.052);arrow.lineTo(.053,0);arrow.lineTo(-.049,.052);arrow.closePath();
      k.slab(object,"Pointer direction arrow","linked-row-arrow",arrow,.012,.002,"brass",.100,.091,0);
      return {object,part,lid,numbers};
    });
    const probe=group(cassette,"In-memory scan pointer",-1.12,.24,0);
    k.box(probe,"Index shoe",0,0,0,.12,.085,.31,.025,"brass");
    k.box(probe,"Pointer glass",0,.055,0,.083,.038,.15,.012,"lime");
    const ramLabel:BankLabel={id:"link-table",text:"内存链接表",anchor:group(bed,"RAM label anchor",0,.39,0),halfWidth:1.30,halfDepth:1.14};bankLabels.push(ramLabel);

    const file=pick("logical-file","逻辑文件","",group(data,"Contiguous file address ruler",left,.14,1.51));
    k.box(file,"File zero-based ruler",0,.025,0,3.07,.13,.49,.044,"graphite");
    const logicalLids=chain.map((_,i)=>{
      const cell=group(file,"Logical block "+i,(i-2)*.576,.122,0);
      const lid=k.box(cell,"Contiguous logical interval",0,0,0,.563,.078,.38,.025,"alloy");
      const number=k.bars(cell,"Logical index "+i,"link-logical-index-"+i,digitBars(String(i),0,.047,.018,.185),"ink");
      return {lid,number};
    });
    const fileLabel:BankLabel={id:"logical-file",text:"逻辑文件",anchor:group(file,"File address reference",0,.17,0),halfWidth:1.47,halfDepth:.15};bankLabels.push(fileLabel);

    const drive=group(data,"Disk / cutaway block store",right,.16,-.08);lift(drive,.42);
    k.slab(drive,"Rounded drive enclosure","linked-drive-base",outline(3.54,3.42,.43),.20,.058,"navy");
    k.cylinder(drive,"Platter well",0,.23,0,1.61,.095,"graphite",80);
    k.cylinder(drive,"Satin storage platter",0,.305,0,1.52,.081,"satin",80);
    for(const radius of [.61,1.13,1.46])k.ring(drive,"Polished track witness",0,.352,0,radius,.016,"alloy");
    k.cylinder(drive,"Retaining hub",0,.388,0,.234,.13,"alloy");
    k.cylinder(drive,"Recessed spindle bolt",0,.461,0,.088,.018,"graphite",6);
    for(const x of [-1.52,1.52])for(const z of [-1.47,1.47])k.screw(drive,"Drive lid fastener",x,.265,z,.073);
    // Physical positions illustrate dispersion. They do not encode a sector
    // geometry or cause a disk read while the in-memory table is being traced.
    const sites=[[-.80,-.91],[.80,.77],[.59,-.86],[-.82,.61],[.99,-.02]];
    const blocks=chain.map((block,i)=>{
      const [x,z]=sites[i]!,object=pick("block-"+block,"物理块 "+block,"盘上数据块",group(drive,"Data block "+block,x,.383,z));
      k.box(object,"Lower locator shoulder",0,.023,0,.98,.11,.64,.051,"graphite");
      const lid=k.box(object,"512-byte block sample",0,.140,0,.94,.18,.60,.048,"enamel");
      const number=k.bars(object,"Permanent physical number "+block,"linked-data-number-"+block,digitBars(String(block),0,0,0,.267),"ink");
      number.position.set(.14,.235,-.065);numerals.push(number);
      const ruler:Bar[]=[[0,.237,.178,span,.012,.013]];
      for(let tick=0;tick<=8;tick++)ruler.push([origin+span*tick/8,.239,.173,.010,.014,tick%4===0?.09:.048]);
      k.bars(object,"512-byte linear datum","linked-byte-scale",ruler,"satin");
      object.userData.byteOrigin=origin;object.userData.byteSpan=span;
      return {object,lid,block};
    });
    const driveLabel:BankLabel={id:"disk-blocks",text:"盘上数据块",anchor:group(drive,"Disk block reference",0,.59,0),halfWidth:1.55,halfDepth:1.49};bankLabels.push(driveLabel);
    const byteTip=group(drive,"Read byte / precise cursor");
    k.box(byteTip,"Byte index hairline",0,.245,.045,.014,.024,.34,.004,"copper");
    k.box(byteTip,"Byte sight",0,.265,-.101,.037,.055,.065,.009,"brass");byteTip.visible=false;
    const mark:OffsetDatum={id:"block",tip:byteTip,text:""};datums.push(mark);
    update=state=>{
      if(state.topic!=="file-linked")return;
      const resident=state.tableResident||state.traceIndex>=0;
      cassette.visible=resident;cassette.position.y=.14;
      ramLabel.text=!resident?"链接表待载入内存":state.traceIndex<0?"内存链接表":"表内当前块"+state.currentPhysical;
      parts.get("link-table")!.detail=resident?"整张表已在内存":"整表尚未载入";
      probe.visible=state.traceIndex>=0;probe.position.z=(state.traceIndex-2)*rowPitch;
      rows.forEach(({part,lid,numbers},i)=>{
        if(resident)parts.set(part.id,part);else parts.delete(part.id);
        const here=state.traceIndex===i;lid.material=k.finish(here?"pagingSource":"alloy");numbers.material=k.finish(here?"ceramic":"ink");
        part.detail=here?"当前在内存查表":"内存中的链接表项";
      });
      logicalLids.forEach(({lid,number},i)=>{const here=i===state.targetLogical;lid.material=k.finish(here?"pagingSource":"alloy");number.material=k.finish(here?"ceramic":"ink");});
      fileLabel.text="逻辑块 "+state.targetLogical;parts.get("logical-file")!.detail="文件偏移 "+state.offset+" B · 每块 "+state.blockSize+" B";
      let read:typeof blocks[number]|undefined;
      for(const item of blocks){
        const actual=state.targetRead&&item.block===state.currentPhysical;
        item.lid.material=k.finish(actual?"jade":"enamel");
        item.object.userData.dataRead=actual;
        parts.get("block-"+item.block)!.detail=actual?"已读目标块 · 偏移 "+state.byteInBlock+" B":"盘上数据块 · "+state.blockSize+" B";
        if(actual)read=item;
      }
      driveLabel.text=read?"已读物理块 "+read.block:"盘上数据块";byteTip.visible=!!read;
      if(read){read.object.add(byteTip);byteTip.position.set(origin+span*state.byteInBlock/state.blockSize,0,0);
        byteTip.userData.partId="block-"+read.block;mark.text=state.byteInBlock+" B";}
    };
    transition=(a,b)=>{
      if(a.topic!=="file-linked"||b.topic!=="file-linked"||a.offset!==b.offset||a.tableResident!==b.tableResident)return;
      if(b.traceIndex===a.traceIndex+1&&b.traceIndex>=0&&!b.targetRead){
        if(a.traceIndex<0&&!b.tableResident)return t=>{cassette.position.y=.14+.30*(1-t);};
        if(a.traceIndex>=0)return t=>{probe.position.z=(a.traceIndex-2+t)*rowPitch;};
      }
      if(!a.targetRead&&b.targetRead&&a.traceIndex===b.traceIndex)return t=>{byteTip.position.y=.14*(1-t);};
    };
  }else if(initial.topic==="storage-hierarchy"){
    const positions:Record<StorageLevel,number>={register:-2.79,cache:-1.48,memory:.30,disk:2.55};
    const names:Record<StorageLevel,string>={register:"寄存器",cache:"Cache",memory:"主存",disk:"外存"};
    const levels:StorageLevel[]=["register","cache","memory","disk"];
    const deck=group(data,"Storage hierarchy / removable cutaway modules",0,.06,0);lift(deck,.45);
    k.box(data,"Stationary alignment backplane",0,.027,0,7.12,.12,2.22,.072,"navy");
    const cpu=group(deck,"Common CPU package / register and cache",-2.14,.11,-.19);
    k.slab(cpu,"Chamfered CPU substrate","hier-cpu",outline(2.77,1.68,.15),.125,.032,"teal");
    const pins:Bar[]=[];
    for(let i=-8;i<=8;i++)for(const s of [-1,1])pins.push([i*.147,.085,s*.83,.058,.071,.28]);
    k.bars(cpu,"Plated package leads","hier-pins",pins,"brass");
    const lid=outline(2.64,1.52,.12);
    for(const x of [-.65,.66])slotHole(lid,x,.10,1.045,.90);
    k.slab(cpu,"Two-window CPU inspection cover","hier-cover",lid,.16,.024,"alloy",0,.16,0);
    for(const x of [-1.14,1.14])k.screw(cpu,"Cover screw",x,.348,-.56,.05);
    k.bars(cpu,"CPU designation","hier-cpu-mark",digitBars("CPU",0,.352,.54,.15),"ink");
    const modules={} as Record<StorageLevel,Group>;
    const copies={} as Record<StorageLevel,Group>;
    const headings={} as Record<StorageLevel,BankLabel>;
    const mark=new Shape();mark.moveTo(-.14,-.16);mark.lineTo(-.005,-.16);
    mark.bezierCurveTo(.21,-.16,.21,.16,-.005,.16);mark.lineTo(-.14,.16);mark.closePath();
    const counter=new Path();counter.moveTo(-.077,-.103);counter.lineTo(-.018,-.103);
    counter.bezierCurveTo(.12,-.103,.12,.103,-.018,.103);counter.lineTo(-.077,.103);counter.closePath();mark.holes.push(counter);
    for(const id of levels){
      const x=positions[id],module=pick(id,names[id],"",group(deck,id+" / resident data station",x,.11,0));modules[id]=module;
      k.cylinder(module,"D sample socket",0,.106,.70,.264,.115,"graphite",28);
      k.ring(module,"Sample contact ring",0,.169,.70,.213,.018,"brass");
      const puck=group(module,"Data D / "+id,0,.171,.70);puck.userData.copyLevel=id;copies[id]=puck;
      k.cylinder(puck,"Data token rim",0,.045,0,.208,.091,"jade",28);
      k.cylinder(puck,"Data token face",0,.096,0,.185,.025,"navy",28);
      k.slab(puck,"Raised letter D","hier-d-glyph",mark,.013,.002,"ceramic",0,.111,0);
      const heading={id:"level-"+id,text:names[id],anchor:group(module,"Level label reference",0,id==="memory"?1.11:.63,-.11),
        halfWidth:id==="register"||id==="cache"?.58:.74,halfDepth:.53};
      headings[id]=heading;bankLabels.push(heading);
    }
    const reg=modules.register,cache=modules.cache;
    k.box(reg,"Exposed register well",0,.226,-.29,1.06,.176,.89,.044,"graphite");
    k.box(reg,"Register die",0,.338,-.29,.94,.13,.76,.035,"navy");
    const gates:Bar[]=[];
    for(let j=0;j<3;j++)for(let i=0;i<4;i++)gates.push([-.337+i*.222,.421,-.53+j*.232,.133,.034,.10]);
    k.bars(reg,"Register lane metallization","hier-register-lanes",gates,"brass");
    k.box(cache,"Exposed cache array",0,.312,-.29,1.04,.20,.87,.045,"graphite");
    const cells:Bar[]=[];for(let j=0;j<4;j++)for(let i=0;i<5;i++)cells.push([-.373+i*.186,.435,-.557+j*.176,.14,.038,.125]);
    k.bars(cache,"Cache array banks","hier-cache-cells",cells,"violet");
    const memory=modules.memory;
    k.box(memory,"DIMM edge socket",0,.106,-.16,1.79,.20,.34,.055,"graphite");
    const pcb=new Shape();pcb.moveTo(-.78,-.36);pcb.lineTo(-.15,-.36);pcb.lineTo(-.15,-.285);pcb.lineTo(-.07,-.285);
    pcb.lineTo(-.07,-.36);pcb.lineTo(.78,-.36);pcb.lineTo(.78,.30);pcb.lineTo(.72,.36);pcb.lineTo(-.72,.36);pcb.lineTo(-.78,.30);pcb.closePath();
    const dimm=k.slab(memory,"Keyed main memory board","hier-dimm",pcb,.052,.010,"teal",0,.566,-.22);dimm.rotation.x=Math.PI/2;
    const fingers:Bar[]=[];for(let i=0;i<20;i++){const x=-.70+i*.074;if(Math.abs(x+.11)>.056)fingers.push([x,.275,-.154,.041,.14,.018]);}
    k.bars(memory,"Edge connector fingers","hier-dimm-fingers",fingers,"brass");
    for(const x of [-.50,0,.50])k.box(memory,"Memory package",x,.614,-.140,.353,.314,.10,.031,"graphite");
    for(const x of [-.83,.83])k.box(memory,"Socket retention latch",x,.235,-.16,.11,.28,.34,.029,"enamel");
    const drive=modules.disk;
    k.slab(drive,"Drive casting","hier-drive",outline(1.69,1.45,.19),.20,.044,"chassis",0,.055,-.19);
    k.cylinder(drive,"Magnetic disk",-.11,.303,-.25,.568,.093,"alloy",64);
    for(const r of [.32,.478])k.ring(drive,"Recording surface line",-.11,.354,-.25,r,.012,"satin");
    k.cylinder(drive,"Spindle clamp",-.11,.373,-.25,.135,.060,"satin");
    const actuator=group(drive,"Parked actuator",.52,.409,-.50);actuator.rotation.y=-2.46;
    k.box(actuator,"Head arm",.32,0,0,.74,.073,.112,.031,"brass");k.cylinder(actuator,"Arm bearing",0,.005,0,.109,.076,"satin");
    k.box(actuator,"Transducer",.668,-.023,0,.108,.056,.083,.012,"graphite");
    for(const x of [-.695,.695])k.screw(drive,"Drive mount",x,.304,.337,.045);
    // Only the route for this preset is eligible for illumination. The light
    // traveling along a rail is an activity signal; it is not another copy D.
    const edges:{src:StorageLevel;dst:StorageLevel;group:Group;line:Mesh<BufferGeometry,MeshStandardMaterial>}[]=[];
    const direction=new Shape();direction.moveTo(-.14,0);direction.lineTo(.075,-.082);direction.lineTo(.075,.082);direction.closePath();
    for(let i=3;i>0;i--){
      const src=levels[i]!,dst=levels[i-1]!,x=(positions[src]+positions[dst])/2,len=positions[src]-positions[dst]-.11;
      const link=group(deck,"Copy edge "+src+" → "+dst,x,.083,1.02);link.userData={src,dst,active:false};
      const line=k.box(link,"Data path",0,0,0,len,.076,.098,.025,"satin");
      k.slab(link,"Direction toward CPU","hier-arrow",direction,.018,.002,"brass",0,.043,0);
      edges.push({src,dst,group:link,line});
    }
    const pulse=k.box(deck,"Finite copy activity light",0,.148,1.02,.19,.044,.117,.015,"lime");pulse.visible=false;
    update=state=>{
      if(state.topic!=="storage-hierarchy")return;
      pulse.visible=false;
      for(const id of levels){
        const present=state.residentLevels.includes(id);copies[id].visible=present;copies[id].position.y=.171;
        modules[id].userData={...modules[id].userData,hasD:present,courseSelected:id===state.selectedLevel};
        parts.get(id)!.detail=(present?"已有数据 D":"暂无数据 D")+(id==="register"&&state.cpuReady?" · CPU 已取得 D":"");
        headings[id].text=names[id]+(present?" · D":"");
      }
      for(const edge of edges){
        const i=state.route.indexOf(edge.src),inRoute=i>=0&&state.route[i+1]===edge.dst;
        const current=inRoute&&state.step===i+1;
        edge.group.visible=inRoute;edge.group.userData.active=current;edge.line.material=k.finish(current?"pagingRoute":"satin");
      }
    };
    transition=(a,b)=>{
      if(a.topic!=="storage-hierarchy"||b.topic!=="storage-hierarchy"||a.mode!==b.mode||b.step!==a.step+1)return;
      const src=b.route[b.step-1],dst=b.route[b.step];
      if(!src||!dst||!a.residentLevels.includes(src)||a.residentLevels.includes(dst)||!b.residentLevels.includes(dst))return;
      return t=>{
        pulse.visible=t<1;pulse.position.x=positions[src]+(positions[dst]-positions[src])*t;
        copies[dst].position.y=.171+.17*Math.sin(Math.PI*t);
      };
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
  return { root, parts, units, datums, numerals, bankLabels, update, signal,transition,
    setExplode(amount:number){for(const item of lifted)item.object.position.y=item.base+item.lift*amount;},
    dispose(){if(signal)signal.material.dispose();k.dispose();root.clear();},
  };
}
export type CourseModel = ReturnType<typeof buildCourseAsset>;
