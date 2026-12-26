import { afterEach, describe, expect, it, vi } from "vitest";
import { flushPromises, mount } from "@vue/test-utils";
import CourseAssetLearningView from "./CourseAssetLearningView.vue";
import { bridgeAssetKey, COURSE_ASSET_CONTROL, COURSE_ASSET_STATE, type BridgeAssetState, type CourseAssetTopic } from "../courseAssetBridge";
vi.mock("./CourseAsset3D.vue",()=>({default:{name:"MockCourseAsset3D",props:["state","active","motion"],emits:["unavailable","copy-playback","io-playback","fault-playback","linking-playback","bridge-playback","lesson-action"],
  template:'<div data-real-asset><span>{{state.topic}}</span><button @click="$emit(\'unavailable\')">模拟三维不可用</button></div>'}}));
const cleanup:(()=>void)[]=[];
afterEach(()=>{cleanup.splice(0).forEach(fn=>fn());vi.restoreAllMocks();});
const part={type:COURSE_ASSET_STATE,topic:"partition-homework",visible:false,step:0,
  segments:[{kind:"OS",start:0,end:126},{kind:"free",start:126,end:512}]};
const buffer={type:COURSE_ASSET_STATE,topic:"buffering-basics",visible:true,step:0,mode:"buffered",produced:0,
  consumed:0,queue:[],capacity:4,waiting:null,lastAction:null};
const paging={type:COURSE_ASSET_STATE,topic:"address-homework",visible:true,step:3,mode:"paging",pageSize:4096,
  pageTable:[2,4,7,5],paging:{logical:4146,page:1,offset:50,frame:4,physical:16434},result:null};
const linked={type:COURSE_ASSET_STATE,topic:'file-linked',visible:true,chain:[5,7,14,4,10],blockSize:512,
  offset:1580,targetLogical:3,byteInBlock:44,traceIndex:-1,currentPhysical:null,diskReads:0,targetRead:false,tableResident:false};
const hierarchy={type:COURSE_ASSET_STATE,topic:'storage-hierarchy',visible:true,mode:'first',step:0,
  selectedLevel:'disk',residentLevels:['disk'],route:['disk','memory','cache','register'],cpuReady:false};
const processState={type:COURSE_ASSET_STATE,topic:'process-thread',visible:true,step:0,selected:'P1',
  processes:{P:{shared:0,threads:{P1:{pc:0,stack:0},P2:{pc:0,stack:0}}},
    Q:{shared:0,threads:{Q1:{pc:0,stack:0},Q2:{pc:0,stack:0}}}}};
const ioState={type:COURSE_ASSET_STATE,topic:'io-control',visible:true,mode:'dma',step:3,totalSteps:5,
  cpuState:'做其他工作',transferBy:'DMA控制器',transferred:4,notification:'等待完成',completed:false};
