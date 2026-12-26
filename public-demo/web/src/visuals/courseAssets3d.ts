import {
  ACESFilmicToneMapping, Box3, Color, DirectionalLight, HemisphereLight, Mesh, MeshStandardMaterial,
  Object3D, PCFShadowMap, PerspectiveCamera, PlaneGeometry, PMREMGenerator, Raycaster, Scene, ShaderMaterial,
  ShadowMaterial, Vector2, Vector3, WebGLRenderer, type WebGLRenderTarget,
} from "three";
import { RoomEnvironment } from "three/addons/environments/RoomEnvironment.js";
import { bridgeAssetKey,type CourseAssetState,type StorageLevel } from "../courseAssetBridge";
import { buildCourseAsset, type BridgeInstrument, type BridgePlayback, type CopyMarker, type CopyPlayback, type CourseModel, type FaultInstrument, type FaultPlayback, type IoInstrument, type IoPlayback, type LinkingInstrument, type LinkingPlayback } from "./courseAssetModels";

export interface BenchCamera { yaw:number; elevation:number; zoom:number; focusId?:string }
interface ProjectedNote {
  id:string;text:string;x:number;y:number;tipX:number;tipY:number;
  level?:StorageLevel;resident?:boolean;linked?:boolean;width?:number;inspected?:boolean;mechanism?:boolean;
}
export interface AssetFrame {
  more:boolean;
  parts:{id:string;label:string;detail:string}[];
  selected:string;
  pin:{x:number;y:number}|null;
  offsets?:ProjectedNote[];
  banks?:ProjectedNote[];
  selectionCorners?:string;
  copyPlayback?:CopyPlayback|null;
  packet?:Omit<CopyMarker,"object">&{x:number;y:number;tipX:number;tipY:number};
  ioPlayback?:IoPlayback|null;
  ioCue?:Omit<NonNullable<IoInstrument["cue"]>,"object">&{x:number;y:number;tipX:number;tipY:number};
  faultPlayback?:FaultPlayback|null;
  faultCue?:Omit<NonNullable<FaultInstrument["cue"]>,"object">&{x:number;y:number;tipX:number;tipY:number};
  linkingPlayback?:LinkingPlayback|null;
  linkingCue?:Omit<NonNullable<LinkingInstrument["cue"]>,"object">&{x:number;y:number;tipX:number;tipY:number};
  bridgePlayback?:BridgePlayback|null;
  bridgeCue?:Omit<NonNullable<BridgeInstrument["cue"]>,"object">&{x:number;y:number;tipX:number;tipY:number};
}
export const defaultBenchCamera = ():BenchCamera=>({yaw:.34,elevation:.59,zoom:1});
const smooth = (t:number)=>t*t*(3-2*t);

// Fit the transformed bounds of the actual hardware, including a tilted DIMM
// and independently moving layers. A world-aligned box wastes most of a
// portrait frame at low angles. The margin leaves two rows for annotations.
function eachHardwareCorner(object:Object3D,visit:(point:Vector3)=>void){
  const point=new Vector3();
  object.updateWorldMatrix(true,true);
  object.traverseVisible(node=>{
    if(!(node instanceof Mesh)||node.userData.presentationOnly)return;
    const geometry=node.geometry;if(!geometry.boundingBox)geometry.computeBoundingBox();
    const box=geometry.boundingBox!;
    for(let i=0;i<8;i++){
      point.set(i&1?box.max.x:box.min.x,i&2?box.max.y:box.min.y,i&4?box.max.z:box.min.z).applyMatrix4(node.matrixWorld);
      visit(point);
    }
  });
}
function fitHardware(object:Object3D,focus:Vector3,right:Vector3,up:Vector3,eye:Vector3,tan:number,w:number,h:number){
  const tx=tan*(w/h)*Math.max(.55,1-24/w),ty=tan*Math.max(.50,1-82/h);
  const bounds=new Box3();
  let posX=-Infinity,negX=-Infinity,posY=-Infinity,negY=-Infinity;
  eachHardwareCorner(object,point=>{
    const x=point.dot(right),y=point.dot(up),z=point.dot(eye);
    bounds.expandByPoint(point.set(x,y,z));
    posX=Math.max(posX,z+x/tx);negX=Math.max(negX,z-x/tx);
    posY=Math.max(posY,z+y/ty);negY=Math.max(negY,z-y/ty);
  });
  const center=bounds.getCenter(new Vector3());
  const distance=Math.max(posX-center.x/tx,negX+center.x/tx,posY-center.y/ty,negY+center.y/ty)-center.z;
  focus.copy(right).multiplyScalar(center.x).addScaledVector(up,center.y).addScaledVector(eye,center.z);
  return Math.max(.24,distance*1.025);
}

