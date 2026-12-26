import {describe,expect,it} from "vitest";
import {readCoach,readRefs,isProblem,type Problem} from "./coach";
import {buildPlan} from "./studyPlan";
import type {LearningNextAction, LearningRecord} from "./api";

const problem:Problem={kind:"replacement",algorithm:"FIFO",references:[1],frame_count:1};
const rows=[{reference:1,hit:false,evicted:null,frames:[1],faults:1}];
const events=[{event:"trace",algorithm:"FIFO",rows},{event:"compare",algorithm:"LRU",rows,split:null},
  {event:"decision",correct:true,action:"stop",expected:"empty",concept:"KP-05-024",observation:"缺页",hint:"空位",rule:"装入",next:null}];
function wire(items:unknown[]){
  const bytes=new TextEncoder().encode(items.map(event=>JSON.stringify(event)+"\n").join(""));
  return new ReadableStream<Uint8Array>({start(controller){ for(const b of bytes)controller.enqueue(new Uint8Array([b]));controller.close(); }});
}
describe("verified coaching",()=>{
  it("reassembles split unicode frames in order",async()=>{
    const seen:unknown[]=[];await readCoach(wire(events),problem,e=>seen.push(e));expect(seen).toEqual(events);
  });
  it("rejects truncated, foreign, malformed and unordered traces",async()=>{
    for(const sequence of [events.slice(0,2),events.slice(1),[...events,events[0]],
      [{...events[0],rows:[{...rows[0],reference:9}]},...events.slice(1)]])
      await expect(readCoach(wire(sequence),problem,()=>{})).rejects.toThrow();
  });
  it("requires explicit numeric conditions",()=>{
    expect(readRefs("1 → 2、3 1，4")).toEqual([1,2,3,1,4]);
    for(const s of ["","1 ? 3","1 -2 3","1.2","1234567",Array(65).fill("1").join(" ")])expect(readRefs(s)).toEqual([]);
    expect(isProblem({...problem,frame_count:9})).toBe(false);
  });
});
const first:LearningNextAction={kind:"continue",title:"读课",reason:"学习位置",target_url:"/learn/points/one?courseId=os"};
const data={course_id:"os",summary:{open_wrong_question_count:2},lesson_practice:[],
  weak_points:[{open_wrong_question_count:1,target_url:"/learn/points/two?courseId=os",knowledge_point_name:"分页"}]} as unknown as LearningRecord;
it("different evidence changes the action, priority and time without writing a grade",()=>{
  const before=JSON.stringify(data);
  expect(buildPlan(data,first,5,false)[0].title).toContain("分页");
  expect(buildPlan(data,first,5,false,0)[0].title).toBe("读课");
  expect(buildPlan(data,first,5,false,2)[0].title).toBe("闭卷自查");
  expect(buildPlan(data,first,10,true)[0].title).toBe("读课");
  expect(buildPlan(data,{...first,kind:"resume"},20,false)).toHaveLength(1);
  expect(buildPlan(data,first,20,false).reduce((s,x)=>s+x.minutes,0)).toBe(20);
  expect(JSON.stringify(data)).toBe(before);
});
it("adapts to new transfer and recall evidence without changing stored order",()=>{
  const r:LearningRecord={...data,lesson_practice:[{knowledge_point_source_id:"a",title:"访存",target_url:"/learn/points/p?courseId=os",completed_count:2,independent_transfer_count:1,delayed_review_count:0}],
    weak_points:[...data.weak_points,{...data.weak_points[0],target_url:"/learn/points/b?courseId=os",knowledge_point_name:"互斥",open_wrong_question_count:2}]};
  expect(buildPlan(r,first,5,false)[0].title).toContain("互斥");
  expect(r.weak_points[0].knowledge_point_name).toBe("分页");
  expect(buildPlan(r,first,5,false,2)[0].title).toContain("换个条件");
  r.lesson_practice![0].delayed_review_count=1;
  expect(buildPlan(r,first,5,false,2)[0].title).toBe("闭卷自查");
});
it("does not follow off-course actions and deduplicates steps",()=>{
  for(const path of ["https://example.org/", "/learn/points/a?courseId=other","/learn/points/a?courseId=os&courseId=x","/learn/../other?courseId=os",data.weak_points[0].target_url]){
    const plan=buildPlan(data,{...first,target_url:path},20,false);
    expect(plan).toHaveLength(2);expect(plan.every(s=>s.url.startsWith("/learn/")&&s.url.endsWith("courseId=os"))).toBe(true);
  }
});