function setup(topic:CourseAssetTopic="partition-homework"){
 const root=document.createElement("section"),frame=document.createElement("iframe");frame.className="supplemental-html-demo";
 root.append(frame);document.body.append(root);
 const send=vi.spyOn(frame.contentWindow!,"postMessage");
 const w=mount(CourseAssetLearningView,{props:{topic,sourceRoot:root}});
 cleanup.push(()=>{w.unmount();root.remove();});
 return {w,frame,send,receive:async(data:unknown,source:Window|null=frame.contentWindow)=>{window.dispatchEvent(new MessageEvent("message",{data,source}));await flushPromises();},
  open:async()=>{await flushPromises();expect(w.get(".asset-entry").attributes("aria-expanded")).toBe("true");}};
}
describe("real course assets retain the original lesson boundary",()=>{
 it('keeps bridge results gated, masks the first arrival frame and forwards only original actions',async()=>{
  const s:BridgeAssetState&{type:string}={type:COURSE_ASSET_STATE,topic:'bridge',visible:true,mode:'same',limit:3,
   inside:{SN:[],NS:[]},owner:null,bridge:1,slots:{SN:3,NS:3},seq:0,notice:'已重来：桥上空无一人。'};
  const {w,receive,open,send}=setup('bridge');await receive({...s,visible:false});await open();
  expect(w.find('[data-real-asset]').exists()).toBe(false);await receive(s);
  const scene=()=>w.findComponent({name:'MockCourseAsset3D'});
  const occupied:typeof s={...s,inside:{SN:[1],NS:[]},owner:'SN',bridge:0,slots:{SN:2,NS:3},seq:1,notice:'南→北行人1入桥。'};
  await receive(occupied);expect(w.get('.asset-step').text()).not.toContain('桥上总人数 1');
  scene().vm.$emit('bridge-playback',{key:bridgeAssetKey(occupied),kind:'enter',direction:'SN',walker:1,counts:{SN:1,NS:0},owner:'SN',bridge:0});await flushPromises();
  expect(w.get('.asset-step').text()).toContain('南→北 入桥');expect(w.text()).not.toContain('南→北行人1入桥。');
  scene().vm.$emit('bridge-playback',null);await flushPromises();expect(w.get('.asset-step').text()).toContain('桥上总人数 1');
  await receive({...occupied,notice:'必须等待。'});expect(w.get('.asset-step').text()).toContain('桥上总人数 1');
  expect(w.text()).toContain('必须等待。');
  scene().vm.$emit('bridge-playback',{key:'stale',kind:'exit',direction:'SN',walker:1,counts:{SN:1,NS:0},owner:'SN',bridge:0});await flushPromises();
  expect(w.get('.asset-step').text()).toContain('桥上总人数 1');
  await w.findAll('button').find(b=>b.text()==='北→南 入桥')!.trigger('click');
  expect(send).toHaveBeenLastCalledWith({type:COURSE_ASSET_CONTROL,topic:'bridge',action:'enterNS'},'*');
  await w.get('.bridge-limit select').setValue('5');await w.findAll('button').find(b=>b.text()==='应用N并重来')!.trigger('click');
  expect(send).toHaveBeenLastCalledWith({type:COURSE_ASSET_CONTROL,topic:'bridge',action:'N5'},'*');
  await receive({...s,visible:false});expect(w.find('[data-real-asset]').exists()).toBe(false);
 });
 it('keeps linking gated and avoids announcing the loaded destination during animation',async()=>{
  const s={type:COURSE_ASSET_STATE,topic:'linking-modes',visible:true,mode:'static',step:2,totalSteps:3,
   linkedTargets:['B','C'],residentModules:['A','B','C'],loadedUnits:9,loadCounts:{A:1,B:1,C:1},completed:false};
  const {w,receive,open,send}=setup('linking-modes');await receive({...s,visible:false});await open();
  expect(w.find('[data-real-asset]').exists()).toBe(false);expect(w.text()).not.toContain('已装入 9');
  await receive(s);send.mockClear();const scene=()=>w.findComponent({name:'MockCourseAsset3D'});
  scene().vm.$emit('linking-playback',{mode:'static',step:2,kind:'load',modules:['A','B','C']});await flushPromises();
  expect(w.get('.asset-step').text()).toContain('装入：A、B、C');expect(w.text()).not.toContain('已装入 9');
  expect(scene().props('state')).toMatchObject({loadedUnits:9});expect(send).not.toHaveBeenCalled();
  scene().vm.$emit('linking-playback',null);await flushPromises();expect(w.get('.asset-step').text()).toContain('已装入 9');
  scene().vm.$emit('linking-playback',{mode:'runtime',step:2,kind:'load',modules:['B']});await flushPromises();
  expect(w.get('.asset-step').text()).toContain('已装入 9');
  await receive({...s,step:1,residentModules:[],loadedUnits:0,loadCounts:{A:0,B:0,C:0}});
  scene().vm.$emit('linking-playback',null);await flushPromises();
  await receive(s);expect(w.get('.asset-step').text()).not.toContain('已装入 9');
  scene().vm.$emit('linking-playback',{mode:'static',step:2,kind:'load',modules:['A','B','C']});await flushPromises();
  expect(w.get('.asset-step').text()).toContain('装入：A、B、C');
  scene().vm.$emit('linking-playback',null);await flushPromises();expect(w.get('.asset-step').text()).toContain('已装入 9');
  await w.findAll('button').find(b=>b.text()==='运行时')!.trigger('click');
  expect(send).toHaveBeenLastCalledWith({type:COURSE_ASSET_CONTROL,topic:'linking-modes',action:'runtime'},'*');
  await receive({...s,visible:false});expect(w.find('[data-real-asset]').exists()).toBe(false);
 });
 it('presents page-in arrival without altering the source ready state or exposing it before judgement',async()=>{
  const s={type:COURSE_ASSET_STATE,topic:'page-fault-interrupt',visible:true,mode:'single',step:3,totalSteps:5,
    pc:100,savedPC:100,pageFaults:1,processState:'就绪',residentPages:['A'],retried:0,completed:false,
    cpuPhase:'I/O完成通知已处理，等待调度',phase:'ready',activePage:'A'};
  const {w,receive,open,send}=setup('page-fault-interrupt');await receive({...s,visible:false});await open();
  expect(w.find('[data-real-asset]').exists()).toBe(false);expect(w.text()).not.toContain('保存返回PC');
  await receive(s);send.mockClear();const scene=()=>w.findComponent({name:'MockCourseAsset3D'});
  scene().vm.$emit('fault-playback',{mode:'single',step:3,page:'A'});await flushPromises();
  expect(w.get('.asset-step').text()).toContain('P：阻塞 · 已驻留 无');expect(scene().props('state')).toMatchObject({processState:'就绪',residentPages:['A']});
  expect(send).not.toHaveBeenCalled();scene().vm.$emit('fault-playback',null);await flushPromises();
  expect(w.get('.asset-step').text()).toContain('P：就绪 · 已驻留 A');
  scene().vm.$emit('fault-playback',{mode:'double',step:3,page:'A'});await flushPromises();
  expect(w.get('.asset-step').text()).toContain('P：就绪');
  await w.findAll('button').find(b=>b.text()==='外部中断')!.trigger('click');
  expect(send).toHaveBeenLastCalledWith({type:COURSE_ASSET_CONTROL,topic:'page-fault-interrupt',action:'external'},'*');
  expect(w.get('.asset-step').text()).toContain('PC 100');
  await receive({...s,visible:false});expect(w.find('[data-real-asset]').exists()).toBe(false);
 });
 it("opens automatically and waits for a valid current-frame snapshot",async()=>{
  const {w,receive,open}=setup();await receive(part,window);expect(w.find("[data-real-asset]").exists()).toBe(false);
  await open();expect(w.text()).toContain("正在打开");await receive(part);
  expect(w.get("[data-real-asset] span").text()).toBe("partition-homework");
  await w.get(".asset-entry").trigger("click");expect(w.find("[data-real-asset]").exists()).toBe(false);
 });
 it("does not advance a legacy frame that reports an unavailable model",async()=>{
  const {w,receive,open,send}=setup();await receive(part);await open();send.mockClear();
  const next=()=>w.findAll("button").find(b=>b.text()==="下一事件 →")!;
  expect(next().attributes("disabled")).toBeDefined();await next().trigger("click");expect(send).not.toHaveBeenCalled();
  await receive({...part,visible:true});await next().trigger("click");
  expect(send).toHaveBeenLastCalledWith({type:COURSE_ASSET_CONTROL,topic:"partition-homework",action:"next"},"*");
 });
 it("forwards buffer actions instead of calculating or persisting its own queue",async()=>{
  const {w,receive,open,send}=setup("buffering-basics");await receive(buffer);await open();send.mockClear();
  await w.findAll("button").find(b=>b.text()==="CPU发送")!.trigger("click");
  expect(send).toHaveBeenLastCalledWith({type:COURSE_ASSET_CONTROL,topic:"buffering-basics",action:"send"},"*");
  expect(w.get(".asset-step").text()).toContain("CPU已发送 0 / 6");
  await receive({...buffer,step:1,produced:2,queue:[1,2],lastAction:"send"});
  expect(w.get(".asset-step").text()).toContain("CPU已发送 2 / 6");
 });
 it("falls back without removing or changing the original iframe",async()=>{
  const {w,frame,receive,open}=setup();await receive(part);await open();
  await w.get("[data-real-asset] button").trigger("click");
  expect(w.get(".asset-message").text()).toContain("二维图解");expect(frame.isConnected).toBe(true);
  expect(w.find("[data-real-asset]").exists()).toBe(false);
 });
 it("hides paging geometry in segment mode, and shows the physical result only at the final step",async()=>{
  const {w,receive,open,send}=setup("address-homework");await receive(paging);await open();
  expect(w.get(".asset-step").text()).toContain("页 1 → 框 4 · 偏移 50 B");expect(w.text()).not.toContain("16434");
  await receive({...paging,step:4,result:16434});expect(w.get(".asset-step").text()).toContain("物理地址 16434 B");
  await receive({...paging,mode:"segment",step:0,paging:null});expect(w.find('[data-real-asset]').exists()).toBe(false);
  await w.findAll('button').find(b=>b.text()==='第2题：分页')!.trigger('click');
  expect(send).toHaveBeenLastCalledWith({type:COURSE_ASSET_CONTROL,topic:'address-homework',action:'paging'},'*');
  await receive({...paging,step:0});expect(w.find('[data-real-asset]').exists()).toBe(true);expect(w.text()).not.toContain('偏移 50');
 });
 it('keeps linked lookup and reading separate, without inventing I/O locally',async()=>{
  const {w,receive,open,send}=setup('file-linked');await receive(linked);await open();
  const button=(name:string)=>w.findAll('button').find(b=>b.text()===name)!;
  expect(button('读取目标块').attributes('disabled')).toBeDefined();
  await button('沿表下一块').trigger('click');expect(send).toHaveBeenLastCalledWith({type:COURSE_ASSET_CONTROL,topic:'file-linked',action:'next'},'*');
  expect(w.get('.asset-step').text()).toContain('磁盘I/O 0 次');
  await receive({...linked,traceIndex:3,currentPhysical:4,diskReads:1});expect(button('读取目标块').attributes('disabled')).toBeUndefined();
  await button('读取目标块').trigger('click');expect(send).toHaveBeenLastCalledWith({type:COURSE_ASSET_CONTROL,topic:'file-linked',action:'read'},'*');
  await receive({...linked,traceIndex:3,currentPhysical:4,diskReads:2,targetRead:true});expect(button('读取目标块').attributes('disabled')).toBeDefined();
 });
 it('does not reveal derived linked answers or hierarchy copy rules before the original judgement',async()=>{
  const a=setup('file-linked');await a.receive({...linked,visible:false});await a.open();
  expect(a.w.find('[data-real-asset]').exists()).toBe(false);expect(a.w.text()).not.toContain('44');
  const b=setup('storage-hierarchy');await b.receive({...hierarchy,visible:false});await b.open();
  expect(b.w.find('[data-real-asset]').exists()).toBe(false);expect(b.w.text()).not.toContain('原层副本保留');
  await b.receive(hierarchy);expect(b.w.find('[data-real-asset]').exists()).toBe(true);
 });
 it('waits for the original hierarchy response after selecting cache hit',async()=>{
  const {w,receive,open,send}=setup('storage-hierarchy');await receive(hierarchy);await open();
  await w.findAll('button').find(b=>b.text()==='缓存命中')!.trigger('click');
  expect(send).toHaveBeenLastCalledWith({type:COURSE_ASSET_CONTROL,topic:'storage-hierarchy',action:'hit'},'*');
  expect(w.get('.asset-step').text()).toContain('第 0 / 3 步');
  await receive({...hierarchy,mode:'hit',step:1,route:['cache','register'],residentLevels:['disk','memory','cache','register'],cpuReady:true});
  expect(w.get('.asset-step').text()).toContain('第 1 / 1 步 · CPU已取到D：是');
  expect(w.findAll('button').find(b=>b.text()==='下一步 →')!.attributes('disabled')).toBeDefined();
 });
 it('presents an in-flight copy without claiming early CPU arrival or changing the lesson snapshot',async()=>{
  const {w,receive,open,send}=setup('storage-hierarchy');
  const complete={...hierarchy,step:3,residentLevels:['disk','memory','cache','register'],cpuReady:true};
  await receive(complete);await open();send.mockClear();
  const scene=()=>w.findComponent({name:'MockCourseAsset3D'});
  scene().vm.$emit('copy-playback',{mode:'first',step:3,target:'register'});await flushPromises();
  expect(w.get('.asset-step').text()).toContain('复制D：Cache → 寄存器');
  expect(w.get('.asset-step').text()).not.toContain('CPU已取到D：是');
  expect(scene().props('state')).toMatchObject({step:3,cpuReady:true});expect(send).not.toHaveBeenCalled();
  scene().vm.$emit('copy-playback',null);await flushPromises();
  expect(w.get('.asset-step').text()).toContain('CPU已取到D：是');
  scene().vm.$emit('copy-playback',{mode:'first',step:3,target:'register'});await flushPromises();
  await receive({...hierarchy,mode:'hit',step:0,route:['cache','register'],residentLevels:['disk','memory','cache']});
  expect(w.get('.asset-step').text()).toContain('第 0 / 1 步 · CPU已取到D：否');
  scene().vm.$emit('copy-playback',{mode:'first',step:3,target:'register'});await flushPromises();
  expect(w.get('.asset-step').text()).not.toContain('复制D');
  await w.get('.asset-entry').trigger('click');await w.get('.asset-entry').trigger('click');await open();
  expect(w.get('.asset-step').text()).not.toContain('复制D');
 });
 it('selects a picked thread through the original owner and never increments its own counters',async()=>{
  const {w,receive,open,send}=setup('process-thread');await receive({...processState,visible:false});await open();
  expect(w.find('[data-real-asset]').exists()).toBe(false);
  await receive(processState);send.mockClear();
  const scene=w.findComponent({name:'MockCourseAsset3D'});
  scene.vm.$emit('lesson-action','P2');await flushPromises();
  expect(send).toHaveBeenLastCalledWith({type:COURSE_ASSET_CONTROL,topic:'process-thread',action:'P2'},'*');
  expect(w.get('.asset-step').text()).toContain('当前线程 P1 · PC 0');
  send.mockClear();scene.vm.$emit('lesson-action','reset');await flushPromises();expect(send).not.toHaveBeenCalled();
  await w.findAll('button').find(b=>b.text()==='共享值 +1')!.trigger('click');
  expect(send).toHaveBeenLastCalledWith({type:COURSE_ASSET_CONTROL,topic:'process-thread',action:'write'},'*');
  expect(w.get('.asset-step').text()).toContain('共享数据 0');
  await receive({...processState,step:1,selected:'P2',processes:{...processState.processes,P:{...processState.processes.P,shared:1}}});
  expect(w.get('.asset-step').text()).toContain('当前线程 P2 · PC 0 · 自己的栈值 0 · 共享数据 1');
 });
 it('uses only matching I/O playback for arrival counts and forwards mode changes to the lesson',async()=>{
  const {w,receive,open,send}=setup('io-control');await receive(ioState);await open();send.mockClear();
  const scene=w.findComponent({name:'MockCourseAsset3D'});
  scene.vm.$emit('io-playback',{mode:'dma',step:3,delivered:0});await flushPromises();
  expect(w.get('.asset-step').text()).toContain('内存 0 / 4');
  expect(scene.props('state')).toMatchObject({transferred:4});expect(send).not.toHaveBeenCalled();
  scene.vm.$emit('io-playback',null);await flushPromises();expect(w.get('.asset-step').text()).toContain('内存 4 / 4');
  scene.vm.$emit('io-playback',{mode:'interrupt',step:3,delivered:0});await flushPromises();
  expect(w.get('.asset-step').text()).toContain('内存 4 / 4');
  await w.findAll('button').find(b=>b.text()==='中断控制')!.trigger('click');
  expect(send).toHaveBeenLastCalledWith({type:COURSE_ASSET_CONTROL,topic:'io-control',action:'interrupt'},'*');
  expect(w.get('.asset-step').text()).toContain('CPU：做其他工作');
 });
});
