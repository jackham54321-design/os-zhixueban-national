import { describe, expect, it, vi } from "vitest";
import { createCplusFixtures } from "./cplusFixtures";
import curriculum from "../../../scripts/beginner_full_path/data/curriculum.json";

function preview(role:string, scene="sample") {
  return createCplusFixtures(role, scene, {
    origin:"http://127.0.0.1:4207",pathname:"/learn",storage:sessionStorage,
    fetch:vi.fn(async()=>{throw new Error("unexpected network");})
  });
}
describe("local review data",()=>{
  it("loads each beginner reading from its own chapter, including the six process lessons",async()=>{
    const student=preview("student");
    const names=new Set<string>();
    for(const lesson of curriculum.lessons){
      const point=await (await student.fetch("/api/v1/learning/knowledge-points/"+lesson.anchor_id+
        "?path_type=beginner&stage_source_id="+lesson.stage_id)).json();
      expect(point.name).toBe(lesson.title);
      expect(point.teaching_blocks[0].source_id).toContain(lesson.anchor_id);
      names.add(point.name);
    }
    expect(names.size).toBe(64);
  });
  it("keeps preview answers within the same student tab and rejects writes for stale revisions",async()=>{
    const student=preview("student");
    const route="/api/v1/learning/school-final-bank";
    const scope={course_id:"local-school",topic_id:"",practice_mode:"default"};
    const read=route+"/progress?"+new URLSearchParams(scope);
    expect((await preview("teacher").fetch(read)).status).toBe(403);
    const response=await student.fetch(route+"/select",{method:"POST",body:JSON.stringify({...scope,mode:"problem"})});
    const selection=await response.json();
    expect(selection.formal_grading).toBe(false);
    expect(selection.questions[0].prompt.tables).toHaveLength(1);
    const snapshot={question_ids:[selection.questions[0].id],responses:{}};
    const write=()=>student.fetch(route+"/progress",{method:"PUT",body:JSON.stringify({...scope,expected_revision:0,snapshot})});
    expect((await write()).ok).toBe(true);
    expect((await write()).status).toBe(409);
    expect((await (await preview("student").fetch(read)).json()).snapshot).toEqual(snapshot);
    expect((await preview("student","normal").fetch(read)).status).toBe(501);
  });
  const roster="/api/v1/teacher/final-progress?course_id=course-1";
  it("keeps the two synthetic rosters apart and declines unknown classes and student access",async()=>{
    expect((await preview("student").fetch(roster)).status).toBe(403);
    const teacher=preview("teacher");
    expect((await teacher.fetch(roster+"&cohort_code=unknown")).status).toBe(403);
    const one=await (await teacher.fetch(roster)).json();
    const two=await (await teacher.fetch(roster+"&cohort_code="+encodeURIComponent(one.cohorts[1]))).json();
    expect(one.students).toHaveLength(6);
    expect(two.students).toHaveLength(4);
    const all=[...one.students,...two.students];
    expect(new Set(all.map(s=>s.student_reference)).size).toBe(all.length);
    expect(all.every(s=>s.summary.checked_questions<=s.summary.answered_questions)).toBe(true);
    expect((await (await preview("teacher","normal").fetch(roster)).json()).students).toHaveLength(0);
  });
  it("keeps exercise writes in the sample and never forwards a request to an outside service",async()=>{
    const ui=preview("student");
    const path="/api/v1/learning/";
    const response=await ui.fetch(path+"checkpoint-attempts",{method:"POST",body:JSON.stringify({
      path_type:"beginner",knowledge_point_source_id:"DEMO-ONLY",block_source_id:"demo",selected:"B",client_event_id:"demo"
    })});
    expect(response.ok).toBe(true);
    const progress=path+"checkpoint-progress?path_type=beginner&knowledge_point_source_id=DEMO-ONLY";
    expect((await (await preview("student").fetch(progress)).json()).attempts).toHaveLength(1);
    expect((await (await preview("student","normal").fetch(progress)).json()).attempts).toHaveLength(0);
    expect((await ui.fetch(path+"global-qa/ask",{method:"POST"})).status).toBe(503);
    await expect(ui.fetch("https://outside.invalid/")).rejects.toThrow(/external/);
  });
});
