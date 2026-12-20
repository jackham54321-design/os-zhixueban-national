import {flushPromises,mount} from "@vue/test-utils";
import {afterEach,expect,it,vi} from "vitest";
import {preparePicture} from "../agentPicture";
import PictureQuestion from "./PictureQuestion.vue";

vi.mock("../agentPicture",async(importOriginal)=>({
  ...await importOriginal<typeof import("../agentPicture")>(),preparePicture:vi.fn()
}));

function preview(width:number){
  return {picture:{width,height:100,raster:"pixels"},preview:"data:image/png;base64,AA=="};
}
const setup=()=>mount(PictureQuestion,{props:{busy:false,initialText:"",initialScan:true}});
async function paste(wrapper:ReturnType<typeof setup>){
  await wrapper.get("form").trigger("paste",{clipboardData:{files:[new File(["sample"],"exercise.png",{type:"image/png"})]}});
  await flushPromises();
}
afterEach(()=>{vi.useRealTimers();vi.resetAllMocks()});

it("invalidates approval immediately on local edits and sends only the approved pixels",async()=>{
  vi.mocked(preparePicture).mockResolvedValueOnce(preview(400)).mockResolvedValueOnce(preview(320));
  const w=setup();
  await paste(w);
  await w.get(".ack input").setValue(true);
  vi.useFakeTimers();
  await w.get("input[type=range]").setValue("20");
  expect(w.get(".ack input").element).toHaveProperty("checked",false);
  await w.get("form").trigger("submit");
  expect(w.emitted("send")).toBeUndefined();
  await vi.advanceTimersByTimeAsync(200);
  expect(vi.mocked(preparePicture).mock.calls[1][1]?.top).toBe(20);
  await w.get(".ack input").setValue(true);
  await w.get("form").trigger("submit");
  await w.get("form").trigger("submit");
  expect(w.emitted("send")).toHaveLength(1);
  expect(w.emitted("send")![0][1]).toEqual(preview(320).picture);
  w.unmount();
});

it("does not overwrite a replacement image with stale output or send a manually transcribed image",async()=>{
  let finish!:(result:ReturnType<typeof preview>)=>void;
  vi.mocked(preparePicture).mockReturnValueOnce(new Promise(done=>{finish=done})).mockResolvedValueOnce(preview(200));
  const w=setup();
  await paste(w);await paste(w);
  finish(preview(800));await flushPromises();
  expect(w.get("figcaption").text()).toContain("200 × 100");
  await w.get(".ack input").setValue(true);
  await w.findAll("button").find(b=>b.text().includes("自己录入"))!.trigger("click");
  await w.get("form").trigger("submit");
  expect(w.emitted("manual")).toHaveLength(1);
  expect(w.emitted("send")).toBeUndefined();
  w.unmount();
});
