import {
  ACESFilmicToneMapping, Box3, Color, DirectionalLight, HemisphereLight, Mesh, MeshStandardMaterial,
  Object3D, PCFShadowMap, PerspectiveCamera, PlaneGeometry, PMREMGenerator, Raycaster, Scene, ShaderMaterial,
  ShadowMaterial, Vector2, Vector3, WebGLRenderer, type WebGLRenderTarget,
} from "three";
import { RoomEnvironment } from "three/addons/environments/RoomEnvironment.js";
import type { CourseAssetState } from "../courseAssetBridge";
import { buildCourseAsset, type CourseModel } from "./courseAssetModels";

export interface BenchCamera { yaw:number; elevation:number; zoom:number; focusId?:string }
interface ProjectedNote {id:string;text:string;x:number;y:number;tipX:number;tipY:number}
export interface AssetFrame {
  more:boolean;
  parts:{id:string;label:string;detail:string}[];
  selected:string;
  pin:{x:number;y:number}|null;
  offsets?:ProjectedNote[];
  banks?:ProjectedNote[];
}
export const defaultBenchCamera = ():BenchCamera=>({yaw:.34,elevation:.59,zoom:1});
const smooth = (t:number)=>t*t*(3-2*t);

function snapshotKey(state:CourseAssetState) {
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
    let cue:{start:number;sample:(progress:number)=>void}|undefined;
    const ray=new Raycaster(),mouse=new Vector2(),anchor=new Vector3(),bounds=new Box3();
    const focus=new Vector3(),direction=new Vector3(),right=new Vector3(),up=new Vector3(),delta=new Vector3();
    let width=0,height=0,ratio=0;
    function select(id:string){
      restoreSelection();
      const part=model!.parts.get(id);selected=part?.id??"";
      part?.object.traverse(child=>{
        if(!(child instanceof Mesh)||!(child.material instanceof MeshStandardMaterial))return;
        const original=child.material;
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
        cue?.sample(1);cue=undefined;
        const continuing=state.topic==="buffering-basics"&&previous.topic===state.topic&&previous.mode===state.mode
          &&state.step===previous.step+1&&state.waiting===null&&state.lastAction!==null;
        const positions=new Map<number,{x:number;y:number;fresh:boolean}>();
        for(const [id,unit] of model!.units)positions.set(id,{x:unit.object.position.x,y:unit.object.position.y,fresh:false});
        restoreSelection();
        if(state.topic!==previous.topic){
          scene.remove(model!.root);model!.dispose();model=buildCourseAsset(state);scene.add(model.root);selected="";
        }else{
          model!.update(state);
          const sample=motion?model!.transition?.(previous,state):undefined;
          if(sample)cue={start:time,sample};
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
      if(cue){const t=Math.min(1,Math.max(0,(time-cue.start)/420));cue.sample(smooth(t));if(t===1)cue=undefined;}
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
      const dpr=Math.min(window.devicePixelRatio||1,1.6);
      if(w!==width||h!==height||ratio!==dpr){renderer.setDrawingBufferSize(w,h,dpr);width=w;height=h;ratio=dpr;}
      const c=Math.cos(view.elevation),s=Math.sin(view.elevation),a=Math.sin(view.yaw),b=Math.cos(view.yaw);
      direction.set(a*c,s,b*c);right.set(b,0,-a);up.set(-a*s,c,-b*s);
      const deep=previous.topic==="address-homework"||previous.topic==="file-linked";
      const hierarchy=previous.topic==="storage-hierarchy";
      contact.scale.y=deep?1.5:1;
      focus.set(0,(deep||hierarchy?.93:.69)+lift*.20,0);camera.aspect=w/h;
      const tan=Math.tan(camera.fov*Math.PI/360);let distance=0;
      const maxY=deep?1.98+lift*.54:hierarchy?2.13+lift*.55:previous.topic==="partition-homework"?1.50+lift*.78:1.64+lift*.55;
      const depth=deep?2.45:1.55;
      bounds.set(delta.set(-3.97,.018,-depth),anchor.set(3.97,maxY,depth));
      const closeup=view.focusId?model!.parts.get(view.focusId):undefined;
      if(closeup){
        model!.root.updateMatrixWorld(true);bounds.setFromObject(closeup.object);
        if(closeup.id==="bank")for(const unit of model!.units.values())bounds.expandByObject(unit.object);
        bounds.expandByVector(delta.set(.47,.27,.35));bounds.getCenter(focus);
      }
      for(const x of [bounds.min.x,bounds.max.x])for(const y of [bounds.min.y,bounds.max.y])for(const z of [bounds.min.z,bounds.max.z]){
        delta.set(x,y,z).sub(focus);
        const horizontal=Math.abs(delta.dot(right))/(tan*camera.aspect);
        distance=Math.max(distance,delta.dot(direction)+Math.max(horizontal,Math.abs(delta.dot(up))/tan));
      }
      const framing=camera.aspect>1.5&&!closeup?1.005:1.065;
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
      let offsets:ProjectedNote[]|undefined,banks:ProjectedNote[]|undefined;
      if(model!.bankLabels.length){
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
      return {more:!!action||!!liftMotion||!!cue,selected,pin,offsets,banks,parts:[...model!.parts.values()].map(({id,label,detail})=>({id,label,detail}))};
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