// There are exactly four semantic levels. Try the six ways of assigning two
// to each edge, then solve the horizontal spacing using the actual CSS widths.
// Off-screen features retain a state label with no misleading leader.
function hardwareNotes(model:CourseModel,camera:PerspectiveCamera,w:number,h:number,inspected:StorageLevel[]):ProjectedNote[]{
  const point=new Vector3(),border=8,rowY=[18,h-18],gap=10;
  const tips=model.bankLabels.map(tag=>{
    tag.anchor.getWorldPosition(point).project(camera);
    const tipX=(point.x+1)*w/2,tipY=(1-point.y)*h/2;
    const linked=point.z>=-1&&point.z<=1&&tipX>=0&&tipX<=w&&tipY>=0&&tipY<=h;
    const width=(tag.level==="register"?60:tag.level==="cache"?58:47)+(tag.resident?20:0);
    return {id:tag.id,text:tag.text,level:tag.level,resident:tag.resident,linked,tipX,tipY,width,x:0,y:0,
      inspected:tag.level!==undefined&&inspected.includes(tag.level)};
  });
  let best:ProjectedNote[]=[],lowest=Infinity;
  const clamp=(v:number,lo:number,hi:number)=>Math.max(lo,Math.min(hi,v));
  for(let first=0;first<3;first++)for(let second=first+1;second<4;second++){
    const notes=tips.map(t=>({...t}));let cost=0;
    for(let row=0;row<2;row++){
      const pair=notes.filter((_,i)=>(i===first||i===second)===(row===0)).sort((a,b)=>a.tipX-b.tipX);
      const [a,b]=pair as [typeof notes[number],typeof notes[number]];
      const leftA=border+a.width/2,rightB=w-border-b.width/2,span=(a.width+b.width)/2+gap;
      a.x=clamp(a.tipX,leftA,rightB-span);b.x=clamp(b.tipX,leftA+span,rightB);
      if(b.x-a.x<span){const mid=(a.x+b.x)/2;a.x=clamp(mid-span/2,leftA,rightB-span);b.x=a.x+span;}
      for(const p of pair){
        p.y=rowY[row]!;
        const dx=p.x-clamp(p.tipX,0,w),dy=p.y-clamp(p.tipY,0,h);
        cost+=dx*dx+dy*dy*(p.linked?1:.15);
      }
    }
    if(cost<lowest){lowest=cost;best=notes;}
  }
  return best;
}

