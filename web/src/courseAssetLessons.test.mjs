import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { JSDOM } from "jsdom";
import { afterEach, describe, expect, it } from "vitest";
import { COURSE_ASSET_CONTROL, COURSE_ASSET_STATE, parseCourseAssetState } from "./courseAssetBridge";
const opened=[];
afterEach(()=>opened.splice(0).forEach(dom=>dom.window.close()));
function lesson(file,topic){
 const messages=[],parent={postMessage:value=>messages.push(value)};
 const dom=new JSDOM(readFileSync(resolve('src/assets/lesson-demos/per-lesson',file),'utf8'),{runScripts:'dangerously',pretendToBeVisual:true,
  beforeParse(w){Object.defineProperty(w,'parent',{value:parent});w.matchMedia=()=>({matches:false,addEventListener(){}});w.ResizeObserver=class{observe(){}};}});
 opened.push(dom);const click=selector=>dom.window.document.querySelector(selector).click();
 return {click,latest:()=>messages.filter(v=>v.type===COURSE_ASSET_STATE).at(-1),
  set:(selector,value)=>{dom.window.document.querySelector(selector).value=value;},
  check:(selector,checked)=>{const el=dom.window.document.querySelector(selector);el.checked=checked;el.dispatchEvent(new dom.window.Event('change'));},
  reveal:()=>{click('[data-answer]');click('#q-submit');click('#q-show-steps');},
  send:(action,source=parent)=>dom.window.dispatchEvent(new dom.window.MessageEvent('message',{source,data:{type:COURSE_ASSET_CONTROL,topic,action}}))};
}
describe('true 3D scenes use original lesson operations',()=>{
 it('retains all three original bridge rules, rejected attempts and bounded N without adding a waiting queue',async()=>{
  const p=lesson('final-bridge-guided-r1.html','bridge');
  p.send('enterSN');expect(p.latest()).toMatchObject({visible:false,inside:{SN:[],NS:[]},seq:0});
  p.reveal();await Promise.resolve();p.send('enterSN',{});expect(p.latest().seq).toBe(0);
  p.send('enterSN');p.send('enterSN');p.send('enterNS');
  expect(p.latest()).toMatchObject({inside:{SN:[1],NS:[]},bridge:0,owner:'SN',seq:1});
  p.send('exitSN');expect(p.latest()).toMatchObject({inside:{SN:[],NS:[]},bridge:1,owner:null});
  p.send('enterNS');expect(p.latest()).toMatchObject({inside:{SN:[],NS:[2]},seq:2});p.send('N5');expect(p.latest().limit).toBe(3);
  for(const mode of ['same','asym'])for(const n of [1,2,3,4,5])for(const dir of ['SN','NS']){
    p.send(mode);p.send('N'+n);const cap=mode==='asym'&&dir==='NS'?1:n,other=dir==='SN'?'NS':'SN';
    for(let i=0;i<cap+1;i++)p.send('enter'+dir);p.send('enter'+other);
    let s=p.latest();expect(parseCourseAssetState(s,'bridge')).not.toBeNull();
    expect(s.inside[dir]).toHaveLength(cap);expect(s.inside[other]).toEqual([]);expect(s.seq).toBe(cap);expect(s.bridge).toBe(0);
    for(const bad of ['0','6','1.5','']){p.set('#limit',bad);p.click('#apply');expect(p.latest()).toMatchObject({limit:n,inside:s.inside,seq:cap});}
    p.send('N0');expect(p.latest().limit).toBe(n);
    for(let i=0;i<cap;i++){
      p.send('exit'+dir);s=p.latest();expect(s.bridge).toBe(i===cap-1?1:0);expect(s.owner).toBe(i===cap-1?null:dir);
    }
    expect(s.inside).toEqual({SN:[],NS:[]}); // Rejected arrivals did not queue or enter later.
    p.send('enter'+other);expect(p.latest().inside[other]).toEqual([cap+1]);
  }
  p.send('reset');p.send('next');expect(p.latest().seq).toBe(0);
  p.click('#q-retry');await Promise.resolve();expect(p.latest()).toMatchObject({visible:false,mode:'one',inside:{SN:[],NS:[]}});
 });
 it('keeps linking distinct from loading and never loads B twice or unused C at runtime',async()=>{
  const p=lesson('school-final-linking-modes-guided-r1.html','linking-modes');
  p.send('runtime');p.send('next');expect(p.latest()).toMatchObject({visible:false,mode:'static',step:0});
  p.reveal();await Promise.resolve();p.send('next',{});expect(p.latest().step).toBe(0);
  const expected={static:[[[],[],0],[['B','C'],[],0],[['B','C'],['A','B','C'],9],[['B','C'],['A','B','C'],9]],
   load:[[[],[],0],[['B','C'],['A','B','C'],9],[['B','C'],['A','B','C'],9]],
   runtime:[[[],[],0],[[],['A'],4],[['B'],['A','B'],7],[['B'],['A','B'],7]]};
  for(const [mode,rows]of Object.entries(expected)){
   p.send(mode);
   for(let step=0;step<rows.length;step++){
    if(step)p.send('next');const s=p.latest();
    expect(parseCourseAssetState(s,'linking-modes')).not.toBeNull();
    expect([s.linkedTargets,s.residentModules,s.loadedUnits]).toEqual(rows[step]);
    expect(s.completed).toBe(step===rows.length-1);
    expect(s.loadCounts).toEqual(Object.fromEntries(['A','B','C'].map(m=>[m,Number(s.residentModules.includes(m))])));
    expect(s).not.toHaveProperty('history');
   }
   p.send('next');expect(p.latest().step).toBe(rows.length-1);
   p.send('previous');expect(p.latest().step).toBe(rows.length-2);p.send('reset');expect(p.latest().loadedUnits).toBe(0);
  }
  p.send('finish');expect(p.latest().step).toBe(0);
  p.click('#q-retry');await Promise.resolve();expect(p.latest()).toMatchObject({visible:false,mode:'static',step:0});
 });
 it('retains the instruction until success and separates page-in, readiness, dispatch and external interrupts',async()=>{
  const p=lesson('school-final-page-fault-interrupt-guided-r1.html','page-fault-interrupt');
  p.send('next');expect(p.latest()).toMatchObject({visible:false,step:0,pc:100});
  p.reveal();await Promise.resolve();p.send('next',{});expect(p.latest().step).toBe(0);
  const phases={single:['start','fault','io','ready','retry','complete'],
    double:['start','fault','io','ready','retry','fault','io','ready','retry','complete'],
    external:['start','boundary','external','complete']};
  for(const [mode,expected]of Object.entries(phases)){
    p.send(mode);
    for(let i=0;i<expected.length;i++){
      if(i)p.send('next');const s=p.latest();
      expect(parseCourseAssetState(s,'page-fault-interrupt')).not.toBeNull();expect(s.phase).toBe(expected[i]);
      if(mode!=='external'&&i<expected.length-1)expect(s.pc).toBe(100);
      if(s.phase==='ready')expect(s).toMatchObject({processState:'就绪',retried:i===3?0:1,pc:100});
      if(mode==='double'&&i===7)expect(s.residentPages).toEqual(['A','B']);
      if(mode==='external')expect(s).toMatchObject({pageFaults:0,residentPages:[],retried:0,processState:'运行'});
    }
    expect(p.latest()).toMatchObject({pc:104,completed:true,savedPC:mode==='external'?104:100});
    p.send('next');expect(p.latest().step).toBe(expected.length-1);
    p.send('previous');expect(p.latest().completed).toBe(false);p.send('reset');expect(p.latest()).toMatchObject({step:0,pc:100,savedPC:null});
  }
  p.click('#q-retry');await Promise.resolve();expect(p.latest()).toMatchObject({visible:false,step:0});
 });
 it('does not bypass judgement or alter the partition math',async()=>{
  const p=lesson('school-final-partition-homework-guided-r1.html','partition-homework');
  expect(p.latest()).toMatchObject({step:0,visible:false});p.send('next');expect(p.latest().step).toBe(0);
  p.reveal();await Promise.resolve();p.send('next',{});expect(p.latest().step).toBe(0);
  for(let i=0;i<5;i++)p.send('next');
  expect(parseCourseAssetState(p.latest(),'partition-homework')).toMatchObject({step:5,segments:[
   {kind:'OS',start:0,end:126},{kind:'free',start:126,end:376},{kind:'J2',start:376,end:432},{kind:'free',start:432,end:512}]});
  p.send('finish');expect(p.latest().step).toBe(7);p.send('previous');expect(p.latest().step).toBe(6);
  p.click('#q-retry');await Promise.resolve();expect(p.latest()).toMatchObject({step:0,visible:false});
 });
 it('passes only accepted buffer operations as animation causes',async()=>{
  const p=lesson('school-final-buffering-basics-guided-r1.html','buffering-basics');
  p.send('send');expect(p.latest().produced).toBe(0);p.reveal();await Promise.resolve();
  p.send('consume');expect(p.latest()).toMatchObject({queue:[],waiting:'empty',lastAction:null});
  p.send('send');p.send('send');expect(p.latest()).toMatchObject({queue:[1,2,3,4],lastAction:'send'});
  p.send('send');expect(p.latest()).toMatchObject({queue:[1,2,3,4],waiting:'full',lastAction:null});
  p.send('consume');expect(parseCourseAssetState(p.latest(),'buffering-basics')).toMatchObject({queue:[2,3,4],lastAction:'consume'});
  p.send('unbuffered');p.send('send');p.send('send');expect(p.latest()).toMatchObject({capacity:1,queue:[1],lastAction:null});
  p.send('reset');expect(p.latest()).toMatchObject({queue:[],produced:0,consumed:0});
 });
 it('keeps paging computation and the segmentation exit in the original HTML',async()=>{
  const p=lesson('school-final-address-homework-guided-r1.html','address-homework');
  expect(p.latest()).toMatchObject({visible:false,step:0,result:null});p.send('next');expect(p.latest().step).toBe(0);
  p.reveal();await Promise.resolve();p.send('next',{});expect(p.latest().step).toBe(0);
  p.send('next');p.send('next');
  expect(parseCourseAssetState(p.latest(),'address-homework')).toMatchObject({step:2,paging:{page:1,offset:50},result:null});
  p.send('next');expect(p.latest()).toMatchObject({step:3,result:null});
  p.send('finish');expect(p.latest()).toMatchObject({step:4,result:16434});
  p.send('previous');expect(p.latest()).toMatchObject({step:3,result:null});
  p.click('[data-mode="segment"]');p.send('finish');
  expect(parseCourseAssetState(p.latest(),'address-homework')).toMatchObject({mode:'segment',paging:null,result:null});
  p.send('paging');expect(p.latest()).toMatchObject({mode:'paging',step:0,result:null});
  p.send('finish');p.click('#q-retry');await Promise.resolve();expect(p.latest()).toMatchObject({visible:false,step:0,result:null});
 });
 it('follows the original linked table without charging data reads for every pointer',async()=>{
  const p=lesson('school-file-linked-guided-r1.html','file-linked');
  expect(p.latest()).toMatchObject({visible:false,traceIndex:-1});p.send('next');expect(p.latest().traceIndex).toBe(-1);
  p.reveal();await Promise.resolve();p.send('read');expect(p.latest().targetRead).toBe(false);
  for(let i=0;i<4;i++)p.send('next');
  expect(parseCourseAssetState(p.latest(),'file-linked')).toMatchObject({traceIndex:3,currentPhysical:4,byteInBlock:44,diskReads:1,targetRead:false});
  p.send('read');expect(p.latest()).toMatchObject({diskReads:2,targetRead:true});p.send('read');expect(p.latest().diskReads).toBe(2);
  p.check('#table-resident',true);for(let i=0;i<4;i++)p.send('next');p.send('read');expect(p.latest()).toMatchObject({diskReads:1,targetRead:true});
  p.set('#byte-offset','2560');p.click('#apply-offset');expect(p.latest().offset).toBe(1580);
  p.set('#byte-offset','2559');p.click('#apply-offset');for(let i=0;i<5;i++)p.send('next');
  expect(p.latest()).toMatchObject({offset:2559,targetLogical:4,currentPhysical:10,byteInBlock:511});
  p.send('reset');expect(p.latest()).toMatchObject({offset:1580,traceIndex:-1,diskReads:0,tableResident:false});
  p.click('#q-retry');await Promise.resolve();expect(p.latest().visible).toBe(false);
 });
 it('copies D through the original levels and preserves copies on both paths',async()=>{
  const p=lesson('school-final-storage-hierarchy-guided-r1.html','storage-hierarchy');
  p.send('next');expect(p.latest()).toMatchObject({visible:false,step:0,residentLevels:['disk']});
  p.reveal();await Promise.resolve();p.send('next',{});expect(p.latest().step).toBe(0);
  p.send('next');expect(p.latest().residentLevels).toEqual(['disk','memory']);p.send('next');p.send('next');
  expect(parseCourseAssetState(p.latest(),'storage-hierarchy')).toMatchObject({step:3,cpuReady:true,residentLevels:['disk','memory','cache','register']});
  p.send('previous');expect(p.latest()).toMatchObject({cpuReady:false,residentLevels:['disk','memory','cache']});
  p.send('hit');expect(p.latest()).toMatchObject({step:0,route:['cache','register'],residentLevels:['disk','memory','cache']});
  p.send('next');expect(p.latest()).toMatchObject({step:1,cpuReady:true,residentLevels:['disk','memory','cache','register']});
  p.send('first');expect(p.latest()).toMatchObject({step:0,residentLevels:['disk']});p.click('#q-retry');await Promise.resolve();expect(p.latest().visible).toBe(false);
 });
 it('keeps process shared resources and each private execution state with their original owner',async()=>{
  const p=lesson('school-final-process-thread-guided-r1.html','process-thread');
  p.send('write');expect(p.latest()).toMatchObject({visible:false,step:0});
  p.reveal();await Promise.resolve();p.send('write',{});expect(p.latest().step).toBe(0);
  p.send('write');p.send('P2');
  expect(p.latest().processes.P.shared).toBe(1);expect(p.latest().processes.Q.shared).toBe(0);
  p.send('stack');p.send('run');
  expect(parseCourseAssetState(p.latest(),'process-thread')).toMatchObject({step:3,selected:'P2',
    processes:{P:{shared:1,threads:{P1:{pc:0,stack:0},P2:{pc:1,stack:1}}},Q:{shared:0}}});
  p.send('Q1');expect(p.latest().step).toBe(3);p.send('write');
  expect(p.latest().processes.P.shared).toBe(1);expect(p.latest().processes.Q.shared).toBe(1);
  p.send('reset');expect(p.latest()).toMatchObject({step:0,selected:'P1'});
  p.click('#q-retry');await Promise.resolve();expect(p.latest().visible).toBe(false);
 });
 it('follows all four original I/O sequences without turning an interrupt into DMA',async()=>{
  const p=lesson('school-final-io-control-guided-r1.html','io-control');
  p.send('next');expect(p.latest()).toMatchObject({visible:false,step:0,transferred:0});
  p.reveal();await Promise.resolve();
  const counts={direct:[0,0,0,0,1,2,3,4,4],interrupt:[0,0,0,0,1,2,3,4,4],dma:[0,0,0,4,4,4],channel:[0,0,2,4,4,4]};
  for(const [mode,expected]of Object.entries(counts)){
   p.send(mode);expect(p.latest()).toMatchObject({mode,step:0,transferred:0});
   for(let step=1;step<expected.length;step++){
    p.send('next');const s=p.latest();expect(s.step).toBe(step);expect(s.transferred).toBe(expected[step]);
    expect(parseCourseAssetState(s,'io-control')).not.toBeNull();
    if(mode==='interrupt'&&step===4)expect(s).toMatchObject({transferBy:'CPU',notification:'已收到通知'});
    if(mode==='dma'&&step===3)expect(s).toMatchObject({cpuState:'做其他工作',transferBy:'DMA控制器'});
    if(mode==='dma'&&step===4)expect(s).toMatchObject({cpuState:'处理完成',notification:'完成中断'});
   }
   expect(p.latest().completed).toBe(true);p.send('next');expect(p.latest().step).toBe(expected.length-1);
   p.send('previous');expect(p.latest().completed).toBe(false);p.send('reset');expect(p.latest().step).toBe(0);
  }
  p.click('#q-retry');await Promise.resolve();expect(p.latest().visible).toBe(false);
 });
});
