import {it,expect} from "vitest";
import {boundary} from "./scheduleBoundary";
import {simulate,samples} from "./workTraces";
import {paintRace} from "./cpuRace";

it("rejects inapplicable and ambiguous arrival events",()=>{
 const jobs=simulate("cpu",samples.cpu).jobs!;
 expect(boundary(jobs,0)).toBeUndefined();
 expect(boundary(jobs,4)).toBeUndefined();
 expect(boundary([...jobs,{id:"D",arrival:2,duration:1}],2)).toBeUndefined();
 expect(boundary([{id:"Y",arrival:0,duration:3},{id:"X",arrival:2,duration:1}],2)).toBeUndefined();
});
it("checks minimality against a closed-form oracle across shifted clocks and lengths",()=>{
 for(const offset of [0,7])for(const elapsed of [1,3,5])for(const remainder of [2,4,6,21,90]){
  const total=elapsed+remainder;
  const jobs=[{id:"Z",arrival:offset,duration:total},{id:"P3",arrival:offset+elapsed,duration:1}];
  const test=boundary(jobs,offset+elapsed)!;
  for(const n of [0,1,remainder-1,remainder,remainder+1,total,100,101,1.5]){
   expect(test.check(n)).toBe(!Number.isInteger(n)||n<1||n>100?"invalid":n>=total?"notShorter":n<remainder?"switch":n===remainder?"minimum":"smaller");
  }
 }
});
it("keeps the old and new conditions separate and never mutates the exercise",()=>{
 const jobs=simulate("cpu",samples.cpu).jobs!;
 const orig=JSON.stringify(jobs);
 const root=document.createElement("div");
 paintRace(root,jobs,true,2);
 const choices=root.querySelectorAll(".race-controls button");
 (choices[1] as HTMLButtonElement).click();
 expect(root.textContent).not.toContain("B 只需 4");
 expect(root.textContent).toContain("相同，不抢占");
 (choices[0] as HTMLButtonElement).click();
 expect(root.textContent).toContain("B 只需 4");
 expect(JSON.stringify(jobs)).toBe(orig);
});
