import {mount} from "@vue/test-utils";
import {expect,it} from "vitest";
import WorkReview from "./WorkReview.vue";
import type {AgentPage} from "../courseAgentContext";

it("keeps a paging draft editable when a byte unit or mapping is ambiguous",async()=>{
  const sheet={kind:"paging" as const,fields:{address:"4099 KB",size:"1",unit:"KB",table:"4:9",work:"4 3 8 9219"}};
  const w=mount(WorkReview,{props:{sheet,owner:"fixture",page:{} as AgentPage,token:""}});
  const address=w.get('textarea[aria-label="逻辑地址（字节）"]');
  const submit=w.get('[type="submit"]');
  expect(w.get('[role="status"]').text()).toContain("按字节");
  expect(address.attributes("aria-describedby")).toBe(w.get('[role="status"]').attributes("id"));
  expect(submit.attributes("disabled")).toBeDefined();
  for(const v of ["4099 b","4099 bits","4099.0","4 099","409? B","999999999999999"]){
    await address.setValue(v);
    expect(submit.attributes("disabled")).toBeDefined();
  }
  await address.setValue("50999");
  expect(w.get('[role="status"]').text()).toContain("不在页表");
  for(const v of ["4099","4099B","4099 B","4099 Bytes"]){
    await address.setValue(v);
    expect(submit.attributes("disabled")).toBeUndefined();
    expect(w.get("[data-work]").element).toHaveProperty("value","4 3 8 9219");
  }
  w.unmount();
});

it("explains equivalent page sizes and blocks ambiguous units without rewriting the student's work",async()=>{
  const sheet={kind:"paging" as const,fields:{address:"4099 B",size:"1024",unit:"B",table:"4:9",work:"4 3 8 9219"}};
  const w=mount(WorkReview,{props:{sheet,owner:"fixture",page:{} as AgentPage,token:""}});
  const size=w.get('textarea[aria-label="页大小"]');
  const unit=w.get('textarea[aria-label^="页大小单位"]');
  const submit=w.get('[type="submit"]');
  expect(w.text()).toContain("1 KB = 1024 B");
  expect(submit.attributes("disabled")).toBeUndefined();
  for(const v of ["b","kb","Kb","bits","MB"]){
    await unit.setValue(v);
    expect(submit.attributes("disabled")).toBeDefined();
    expect(unit.attributes("aria-describedby")).toBe(w.get('[role="status"]').attributes("id"));
    expect(w.text()).toContain("小写 b");
  }
  await unit.setValue("KB");
  for(const v of ["0","1 B","1e0","1048577","1.0"]){
    await size.setValue(v);
    expect(submit.attributes("disabled")).toBeDefined();
    expect(size.attributes("aria-invalid")).toBe("true");
  }
  await size.setValue("1");
  expect(w.text()).toContain("1 KB = 1024 B");
  expect(submit.attributes("disabled")).toBeUndefined();
  expect(w.get("[data-work]").element).toHaveProperty("value","4 3 8 9219");
  w.unmount();
});
