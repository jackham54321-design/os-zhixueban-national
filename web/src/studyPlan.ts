import type { LearningNextAction, LearningRecord } from "./api";

type Action = { title:string; reason:string; url:string; minutes:number };
export const goals = ["跟着课程学","先补薄弱点","独立检验"] as const;
export function buildPlan(record: LearningRecord, fallback: LearningNextAction, minutes:number, due:boolean, goal=1) {
  const course=record.course_id, first=record.next_action??fallback;
  const safe=(path:string)=>{
    try{
      if(!path.startsWith("/learn/")||path.includes("\\"))return false;
      const u=new URL(path,"https://study.invalid");
      return u.origin==="https://study.invalid" && u.pathname.startsWith("/learn/") &&
        u.searchParams.getAll("courseId").length===1 && u.searchParams.get("courseId")===course;
    }catch{return false}
  };
  const weak=record.weak_points.filter(p=>p.open_wrong_question_count>0 && safe(p.target_url))
    .sort((a,b)=>b.open_wrong_question_count-a.open_wrong_question_count || b.total_error_count-a.total_error_count)[0];
  const worked=record.lesson_practice?.filter(p=>p.completed_count>0 && safe(p.target_url))??[];
  const practice=worked.find(p=>!p.independent_transfer_count && !p.delayed_review_count);
  const recall=worked.find(p=>p.independent_transfer_count>0 && !p.delayed_review_count);
  const blocks:Omit<Action,"minutes">[]=[];
  const add=(title:string,reason:string,url:string)=>{
    if(safe(url)&&!blocks.some(b=>b.url===url))blocks.push({title,reason,url});
  };
  if(first.kind==="resume" || first.kind==="review" || due || goal===0) add(first.title,first.reason,first.target_url);
  if(goal===2 && practice)add("独立再试 · "+practice.title,
    "这节课有练习记录，暂未记录到独立通过新题。先遮住提示再做一次。",practice.target_url);
  if(goal===2 && !practice && recall)add("换个条件再试 · "+recall.title,
    "你已经独立做过新题。先复述判断依据，再只改一个条件，看看结论会不会变。",recall.target_url);
  if(goal===2 && !practice && !recall && record.summary.open_wrong_question_count>0)
    add("闭卷自查","从错题本里选一道，先复述思路再看解析。","/learn/mistakes?courseId="+encodeURIComponent(course));
  if(weak)add("补一处薄弱点 · "+weak.knowledge_point_name,
    "还有 "+weak.open_wrong_question_count+" 道相关错题。先说出第一处不确定的步骤。",weak.target_url);
  if(practice && goal!==2)add("独立再试 · "+practice.title,
    "做过课内练习，暂未记录到独立通过新题。先合上提示，再尝试。",practice.target_url);
  add(first.title,first.reason,first.target_url);
  if(recall && goal!==2)add("合上讲义回想 · "+recall.title,
    "上次有独立通过新题的记录。这次先说出关键条件，再打开讲义核对。",recall.target_url);
  for(const task of record.next_tasks??[]) {
    if(task.kind==="consolidate_point" || task.kind==="review_weak_point")add(task.title,task.reason,task.target_url);
  }
  if(record.summary.open_wrong_question_count>0)add("错题自查",
    "仍有 "+record.summary.open_wrong_question_count+" 道未解决错题。挑一道，不看答案重做。",
    "/learn/mistakes?courseId="+encodeURIComponent(course));
  const chosen=blocks.slice(0,minutes<=5||first.kind==="resume"?1:minutes<=10?2:3);
  return chosen.map((b,i)=>({...b,minutes:Math.floor(minutes/chosen.length)+(i<minutes%chosen.length?1:0)}));
}