function mechanismNotes(model:CourseModel,camera:PerspectiveCamera,w:number,h:number):ProjectedNote[]{
  const p=new Vector3(),clamp=(x:number,a:number,b:number)=>Math.max(a,Math.min(b,x));
  const base=model.bankLabels.map(b=>{
    b.anchor.getWorldPosition(p).project(camera);
    const tipX=(1+p.x)*w/2,tipY=(1-p.y)*h/2,linked=p.z>=-1&&p.z<=1&&tipX>=0&&tipX<=w&&tipY>=0&&tipY<=h;
    // Include both borders, horizontal padding and room for mixed bold Latin/CJK glyphs.
    const size=[...b.text].reduce((sum,c)=>sum+(c.charCodeAt(0)>255?13:c===" "?3.8:7.7),25);
    return {id:b.id,text:b.text,tipX,tipY,linked,x:0,y:0,width:Math.min(Math.ceil(size),w-16),mechanism:true};
  });
  let best:ProjectedNote[]=[],score=Infinity;
  for(let mask=0;mask<2**base.length;mask++){
    const notes=base.map(b=>({...b}));let cost=0,valid=true;
    for(let row=0;row<2;row++){
      const cells=notes.filter((_,i)=>((mask>>i)&1)===row).sort((a,b)=>a.tipX-b.tipX);
      if(cells.length>2){valid=false;break;}
      if(cells.length===2){
        const [a,b]=cells as [typeof notes[number],typeof notes[number]],available=w-26;
        if(a.width+b.width>available){const scale=available/(a.width+b.width);a.width*=scale;b.width*=scale;cost+=w*w*2;}
        const minA=8+a.width/2,maxB=w-8-b.width/2,span=(a.width+b.width)/2+9;
        a.x=clamp(a.tipX,minA,maxB-span);b.x=clamp(b.tipX,minA+span,maxB);
        if(b.x-a.x<span){a.x=clamp((a.x+b.x-span)/2,minA,maxB-span);b.x=a.x+span;}
      }else if(cells.length){const c=cells[0]!;c.x=clamp(c.tipX,8+c.width/2,w-8-c.width/2);}
      for(const c of cells){c.y=row?h-18:18;
        cost+=(c.x-clamp(c.tipX,0,w))**2+(c.y-clamp(c.tipY,0,h))**2*(c.linked?1:.15);}
    }
    if(valid&&cost<score){score=cost;best=notes;}
  }
  return best;
}

// Four short corner strokes indicate a picked part without repainting its
// silicon, epoxy or polished metal. Text remains in the two reserved rows.
function selectionCorners(part:Object3D,camera:PerspectiveCamera,w:number,h:number){
  let left=Infinity,right=-Infinity,top=Infinity,bottom=-Infinity;
  eachHardwareCorner(part,point=>{
    point.project(camera);if(point.z< -1||point.z>1)return;
    const x=(1+point.x)*w/2,y=(1-point.y)*h/2;
    left=Math.min(left,x);right=Math.max(right,x);top=Math.min(top,y);bottom=Math.max(bottom,y);
  });
  left=Math.max(5,left-4);right=Math.min(w-5,right+4);top=Math.max(35,top-4);bottom=Math.min(h-35,bottom+4);
  const d=Math.min(8,(right-left)/3,(bottom-top)/3);if(d<2)return;
  return `M${left},${top+d}v${-d}h${d} M${right-d},${top}h${d}v${d} M${right},${bottom-d}v${d}h${-d} M${left+d},${bottom}h${-d}v${-d}`;
}

function snapshotKey(state:CourseAssetState) {
  if(state.topic==="bridge")return state.topic+"|"+bridgeAssetKey(state);
  if(state.topic==="linking-modes")return [state.topic,state.mode,state.step,state.linkedTargets.join(","),state.residentModules.join(","),state.loadedUnits].join("|");
  if(state.topic==="page-fault-interrupt")return [state.topic,state.mode,state.step,state.phase,state.activePage,state.pc,state.savedPC,state.processState,state.residentPages.join(","),state.retried].join("|");
  if(state.topic==="io-control")return [state.topic,state.mode,state.step,state.cpuState,state.transferBy,state.transferred,state.notification,state.completed].join("|");
  if(state.topic==="process-thread"){
    const {P,Q}=state.processes;return [state.topic,state.step,state.selected,P.shared,Q.shared,
      P.threads.P1.pc,P.threads.P1.stack,P.threads.P2.pc,P.threads.P2.stack,Q.threads.Q1.pc,Q.threads.Q1.stack,Q.threads.Q2.pc,Q.threads.Q2.stack].join("|");
  }
  if(state.topic==="file-linked")return [state.topic,state.offset,state.targetLogical,state.byteInBlock,state.traceIndex,state.currentPhysical,state.diskReads,state.targetRead,state.tableResident,state.chain.join(",")].join("|");
  if(state.topic==="storage-hierarchy")return [state.topic,state.mode,state.step,state.selectedLevel,state.residentLevels.join(","),state.route.join(","),state.cpuReady].join("|");
  if(state.topic==="address-homework"){
    const p=state.paging;
    return [state.topic,state.mode,state.step,state.pageSize,state.pageTable.join(","),p?.page,p?.frame,p?.offset,state.result].join("|");
  }
  return state.topic==="partition-homework"
    ? [state.topic,state.step,...state.segments.map(b=>b.kind+b.start+"-"+b.end)].join("|")
    : [state.topic,state.mode,state.step,state.produced,state.consumed,state.queue.join(","),state.waiting,state.lastAction].join("|");
}

