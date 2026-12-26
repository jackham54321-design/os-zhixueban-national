import {
  BoxGeometry, BufferGeometry, CylinderGeometry, ExtrudeGeometry, Float32BufferAttribute,
  Group, Mesh, MeshBasicMaterial, MeshStandardMaterial, Shape, SphereGeometry, Vector3, type Material,
} from "three";
import {RoundedBoxGeometry} from "three/addons/geometries/RoundedBoxGeometry.js";
import {mergeGeometries} from "three/addons/utils/BufferGeometryUtils.js";
import {bridgeAssetKey,type BridgeAssetState,type BridgeDirection,type CourseAssetState} from "../courseAssetBridge";
import type {BenchPart,BridgeInstrument,CourseModel} from "./courseAssetModels";

const deckY=.88,edgeX=2.68,outerX=3.23,firstSlot=-1.90,spacing=.95,fullStride=.52;
const vec=(x:number,y:number,z:number)=>new Vector3(x,y,z),up=vec(0,1,0);
const directionName={SN:"南→北",NS:"北→南"} as const;
const mtl={
  woodA:["#a97e51",.05,.67],woodB:["#b48b61",.04,.68],woodC:["#9d754f",.05,.66],grain:["#896848",.06,.73],
  beam:["#8a633f",.07,.63],end:["#aa8760",.06,.66],darkWood:["#73563f",.06,.61],metal:["#526067",.64,.41],
  zinc:["#9ca8a7",.72,.34],stone:["#8e9790",.09,.85],cap:["#b8b9aa",.09,.73],sand:["#a79a7c",.00,.90],
  water:["#698d91",.22,.37],ripple:["#97aaa7",.16,.45],navy:["#233c5a",.02,.70],charcoal:["#414243",.02,.73],
  blue:["#1769bb",.015,.60],sky:["#528dbe",.02,.60],orange:["#c56b29",.02,.61],rust:["#a34f25",.02,.62],
  skinA:["#c58b67",.02,.60],skinB:["#97684e",.02,.66],skinC:["#d9a781",.02,.60],
  hair:["#433830",.01,.79],pack:["#48534e",.03,.71],cotton:["#dbd5b9",.01,.77],sole:["#3b4142",.04,.71],boot:["#685544",.08,.61],
} as const;
type Finish=keyof typeof mtl;
type Point=[number,number];
type Section=[number,number,number,number];
const marks:Record<string,Point[][]>={
  南:[[[.05,.16],[.95,.16]],[[.50,.03],[.50,.31]],[[.14,.32],[.14,.97]],
    [[.14,.32],[.87,.32],[.87,.91],[.79,.96]],[[.33,.40],[.40,.54]],[[.68,.40],[.60,.54]],[[.28,.57],[.74,.57]],[[.29,.72],[.73,.72]],[[.51,.56],[.51,.90]]],
  北:[[[.37,.08],[.37,.93]],[[.08,.36],[.37,.36]],[[.06,.87],[.37,.73]],
    [[.60,.08],[.60,.83],[.65,.91],[.90,.91],[.95,.79]],[[.91,.26],[.61,.51]]],
};
const segments:Record<string,number[]>={"0":[0,1,2,3,4,5],"1":[1,2],"2":[0,1,6,4,3],"3":[0,1,6,2,3],"4":[5,6,1,2],
  "5":[0,5,6,2,3],"6":[0,5,6,4,2,3],"7":[0,1,2],"8":[0,1,2,3,4,5,6],"9":[0,1,2,3,5,6]};
const strokes:Point[][]=[[[.14,.06],[.84,.06]],[[.90,.11],[.90,.47]],[[.90,.56],[.90,.91]],
  [[.14,.96],[.84,.96]],[[.09,.56],[.09,.91]],[[.09,.11],[.09,.47]],[[.14,.51],[.84,.51]]];
