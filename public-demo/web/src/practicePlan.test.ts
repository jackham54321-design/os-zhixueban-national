import {it,expect} from "vitest";
import {planNext} from "./practicePlan";
it("spaces only successful due reviews, resets on a miss and stops after seven days",()=>{
 const day=86400000;
 const a=planNext("SRTF","apply",1,0)!;
 const b=planNext("SRTF","apply",2,a.due,a)!;
 const c=planNext("SRTF","apply",3,b.due,b)!;
 expect([a.due,b.due,c.due]).toEqual([day,4*day,11*day]);
 expect(planNext("SRTF","rebuild",4,b.due,b)?.due).toBe(5*day);
 expect(planNext("SRTF","apply",4,c.due,c)).toBeUndefined();
});

it("rejects stale updates and keeps other subjects intact",async()=>{
 const {appointment,updatePlan}=await import("./practicePlan");
 const a=planNext("PV","apply",1,0)!;
 const b=planNext("PV","rebuild",2,a.due,a)!;
 expect(updatePlan("PV",undefined,a)).toBe(true);
 expect(updatePlan("PV",a,b)).toBe(true);
 expect(updatePlan("PV",a)).toBe(false);
 expect(updatePlan("LOOK",undefined,a)).toBe(false);
 expect(appointment("PV")).toEqual(b);
 expect(updatePlan("PV",b)).toBe(true);
});