export function createCourseRenderer(canvas:HTMLCanvasElement,initial:CourseAssetState) {
  const renderer=new WebGLRenderer({canvas,alpha:true,antialias:true,powerPreference:"low-power"});
  const scene=new Scene(),camera=new PerspectiveCamera(33,1,.1,100);
  const floorGeo=new PlaneGeometry(110,110),floorFinish=new ShadowMaterial({color:0x344459,opacity:.205});
  const ground=new Mesh(floorGeo,floorFinish);ground.rotation.x=-Math.PI/2;ground.receiveShadow=true;scene.add(ground);
  // A soft ambient contact field supplements the actual shadow cast by the
  // bevels, feet and moving assemblies. Its footprint belongs to the chassis.
  const contactGeo=new PlaneGeometry(10.2,4.7);
  const contactFinish=new ShaderMaterial({transparent:true,depthWrite:false,
    vertexShader:"varying vec2 location;void main(){location=(uv-.5)*vec2(10.2,4.7);gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.0);}",
    fragmentShader:`varying vec2 location;void main(){vec2 q=abs(location)-vec2(3.34,1.00);
      float distanceToCase=length(max(q,0.0))+min(max(q.x,q.y),0.0)-.31;
      gl_FragColor=vec4(.16,.20,.26,.15*(1.0-smoothstep(-.11,.67,distanceToCase)));}`,
  });
  const contact=new Mesh(contactGeo,contactFinish);contact.rotation.x=-Math.PI/2;contact.position.y=.001;contact.renderOrder=1;scene.add(contact);
  const key=new DirectionalLight(0xfff5de,2.18);
  const highlighted=new Map<MeshStandardMaterial,MeshStandardMaterial>();
  const selectedMeshes:{mesh:Mesh;original:MeshStandardMaterial}[]=[];
  let environment:WebGLRenderTarget|undefined,model:CourseModel|undefined,disposed=false;
  function restoreSelection(){
    for(const entry of selectedMeshes)entry.mesh.material=entry.original;
    selectedMeshes.length=0;
  }
  function dispose(){
    if(disposed)return;disposed=true;restoreSelection();
    model?.dispose();highlighted.forEach(material=>material.dispose());
    scene.clear();environment?.dispose();key.shadow.dispose();floorGeo.dispose();floorFinish.dispose();contactGeo.dispose();contactFinish.dispose();
    const lost=renderer.getContext().isContextLost();renderer.dispose();if(!lost)renderer.forceContextLoss();
  }
  try{
    renderer.setClearColor(0xffffff,0);renderer.toneMapping=ACESFilmicToneMapping;renderer.toneMappingExposure=.96;
    renderer.shadowMap.enabled=true;renderer.shadowMap.type=PCFShadowMap;
    let shaderFailed=false;renderer.debug.onShaderError=()=>{shaderFailed=true;};
    const room=new RoomEnvironment(),pmrem=new PMREMGenerator(renderer);
    try{environment=pmrem.fromScene(room,.035);}finally{room.dispose();pmrem.dispose();}
    scene.environment=environment.texture;scene.environmentIntensity=.72;
    scene.add(new HemisphereLight(0xf5f8ff,0xb6aaa1,.77));
    key.position.set(-4.4,8.4,5.3);key.castShadow=true;key.shadow.mapSize.set(1024,1024);
    Object.assign(key.shadow.camera,{left:-5.7,right:5.7,top:4.35,bottom:-4.35,near:1,far:24});
    key.shadow.camera.updateProjectionMatrix();key.shadow.bias=-.00022;key.shadow.normalBias=.014;key.shadow.radius=2.5;
    scene.add(key);
    const rim=new DirectionalLight(0xc6d7ff,1.32);rim.position.set(3.5,5,-5.7);scene.add(rim);
    model=buildCourseAsset(initial);scene.add(model.root);
    let previous=initial,stamp=snapshotKey(initial),selected="",lift=0, liftTarget=0;
    let liftMotion:{from:number;start:number}|undefined;
    let action:{start:number;kind:"consume"|"send";positions:Map<number,{x:number;y:number;fresh:boolean}>}|undefined;
    let cue:{start:number;duration:number;sample:(progress:number)=>void}|undefined;
    let lastCopyAdvance=-Infinity;
    const ray=new Raycaster(),mouse=new Vector2(),anchor=new Vector3(),bounds=new Box3();
    const focus=new Vector3(),direction=new Vector3(),right=new Vector3(),up=new Vector3(),delta=new Vector3();
    let width=0,height=0,ratio=0;
    function select(id:string){
      restoreSelection();
      const part=model!.parts.get(id);selected=part?.id??"";
      if(["storage-hierarchy","io-control","process-thread","page-fault-interrupt","linking-modes","bridge"].includes(model!.root.userData.lesson))return;
      part?.object.traverse(child=>{
        if(!(child instanceof Mesh)||!(child.material instanceof MeshStandardMaterial))return;
        const original=child.material;
        if(original.userData.courseResidentSurface)return;
        let coating=highlighted.get(original);
        if(!coating){
          coating=original.clone();coating.color.lerp(new Color("#cde6a6"),.14);
          coating.emissive.set("#8faa65");coating.emissiveIntensity=.11;highlighted.set(original,coating);
        }
        selectedMeshes.push({mesh:child,original});child.material=coating;
      });
    }
    function update(state:CourseAssetState,motion:boolean,time:number){
      const next=snapshotKey(state);
      if(next!==stamp){
        const interruptedCopy=!!cue&&!!(model!.copyFlow||model!.ioInstrument||model!.faultInstrument||model!.linkingInstrument||model!.bridgeInstrument)&&time-cue.start<cue.duration;
        cue?.sample(1);cue=undefined;
        const continuing=state.topic==="buffering-basics"&&previous.topic===state.topic&&previous.mode===state.mode
          &&state.step===previous.step+1&&state.waiting===null&&state.lastAction!==null;
        const positions=new Map<number,{x:number;y:number;fresh:boolean}>();
        for(const [id,unit] of model!.units)positions.set(id,{x:unit.object.position.x,y:unit.object.position.y,fresh:false});
        restoreSelection();
        if(state.topic!==previous.topic){
          scene.remove(model!.root);model!.dispose();model=buildCourseAsset(state);scene.add(model.root);selected="";lastCopyAdvance=-Infinity;
        }else{
          model!.update(state);
          const bridgeMove=state.topic==="bridge"&&previous.topic===state.topic&&previous.limit===state.limit&&previous.mode===state.mode&&state.seq>=previous.seq;
          const advancingCopy=bridgeMove||(state.topic==="storage-hierarchy"||state.topic==="io-control"||state.topic==="page-fault-interrupt"||state.topic==="linking-modes")&&previous.topic===state.topic&&previous.mode===state.mode&&state.step===previous.step+1;
          const skipBurst=advancingCopy&&(interruptedCopy||time-lastCopyAdvance<190);
          if(advancingCopy)lastCopyAdvance=time;else if(state.topic==="bridge"||state.topic==="storage-hierarchy"||state.topic==="io-control"||state.topic==="page-fault-interrupt"||state.topic==="linking-modes")lastCopyAdvance=-Infinity;
          const sample=motion&&!skipBurst?model!.transition?.(previous,state):undefined;
          if(sample)cue={start:time,duration:model!.transitionDuration??model!.copyFlow?.duration??420,sample};
        }
        action=undefined;
        if(motion&&continuing&&state.topic==="buffering-basics"&&state.lastAction){
          let incoming=0;
          for(const [id] of model!.units)if(!positions.has(id))
            positions.set(id,{x:-1.80-incoming++*.63,y:.42,fresh:true});
          action={start:time,kind:state.lastAction,positions};
        }
        select(selected);previous=state;stamp=next;
      }
      if(!motion){action=undefined;liftMotion=undefined;lift=liftTarget;cue?.sample(1);cue=undefined;}
      if(cue){const t=Math.min(1,Math.max(0,(time-cue.start)/cue.duration));cue.sample(model!.copyFlow||model!.ioInstrument||model!.faultInstrument||model!.linkingInstrument||model!.bridgeInstrument?t:smooth(t));if(t===1)cue=undefined;}
      let progress=1;
      if(action){
        progress=Math.min(1,Math.max(0,(time-action.start)/500));
        const eased=smooth(progress);
        for(const [id,u] of model!.units){
          const start=action.positions.get(id);
          if(!start)continue;
          u.object.position.x=start.x+(u.targetX-start.x)*eased;
          u.object.position.y=start.y*(1-eased)+Math.sin(Math.PI*progress)*(start.fresh?.33:.085);
        }
        if(progress===1)action=undefined;
      }
      if(!action)for(const u of model!.units.values())u.object.position.set(u.targetX,0,0);
      if(model!.signal)model!.signal.material.emissiveIntensity=action?.kind==="consume"?.15+1.65*Math.sin(Math.PI*progress):.10;
      if(liftMotion){
        const t=Math.min(1,Math.max(0,(time-liftMotion.start)/330));
        lift=liftMotion.from+(liftTarget-liftMotion.from)*smooth(t);if(t===1)liftMotion=undefined;
      }
      model!.setExplode(lift);
    }
    function setExploded(value:boolean,motion:boolean,time:number){
      const target=Number(value);if(target===liftTarget)return;
      liftTarget=target;liftMotion=motion?{from:lift,start:time}:undefined;if(!motion)lift=target;
    }
    function frame(w:number,h:number,view:BenchCamera):AssetFrame {
      if(previous.topic==="bridge"&&selected&&!model!.parts.has(selected))select("");
      const dpr=Math.min(window.devicePixelRatio||1,1.6);
      if(w!==width||h!==height||ratio!==dpr){renderer.setDrawingBufferSize(w,h,dpr);width=w;height=h;ratio=dpr;}
      const c=Math.cos(view.elevation),s=Math.sin(view.elevation),a=Math.sin(view.yaw),b=Math.cos(view.yaw);
      direction.set(a*c,s,b*c);right.set(b,0,-a);up.set(-a*s,c,-b*s);
      const deep=previous.topic==="address-homework"||previous.topic==="file-linked";
      const hierarchy=previous.topic==="storage-hierarchy";
      const mechanism=previous.topic==="io-control"||previous.topic==="process-thread"||previous.topic==="page-fault-interrupt"||previous.topic==="linking-modes"||previous.topic==="bridge",fitted=hierarchy||mechanism;
      contact.visible=!fitted;ground.position.y=fitted?-.018:0;
      key.intensity=fitted?1.72:2.18;rim.intensity=fitted?1.01:1.32;
      scene.environmentIntensity=fitted?.57:.72;renderer.toneMappingExposure=fitted?.90:.96;
      contact.scale.y=deep?1.5:1;
      focus.set(0,(deep?.93:.69)+lift*.20,0);camera.aspect=w/h;camera.near=fitted?.014:.1;
      const tan=Math.tan(camera.fov*Math.PI/360);let distance=0;
      const maxY=deep?1.98+lift*.54:hierarchy?2.13+lift*.55:previous.topic==="partition-homework"?1.50+lift*.78:1.64+lift*.55;
      const depth=deep?2.45:1.55;
      bounds.set(delta.set(-3.97,.018,-depth),anchor.set(3.97,maxY,depth));
      const closeup=view.focusId?model!.parts.get(view.focusId):undefined;
      if(fitted){
        distance=fitHardware(closeup?.object??model!.root,focus,right,up,direction,tan,w,h);
      }else if(closeup){
        model!.root.updateMatrixWorld(true);bounds.setFromObject(closeup.object);
        if(closeup.id==="bank")for(const unit of model!.units.values())bounds.expandByObject(unit.object);
        bounds.expandByVector(delta.set(.47,.27,.35));bounds.getCenter(focus);
      }
      if(!fitted)for(const x of [bounds.min.x,bounds.max.x])for(const y of [bounds.min.y,bounds.max.y])for(const z of [bounds.min.z,bounds.max.z]){
        delta.set(x,y,z).sub(focus);
        const horizontal=Math.abs(delta.dot(right))/(tan*camera.aspect);
        distance=Math.max(distance,delta.dot(direction)+Math.max(horizontal,Math.abs(delta.dot(up))/tan));
      }
      const framing=fitted?1:camera.aspect>1.5&&!closeup?1.005:1.065;
      camera.position.copy(focus).addScaledVector(direction,distance*framing/view.zoom);camera.up.copy(up);camera.lookAt(focus);
      camera.updateProjectionMatrix();renderer.render(scene,camera);if(shaderFailed)throw Error("Instrument shader unavailable");
      const part=model!.parts.get(selected);let pin:AssetFrame["pin"]=null;
      if(part&&!model!.bankLabels.length){
        bounds.setFromObject(part.object);bounds.getCenter(anchor);anchor.y=bounds.max.y+.04;
        anchor.project(camera);pin={x:(anchor.x+1)*w/2,y:(1-anchor.y)*h/2};
        if(part.id==="bank"){
          // Keep the one warehouse label clear of all physical numerals, even
          // in top view where simply raising its world-space Y is insufficient.
          for(const unit of model!.units.values())bounds.expandByObject(unit.object);
          for(const x of [bounds.min.x,bounds.max.x])for(const y of [bounds.min.y,bounds.max.y])for(const z of [bounds.min.z,bounds.max.z]){
            anchor.set(x,y,z).project(camera);pin.y=Math.min(pin.y,(1-anchor.y)*h/2-2);
          }
        }
      }
      let offsets:ProjectedNote[]|undefined,banks:ProjectedNote[]|undefined,corners:string|undefined,packet:AssetFrame["packet"],ioCue:AssetFrame["ioCue"],faultCue:AssetFrame["faultCue"],linkingCue:AssetFrame["linkingCue"],bridgeCue:AssetFrame["bridgeCue"];
      if(hierarchy){
        banks=hardwareNotes(model!,camera,w,h,part?.object.userData.levels??[]);offsets=[];
        if(part)corners=selectionCorners(part.object,camera,w,h);
        const marker=model!.copyFlow?.marker;
        if(marker){
          marker.object.getWorldPosition(anchor).project(camera);
          const tipX=(1+anchor.x)*w/2,tipY=(1-anchor.y)*h/2;
          if(anchor.z>=-1&&anchor.z<=1&&tipX>=0&&tipX<=w&&tipY>=0&&tipY<=h){
            const x=Math.max(13,Math.min(w-13,tipX)),y=Math.max(42,Math.min(h-42,tipY-17));
            packet={source:marker.source,target:marker.target,phase:marker.phase,progress:marker.progress,x,y,tipX,tipY};
          }
        }
      }else if(mechanism){
        offsets=[];banks=mechanismNotes(model!,camera,w,h);if(part)corners=selectionCorners(part.object,camera,w,h);
        const m=model!.ioInstrument?.cue??model!.faultInstrument?.cue??model!.linkingInstrument?.cue??model!.bridgeInstrument?.cue;
        if(m){
          m.object.getWorldPosition(anchor).project(camera);const tipX=(1+anchor.x)*w/2,tipY=(1-anchor.y)*h/2;
          if(anchor.z>=-1&&anchor.z<=1&&tipX>=0&&tipX<=w&&tipY>=0&&tipY<=h){
            const coords={tipX,tipY,x:Math.max(38,Math.min(w-38,tipX)),y:Math.max(43,Math.min(h-43,tipY-19))};
            if("wire" in m){const {text,kind,stage,units,wire,progress}=m;ioCue={text,kind,stage,units,wire,progress,...coords};}
            else if("route" in m){const{text,kind,stage,page,route,progress}=m;faultCue={text,kind,stage,page,route,progress,...coords};}
            else if("module" in m){const {text,kind,module,progress}=m;linkingCue={text,kind,module,progress,...coords};}
            else{const {text,kind,direction,walker,progress}=m;
              const half=7+[...text].reduce((v,c)=>v+(c.charCodeAt(0)>255?13:7.7),0)/2;
              bridgeCue={text,kind,direction,walker,progress,...coords,x:Math.max(half,Math.min(w-half,tipX))};}
          }
        }
      }else if(model!.bankLabels.length){
        offsets=[];banks=[];
        const obstacles=model!.numerals.map(number=>{
          anchor.setFromMatrixPosition(number.matrixWorld).project(camera);
          return {x:(1+anchor.x)*w/2,y:(1-anchor.y)*h/2,halfWidth:8,halfHeight:6};
        });
        function place(id:string,text:string,tipX:number,tipY:number,halfWidth:number,choices:number[][]):ProjectedNote{
          let best=Infinity,x=tipX,y=tipY;
          for(const [dx,dy] of choices){
            const cx=Math.max(halfWidth+1,Math.min(w-halfWidth-1,tipX+dx!)),cy=Math.max(12,Math.min(h-12,tipY+dy!));
            const score=obstacles.reduce((sum,pt)=>sum+
              Math.max(0,halfWidth+pt.halfWidth-Math.abs(cx-pt.x))*Math.max(0,10+pt.halfHeight-Math.abs(cy-pt.y)),0);
            if(score<best){best=score;x=cx;y=cy;if(score===0)break;}
          }
          obstacles.push({x,y,halfWidth,halfHeight:10});return {id,text,x,y,tipX,tipY};
        }
        for(const bank of model!.bankLabels){
          let tipX=0,tipY=Infinity;
          for(const [x,z] of [[0,-bank.halfDepth],[0,bank.halfDepth],[-bank.halfWidth,0],[bank.halfWidth,0]]){
            bank.anchor.localToWorld(anchor.set(x!,0,z!)).project(camera);
            const px=(1+anchor.x)*w/2,py=(1-anchor.y)*h/2;
            if(px>=0&&px<=w&&py>=0&&py<=h&&py<tipY){tipX=px;tipY=py;}
          }
          const titleHalfWidth=bank.id==="pages"||bank.id==="frames"?(bank.id==="pages"?24:30)+(bank.text.includes(" ")?8:0)
            :5+[...bank.text].reduce((width,ch)=>width+(ch.charCodeAt(0)>255?13:7),0)/2;
          if(Number.isFinite(tipY))banks.push(place(bank.id,bank.text,tipX,tipY,titleHalfWidth,
            [[0,-14],[-19,-20],[19,-20],[0,-32],[-25,15],[25,15]]));
        }
        for(const datum of model!.datums){
          if(!datum.tip.visible)continue;
          datum.tip.localToWorld(anchor.set(0,.247,-.139)).project(camera);
          const tipX=(1+anchor.x)*w/2,tipY=(1-anchor.y)*h/2;
          if(tipX<0||tipX>w||tipY<0||tipY>h)continue;
          offsets.push(place(datum.id,datum.text,tipX,tipY,20,
            [[-23,-13],[-23,12],[0,-22],[-35,0],[0,22],[22,-12],[27,14],[-32,-26],[-33,29],[-44,-15],[40,20]]));
        }
      }
      return {more:!!action||!!liftMotion||!!cue,selected,pin,offsets,banks,selectionCorners:corners,packet,copyPlayback:model!.copyFlow?.playback,
        ioCue,ioPlayback:model!.ioInstrument?.playback,faultCue,faultPlayback:model!.faultInstrument?.playback,linkingCue,linkingPlayback:model!.linkingInstrument?.playback,
        bridgeCue,bridgePlayback:model!.bridgeInstrument?.playback,
        parts:[...model!.parts.values()].map(({id,label,detail})=>({id,label,detail}))};
    }
    function pick(x:number,y:number){
      if(!width||!height)return "";
      mouse.set(x/width*2-1,1-y/height*2);ray.setFromCamera(mouse,camera);
      const hit=ray.intersectObject(model!.root,true).find(result=>{
        for(let object:Object3D|null=result.object;object;object=object.parent)if(!object.visible)return false;
        return true;
      });
      let node:Object3D|null=hit?.object??null;
      while(node&&!node.userData.partId)node=node.parent;
      return node?.userData.partId as string??"";
    }
    return {update,frame,pick,select,setExploded,dispose};
  }catch(error){dispose();throw error;}
}