function group(p:Group,name:string,x=0,y=0,z=0){const g=new Group();g.name=name;g.position.set(x,y,z);p.add(g);return g;}
function polygon(points:Point[]){const s=new Shape();points.forEach(([x,z],i)=>i?s.lineTo(x,-z):s.moveTo(x,-z));s.closePath();return s;}
class Yard{
  forms=new Map<string,BufferGeometry>();coats=new Map<string,Material>();
  form(id:string,make:()=>BufferGeometry){if(!this.forms.has(id))this.forms.set(id,make());return this.forms.get(id)!;}
  finish(id:Finish){if(!this.coats.has(id)){const [color,metalness,roughness]=mtl[id],m=new MeshStandardMaterial({color,metalness,roughness});m.name=id;this.coats.set(id,m);}return this.coats.get(id)!;}
  ink(n:string,c:string){const m=new MeshBasicMaterial({color:c,toneMapped:false});m.name=n;this.coats.set(n,m);return m;}
  mesh(p:Group,n:string,g:BufferGeometry,f:Finish|Material,x=0,y=0,z=0){
    const m=new Mesh(g,typeof f==="string"?this.finish(f):f);m.name=n;m.position.set(x,y,z);m.castShadow=true;m.receiveShadow=true;p.add(m);return m;
  }
  box(p:Group,n:string,x:number,y:number,z:number,w:number,h:number,d:number,f:Finish|Material,r=.014){
    const b=Math.min(r,w*.43,h*.43,d*.43);return this.mesh(p,n,this.form(["b",w,h,d,b].join("/"),()=>b?new RoundedBoxGeometry(w,h,d,1,b):new BoxGeometry(w,h,d)),f,x,y,z);
  }
  post(p:Group,n:string,x:number,y:number,z:number,top:number,bottom:number,h:number,f:Finish,s=12){
    return this.mesh(p,n,this.form(["c",top,bottom,h,s].join("/"),()=>new CylinderGeometry(top,bottom,h,s)),f,x,y,z);
  }
  oval(p:Group,n:string,x:number,y:number,z:number,rx:number,ry:number,rz:number,f:Finish){
    const m=this.mesh(p,n,this.form("ellipsoid",()=>new SphereGeometry(1,16,12)),f,x,y,z);m.scale.set(rx,ry,rz);return m;
  }
  slab(p:Group,n:string,id:string,shape:Shape,h:number,b:number,f:Finish,x=0,y=0,z=0){
    return this.mesh(p,n,this.form(id,()=>new ExtrudeGeometry(shape,{depth:h,bevelEnabled:b>0,bevelSize:b,bevelThickness:b,bevelSegments:2,curveSegments:6}).rotateX(-Math.PI/2)),f,x,y,z);
  }
  bar(p:Group,n:string,a:Vector3,b:Vector3,w:number,d:number,f:Finish){
    const axis=b.clone().sub(a),length=axis.length(),m=this.box(p,n,0,0,0,w,length,d,f,.009);
    m.position.lerpVectors(a,b,.5);m.quaternion.setFromUnitVectors(up,axis.normalize());return m;
  }
  lines(p:Group,n:string,key:string,lines:Point[][],width:number,y:number,f:Finish){
    const g=this.form(key,()=>{const pts:number[]=[],idx:number[]=[];
      for(const line of lines)for(let i=1;i<line.length;i++){const a=line[i-1]!,b=line[i]!,dx=b[0]-a[0],dz=b[1]-a[1],len=Math.hypot(dx,dz);if(!len)continue;
        const sx=-dz/len*width/2,sz=dx/len*width/2,j=pts.length/3;
        pts.push(a[0]-sx,y,a[1]-sz,b[0]-sx,y,b[1]-sz,b[0]+sx,y,b[1]+sz,a[0]+sx,y,a[1]+sz);idx.push(j,j+2,j+1,j,j+3,j+2);}
      const out=new BufferGeometry();out.setAttribute("position",new Float32BufferAttribute(pts,3));out.setIndex(idx);out.computeVertexNormals();return out;});
    return this.mesh(p,n,g,f);
  }
  glyph(p:Group,ch:string,x:number,y:number,z:number,height:number,f:Material){
    const lines=marks[ch]??segments[ch]!.map(i=>strokes[i]!);
    const g=this.form("glyph/"+ch,()=>{const parts:BufferGeometry[]=[];
      for(const line of lines)for(let i=1;i<line.length;i++){const [a,b]=line[i-1]!,[c,d]=line[i]!,dx=c-a,dz=d-b;
        parts.push(new BoxGeometry(Math.hypot(dx,dz)+.05,.026,.068).rotateY(-Math.atan2(dz,dx)).translate((a+c)/2-.5,0,(b+d)/2-.5));}
      const out=mergeGeometries(parts);parts.forEach(v=>v.dispose());return out;});
    const m=this.mesh(p,"Raised mark "+ch,g,f,x,y,z);m.scale.setScalar(height);m.castShadow=false;return m;
  }
  body(p:Group,n:string,key:string,rows:Section[],f:Finish){
    const g=this.form("body/"+key,()=>{const pts:number[]=[],idx:number[]=[],sides=20;
      for(const [i,[y,cx,rx,rz]] of rows.entries())for(let j=0;j<sides;j++){
        const a=j*2*Math.PI/sides;pts.push(cx+rx*Math.cos(a),y,rz*Math.sin(a));
        if(i){const b=(i-1)*sides+j,c=(i-1)*sides+(j+1)%sides;idx.push(b,b+sides,c,c,b+sides,c+sides);}
      }
      for(let j=1;j<sides-1;j++){idx.push(0,j,j+1);const b=(rows.length-1)*sides;idx.push(b,b+j+1,b+j);}
      const out=new BufferGeometry();out.setAttribute("position",new Float32BufferAttribute(pts,3));out.setIndex(idx);out.computeVertexNormals();return out;});
    return this.mesh(p,n,g,f);
  }
  dispose(){this.forms.forEach(g=>g.dispose());this.coats.forEach(m=>m.dispose());}
}
function slot(d:BridgeDirection,count:number,index:number){return (d==="SN"?1:-1)*(firstSlot+(count-1-index)*spacing);}
type Change={kind:"enter"|"exit";direction:BridgeDirection;walker:number};
function change(a:BridgeAssetState,b:BridgeAssetState):Change|undefined{
  if(a.mode!==b.mode||a.limit!==b.limit)return;
  const d=b.owner??a.owner;if(!d||a.owner&&b.owner&&a.owner!==b.owner)return;
  const old=a.inside[d],next=b.inside[d];
  if(b.seq===a.seq+1&&next.length===old.length+1&&next.at(-1)===b.seq&&old.every((id,i)=>next[i]===id))return {kind:"enter",direction:d,walker:b.seq};
  if(b.seq===a.seq&&old.length===next.length+1&&next.every((id,i)=>old[i+1]===id))return {kind:"exit",direction:d,walker:old[0]!};
}
type Leg={side:number;upper:Mesh;lower:Mesh;knee:Mesh;foot:Group};
type Arm={side:number;joint:Group};
type Walker={id:number;d:BridgeDirection;root:Group;body:Group;anchor:Group;legs:Leg[];arms:Arm[]};
function makeWalker(k:Yard,p:Group,id:number,d:BridgeDirection,mark:Material):Walker{
  const root=group(p,"Pedestrian "+id+" / "+d);root.userData={walker:id,direction:d,partId:"walker-"+id};
  root.rotation.y=d==="SN"?0:Math.PI;
  const fabric:Finish=d==="SN"?"blue":"orange",trim:Finish=d==="SN"?"sky":"rust",trousers:Finish=d==="SN"?"navy":"charcoal";
  const skin:Finish=(["skinA","skinB","skinC"] as const)[(id-1)%3]!,body=group(root,"Torso and head");
  k.body(body,"Tailored walking jacket","jacket",[[.477,-.006,.093,.125],[.502,-.004,.111,.145],[.626,-.004,.105,.142],
    [.727,.002,.113,.166],[.798,.006,.11,.174],[.831,.010,.086,.125],[.846,.012,.070,.084]],fabric);
  k.body(body,"Jacket lower binding","hem",[[.475,-.005,.092,.126],[.492,-.005,.105,.141],[.504,-.003,.108,.143]],trim);
  k.oval(body,"Neck",.013,.852,0,.054,.061,.052,skin);
  k.oval(body,"Head",.022,.939,0,.092,.112,.082,skin);k.oval(body,"Nose",.105,.937,0,.021,.022,.020,skin);
  for(const s of [-1,1]){k.oval(body,"Ear",.010,.933,s*.080,.023,.025,.012,skin);
    k.oval(body,"Eye",.094,.957,s*.046,.005,.006,.005,"hair");}
  const hair=k.mesh(body,"Hair crown",k.form("hair-cap",()=>new SphereGeometry(1,18,9,0,Math.PI*2,0,1.73)),id%3===0?"charcoal":"hair",.012,.960,0);hair.scale.set(.096,.097,.085);
  k.body(body,"Jacket collar","collar",[[.812,.006,.084,.087],[.846,.004,.078,.073]],trim);
  k.bar(body,"Zipper",vec(.100,.526,0),vec(.104,.802,0),.009,.009,"zinc");
  const bag=k.box(body,"Small walking pack",-.113,.684,0,.106,.218,.216,"pack",.034);bag.rotation.z=.034;
  for(const s of [-1,1]){
    k.bar(body,"Woven shoulder strap",vec(-.061,.785,s*.106),vec(.082,.619,s*.105),.023,.018,"pack");
    const bib=group(body,"Sewn pedestrian number",.010,.69,s*.150);bib.rotation.x=s>0?Math.PI/2:-Math.PI/2;
    if(s<0)bib.rotation.y=Math.PI;
    k.box(bib,"Number fabric",0,0,0,.128,.005,.077,"cotton",.003);
    const text=String(id),h=Math.min(.052,.108/(text.length*1.12));
    [...text].forEach((ch,i)=>k.glyph(bib,ch,(i-(text.length-1)/2)*h*1.12,.003,0,h,mark));
  }
  const arms:Arm[]=[],legs:Leg[]=[];
  for(const side of [-1,1]){
    const joint=group(body,"Shoulder "+side,.014,.788,side*.154);
    k.oval(joint,"Sleeve cap",.002,-.018,side*.004,.058,.068,.052,fabric);
    const sleeve=k.post(joint,"Upper sleeve",-.008,-.091,side*.009,.049,.041,.162,fabric,14);sleeve.rotation.z=-.09;
    const elbow=group(joint,"Bent elbow",-.016,-.165,side*.010);elbow.rotation.z=.28;
    k.post(elbow,"Lower sleeve",0,-.072,0,.042,.032,.145,trim,14);k.oval(elbow,"Hand",.003,-.169,0,.029,.049,.028,skin);
    arms.push({side,joint});
    const upper=k.post(root,"Trouser thigh",0,0,0,.051,.067,1,trousers,14);
    const lower=k.post(root,"Trouser lower leg",0,0,0,.036,.048,1,trousers,14);
    const knee=k.oval(root,"Knee",0,0,0,.050,.055,.051,trousers);
    const foot=group(root,"Foot "+side);
    k.box(foot,"Sole",.025,.015,0,.165,.030,.079,"sole",.010);
    k.box(foot,"Walking shoe",.021,.044,0,.153,.044,.073,"boot",.017);
    k.oval(foot,"Shoe upper",-.012,.061,0,.048,.028,.036,"boot");
    legs.push({side,upper,lower,knee,foot});
  }
  return {id,d,root,body,arms,legs,anchor:group(body,"Walking annotation anchor",.012,1.067,0)};
}
function standingPose(w:Walker,distance:number,weight:number){
  const thigh=.231,shin=.230,reach=thigh+shin-.0005;
  let top=.520+weight*(.489+.009*Math.sin(distance/fullStride*2*Math.PI)**2-.520);
  for(const leg of w.legs){
    const phase=(distance/fullStride+(leg.side>0?.5:0))%1,swing=Math.max(0,(phase-.55)/.45);
    const footX=(1-weight)*leg.side*.034+weight*fullStride*(.275-phase+swing*swing*(3-2*swing));
    const footY=weight*.077*Math.sin(Math.PI*swing)**1.4,z=leg.side*.068;
    leg.foot.position.set(footX,footY,z);
    top=Math.min(top,.065+footY+Math.sqrt(reach*reach-(footX-.017)**2));
  }
  w.body.position.y=top-.494;
  const hip=vec(0,top,0),ankle=new Vector3(),mid=new Vector3(),normal=new Vector3();
  const place=(mesh:Mesh,a:Vector3,b:Vector3)=>{normal.subVectors(b,a);const len=normal.length();mesh.position.lerpVectors(a,b,.5);mesh.scale.y=len;mesh.quaternion.setFromUnitVectors(up,normal.normalize());};
  for(const leg of w.legs){
    const {x,y,z}=leg.foot.position;hip.z=z;ankle.set(x-.017,.065+y,z);
    const dx=ankle.x-hip.x,dy=ankle.y-hip.y,len=Math.hypot(dx,dy);
    const along=(thigh*thigh-shin*shin+len*len)/(2*len),out=Math.sqrt(Math.max(0,thigh*thigh-along*along));
    mid.set(hip.x+dx*along/len-dy*out/len,hip.y+dy*along/len+dx*out/len,z);
    place(leg.upper,hip,mid);place(leg.lower,mid,ankle);leg.knee.position.copy(mid);
  }
  for(const arm of w.arms)arm.joint.rotation.z=-.055+arm.side*.49*weight*Math.cos(distance/fullStride*2*Math.PI);
}

