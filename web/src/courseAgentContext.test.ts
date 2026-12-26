import {expect,it} from "vitest";
import type {CheckpointResult} from "./api";
import {offerAfterPractice} from "./courseAgentContext";

const miss:CheckpointResult={event_id:"test",block_source_id:"block",selected:"private response",reflection:"personal reflection",
  correct:false,independent:false,delayed_review_passed:false,practice_role:"transfer",
  hints_used:0,explanation_viewed:false,submitted_at:"2026-12-14T12:00:00Z"};
it("intervenes differently for a first miss, repeated miss, and assisted pass",()=>{
  const moves=[offerAfterPractice(miss,false),offerAfterPractice(miss,true),
    offerAfterPractice({...miss,correct:true,hints_used:1},false)];
  expect(new Set(moves.map(m=>m?.prompt)).size).toBe(3);
  const numeric=offerAfterPractice(miss,false,"物理地址");
  expect(numeric?.prompt).toContain("物理地址");
  expect(JSON.stringify([...moves,numeric])).not.toMatch(/private response|personal reflection/);
});
it("stops when a student is independent and stays quiet on ungraded reflection",()=>{
  expect(offerAfterPractice({...miss,correct:true,independent:true},true)).toBeNull();
  expect(offerAfterPractice({...miss,correct:true,delayed_review_passed:true},true)).toBeNull();
  expect(offerAfterPractice({...miss,correct:null},false)).toBeNull();
});