export function buildBridge(initial:BridgeAssetState):CourseModel{
  const k=new Yard(),root=new Group();root.name="Single-lane pedestrian footbridge";
  root.userData={lesson:"bridge",representation:"Semaphore admission and departure, one pedestrian per accepted course operation"};
  const parts=new Map<string,BenchPart>(),labels:CourseModel["bankLabels"]=[];
  const part=(id:string,label:string,detail:string,g:Group)=>{g.userData.partId=id;parts.set(id,{id,label,detail,object:g});return g;};
  const letter=k.ink("Inlaid bank designation","#f8f1cf"),bibInk=k.ink("Pedestrian bib numerals","#253747");
  const blue=k.ink("South to north","#2d86e9"),orange=k.ink("North to south","#e18136");
  const river=group(root,"01 / shallow stream and bank cutaways");
  k.slab(river,"Quiet stream surface","stream",polygon([[-2.92,-1.02],[-1.98,-1.17],[-.72,-1.095],[.87,-1.18],[2.89,-1.04],
    [2.91,1.03],[1.36,1.16],[.28,1.08],[-1.26,1.15],[-2.91,1.04]]),.027,.009,"water",0,.021);
  const ripples:Point[][]=[];for(let i=0;i<9;i++){
    const x=-2.22+i*.53,z=(i%2?-.87:.89);
    ripples.push([[x-.08,z-.068],[x-.027,z-.028],[x+.004,z+.055],[x+.043,z+.097]]);
  }
  k.lines(river,"Small current marks","ripples",ripples,.010,.058,"ripple");
  const landingCaps:Group[]=[],bankTags:CourseModel["bankLabels"]=[];
  for(const sign of [-1,1]){
    const south=sign===-1,bank=part(south?"bridge-south":"bridge-north",south?"南岸":"北岸","行人从本岸向对岸申请入桥",
      group(root,south?"02 / south landing":"03 / north landing",sign*3.22,0,0));
    const soil=polygon([[-.68,-.73],[-.53,-1.10],[-.07,-1.20],[.53,-1.08],[.64,-.75],[.65,.57],[.46,1.04],
      [.04,1.16],[-.48,1.03],[-.68,.56]]);
    k.slab(bank,"Stone and gravel bank cutaway","bank-earth",soil,.458,.047,"sand",0,.065);
    for(let course=0;course<2;course++)for(let block=0;block<4;block++){
      const w=.322,z=(block-1.5)*.356;
      k.box(bank,"Dressed abutment block",-.17*sign,.239+course*.263,z,.74,.253,w+(block%2)*.012,"stone",.034);
    }
    k.box(bank,"Masonry bearing cap",-.13*sign,.699,0,.86,.133,1.49,"cap",.035);
    const cap=group(bank,"Level pedestrian approach");landingCaps.push(cap);
    const top=polygon([[-.54,-.60],[-.46,-.714],[.45,-.714],[.55,-.58],[.55,.58],[.46,.714],[-.45,.714],[-.54,.59]]);
    k.slab(cap,"Walkable bank paving slab","approach",top,.098,.009,"cap",0,deckY-.107);
    const joints:Point[][]=[];for(const dx of [-.26,.15])joints.push([[dx,-.586],[dx+.012,.01],[dx-.008,.595]]);
    k.lines(cap,"Paving joints","approach-joints",joints,.008,deckY+.0009,"stone");
    const signpost=group(cap,south?"South bank marker":"North bank marker",.17*sign,deckY,-.521);
    k.box(signpost,"Dark enamel marker",0,.032,0,.334,.060,.282,"metal",.022);
    k.glyph(signpost,south?"南":"北",0,.066,0,.216,letter);
    const anchor=group(cap,"Bank annotation datum",.39*sign,deckY+.012,-.60);
    bankTags.push({id:south?"bank-south":"bank-north",text:south?"南岸":"北岸",anchor,halfWidth:0,halfDepth:0});
  }
  const frame=part("bridge-frame","桥梁承重结构","纵梁、横梁和两端桥台支承桥面",group(root,"04 / timber load-bearing frame"));
  for(const z of [-.406,.406]){
    const beam=k.box(frame,"Laminated longitudinal timber girder",0,.509,z,5.54,.301,.170,"beam",.018);
    beam.userData.member="longitudinal girder";
    for(const layer of [-.084,-.008,.071])for(const side of [-1,1])
      k.box(frame,"Visible lamination line",0,.510+layer,z+side*.085,5.36,.006,.003,"darkWood",0);
    for(const x of [-2.53,2.53]){
      k.box(frame,"Galvanized bearing shoe",x,.361,z,.32,.036,.236,"metal",.008);
      for(const side of [-1,1])k.box(frame,"Bearing shoe upstand",x,.429,z+side*.096,.30,.114,.016,"zinc",.005);
    }
    for(const side of [-1,1]){
      k.box(frame,"Recessed steel splice plate",0,.506,z+side*.091,.587,.181,.018,"metal",.014);
      for(const x of [-.218,.218])for(const y of [.458,.548]){
        const bolt=k.post(frame,"Splice bolt head",x,y,z+side*.108,.022,.022,.016,"zinc",6);bolt.rotation.x=Math.PI/2;
      }
    }
  }
  for(const x of [-2.55,-1.55,-.51,.51,1.55,2.55])k.box(frame,"Transverse bearer",x,.717,0,.125,.116,1.26,"darkWood",.011);
  for(const s of [-1,1])k.bar(frame,"Under-deck lateral brace",vec(-1.57,.650,s*.36),vec(.51,.650,-s*.36),.075,.058,"beam");
  const deck=part("bridge-deck","独木桥桥面","行人按获准方向占用单条桥面",group(root,"05 / walkable plank deck"));
  const grain:Point[][]=[],n=23,plankPitch=2*edgeX/n;
  const boltForm=k.form("deck-fastener",()=>new CylinderGeometry(.020,.020,.006,9)),fixings:BufferGeometry[]=[];
  for(let i=0;i<n;i++){
    const x=-edgeX+(i+.5)*plankPitch,coat=(["woodA","woodB","woodA","woodC","woodB"] as const)[i%5]!;
    const board=k.box(deck,"Oak tread "+(i+1),x,deckY-.0525,0,plankPitch-.007,.105,1.285,coat,.009);board.userData.walkSurface=true;
    for(let j=0;j<2;j++){
      const centre=x+((i*13+j*11)%19-9)*.0047,start=-.54+(i*3+j*5)%7*.070;
      grain.push([[centre,start],[centre+.008,start+.15],[centre-.007,start+.26],[centre+.005,start+.45]]);
    }
    for(const z of [-.486,.486])fixings.push(boltForm.clone().translate(x,deckY+.001,z));
  }
  k.lines(deck,"Selected oak grain streaks","tread-grain",grain,.0045,deckY+.001,"grain");
  k.mesh(deck,"Countersunk deck fixings",k.form("tread-fasteners",()=>mergeGeometries(fixings)),"metal");
  fixings.forEach(g=>g.dispose());
  const rails=part("bridge-rails","栏杆与接头","护栏位于行走区域两侧",group(root,"06 / handrails and fittings"));
  for(const side of [-1,1]){
    const z=side*.640;
    for(const x of [-2.58,-1.29,0,1.29,2.58]){
      k.box(rails,"Newel",x,deckY+.277,z,.080,.654,.083,"darkWood",.009);
      k.box(rails,"Post shoe",x,deckY+.017,z,.113,.139,.115,"metal",.007);
      const bolt=k.post(rails,"Post shoe bolt",x,deckY+.047,z+side*.061,.022,.022,.014,"zinc",6);bolt.rotation.x=Math.PI/2;
    }
    k.box(rails,"Rounded timber handrail",0,deckY+.624,z,5.46,.081,.097,"beam",.030);
    for(const y of [.237,.404]){
      const cable=k.post(rails,"Stainless safety cable",0,deckY+y,z,.010,.010,5.16,"zinc",12);cable.rotation.z=Math.PI/2;
      for(const x of [-2.50,2.50]){const sleeve=k.post(rails,"Cable tension sleeve",x,deckY+y,z,.020,.020,.108,"metal");sleeve.rotation.z=Math.PI/2;}
    }
  }
  const arrows={} as Record<BridgeDirection,Group>;
  for(const d of ["SN","NS"] as const){
    const g=group(deck,"Allowed direction "+d,0,deckY+.004,-.405);g.userData.directionArrow=d;
    const sign=d==="SN"?1:-1;
    const shape=polygon([[-.18,-.022],[.025,-.022],[.025,-.073],[.195,0],[.025,.073],[.025,.022],[-.18,.022]]);
    const form=k.form("direction-inlay",()=>new ExtrudeGeometry(shape,{depth:.002,bevelEnabled:false}).rotateX(-Math.PI/2));
    for(const x of [-1.57,1.57]){const m=k.mesh(g,"Painted walking direction",form,d==="SN"?blue:orange,x,0,0);
      m.rotation.y=sign<0?Math.PI:0;m.castShadow=false;}
    arrows[d]=g;
  }
  const status={id:"bridge-use",text:"空桥",anchor:group(rails,"Bridge state annotation datum",-.19,deckY+.638,-.64),halfWidth:0,halfDepth:0};
  labels.push(...bankTags,status);

  const cast=group(root,"07 / admitted pedestrians"),walkers=new Map<number,Walker>();
  const instrument:BridgeInstrument={playback:null,cue:null};
  let lift=0,generation=0,last:BridgeAssetState|undefined,retiring:Walker|undefined;
  let lastMotion:{walker:Walker;from:number;to:number;t:number}[]=[];
  function install(id:number,d:BridgeDirection){
    let w=walkers.get(id);
    if(!w||w.d!==d){
      if(w){cast.remove(w.root);walkers.delete(id);}
      w=makeWalker(k,cast,id,d,bibInk);walkers.set(id,w);
    }
    w.root.visible=true;parts.set("walker-"+id,{id:"walker-"+id,label:"行人 "+id,detail:directionName[d]+" · 行人 "+id,object:w.root});
    return w;
  }
  function remove(w:Walker){parts.delete("walker-"+w.id);walkers.delete(w.id);cast.remove(w.root);}
  function position(w:Walker,x:number,distance=0,weight=0){
    w.root.position.set(x,deckY+.32*lift,0);standingPose(w,distance,weight);
  }
  function display(s:BridgeAssetState,inProgress?:Change){
    const count=s.inside.SN.length+s.inside.NS.length;
    root.userData.owner=s.owner;root.userData.bridge=s.bridge;root.userData.counts={SN:s.inside.SN.length,NS:s.inside.NS.length};
    for(const d of ["SN","NS"] as const)arrows[d].visible=s.owner===d;
    const entering=inProgress?.kind==="enter";
    status.text=entering?directionName[inProgress.direction]+" · 入桥":s.owner?directionName[s.owner]+" · "+count+"人":"空桥 · bridge 1";
    parts.get("bridge-deck")!.detail=entering?"行人 "+inProgress.walker+" 入桥":"桥上 "+count+" 人 · bridge = "+s.bridge;
    parts.get("bridge-south")!.detail="南→北 · 剩余名额 "+s.slots.SN;
    parts.get("bridge-north")!.detail="北→南 · 剩余名额 "+s.slots.NS;
  }
  function populate(s:BridgeAssetState){
    for(const d of ["SN","NS"] as const)s.inside[d].forEach((id,i)=>position(install(id,d),slot(d,s.inside[d].length,i)));
  }
  function clear(){instrument.playback=null;instrument.cue=null;lastMotion=[];}
  function update(s:CourseAssetState){
    if(s.topic!=="bridge")return;
    generation++;clear();if(retiring){remove(retiring);retiring=undefined;}
    const action=last?change(last,s):undefined,active=new Set([...s.inside.SN,...s.inside.NS]);
    for(const w of [...walkers.values()])if(!active.has(w.id)){
      if(action?.kind==="exit"&&action.walker===w.id){retiring=w;w.root.visible=false;parts.delete("walker-"+w.id);}
      else remove(w);
    }
    populate(s);display(s);root.userData.mode=s.mode;root.userData.limit=s.limit;last=s;
  }
  function pose(){
    for(const m of lastMotion){
      const travelled=Math.abs(m.to-m.from)*m.t,total=Math.abs(m.to-m.from),weight=Math.min(1,travelled/.130,(total-travelled)/.130);
      position(m.walker,m.from+(m.to-m.from)*m.t,travelled,Math.max(0,weight));
    }
  }
  function transition(before:CourseAssetState,after:CourseAssetState){
    if(before.topic!=="bridge"||after.topic!=="bridge")return;
    const diff=change(before,after);if(!diff)return;
    const ticket=++generation,d=diff.direction,sign=d==="SN"?1:-1,old=before.inside[d],next=after.inside[d];
    const ids=diff.kind==="enter"?next:old,trajectories=ids.map(id=>{
      const w=install(id,d),i=old.indexOf(id),j=next.indexOf(id);
      return {walker:w,from:i<0?-sign*outerX:slot(d,old.length,i),to:j<0?sign*outerX:slot(d,next.length,j),t:0};
    });
    const moving=walkers.get(diff.walker)!;
    return (t:number)=>{
      if(ticket!==generation)return;
      if(t>=.92-1e-10){
        clear();if(diff.kind==="exit"){moving.root.visible=false;parts.delete("walker-"+moving.id);position(moving,sign*outerX);}
        populate(after);display(after);return;
      }
      const u=Math.max(0,Math.min(1,(t-.05)/.84)),distance=u*u*(3-2*u);
      for(const tr of trajectories){tr.walker.root.visible=true;tr.t=distance;}lastMotion=trajectories;pose();
      const held=diff.kind==="enter"?after:before;
      display(held,diff);
      instrument.playback={key:bridgeAssetKey(after),kind:diff.kind,direction:d,walker:diff.walker,
        counts:{SN:held.inside.SN.length,NS:held.inside.NS.length},owner:held.owner,bridge:held.bridge};
      instrument.cue={object:moving.anchor,text:"行人 "+diff.walker+(diff.kind==="enter"?" 入桥":" 离桥"),
        kind:diff.kind,direction:d,walker:diff.walker,progress:t};
    };
  }
  function setExplode(amount:number){
    const next=Math.max(0,Math.min(1,amount));if(next===lift)return;lift=next;
    deck.position.y=.32*lift;rails.position.y=.47*lift;for(const cap of landingCaps)cap.position.y=.32*lift;
    for(const w of walkers.values())w.root.position.y=deckY+.32*lift;if(lastMotion.length)pose();
  }
  update(initial);
  return {root,parts,units:new Map(),datums:[],numerals:[],bankLabels:labels,signal:undefined,bridgeInstrument:instrument,
    transitionDuration:1580,update,transition,setExplode,dispose(){generation++;clear();walkers.clear();k.dispose();root.clear();}};
}
