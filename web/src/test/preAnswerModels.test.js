// @vitest-environment node
import { readFileSync } from "node:fs";
import { JSDOM, VirtualConsole } from "jsdom";
import { expect, it } from "vitest";
import { parseCourseAssetState, COURSE_ASSET_CONTROL } from "../courseAssetBridge";
import { parseDiskSceneState, DISK_SCENE_CONTROL } from "../diskSceneBridge";

// Exercise the actual lesson scripts, including their hidden 2D diagram.
// Only model controls are allowed to change before a judgement.
const lessons = [
  "final-bridge",
  "final-disk-rotation",
  "final-disk-seek",
  "school-file-bitmap",
  "school-file-linked",
  "school-final-address-homework",
  "school-final-buffering-basics",
  "school-final-io-control",
  "school-final-linking-modes",
  "school-final-page-fault-interrupt",
  "school-final-partition-homework",
  "school-final-process-thread",
  "school-final-storage-hierarchy",
];
it.each(lessons)("%s lets the learner experiment without submitting a judgement", name => {
  const topic = name.replace(/^(school-final-|school-|final-)/, "");
  const disk = ["disk-seek", "disk-rotation", "file-bitmap"].includes(topic);
  const type = disk ? DISK_SCENE_CONTROL : COURSE_ASSET_CONTROL;
  const snapshots = [], errors = [];
  const host = { postMessage(data) {
    const state = disk ? parseDiskSceneState(data, topic) : parseCourseAssetState(data, topic);
    if (state) snapshots.push(state);
  }};
  const html = readFileSync(new URL("../assets/lesson-demos/per-lesson/" + name + "-guided-r1.html", import.meta.url), "utf8");
  const dom = new JSDOM(html, {
    runScripts:"dangerously", pretendToBeVisual:true,
    virtualConsole:new VirtualConsole().on("jsdomError", e => errors.push(e.message)),
    beforeParse(win) {
      Object.defineProperty(win, "parent", { value:host });
      win.matchMedia = () => ({matches:true, addEventListener(){}, addListener(){}});
    }
  });
  const {window:w} = dom;
  try {
    const control = (action, source=host, explore=true) =>
      w.dispatchEvent(new w.MessageEvent("message", {source, data:{type,topic,action,explore}}));
    control("request", host, false);
    expect(snapshots.at(-1)?.visible).toBe(false);
    control("request", w);
    expect(snapshots.at(-1)?.visible).toBe(false);
    control("request");
    expect(errors).toEqual([]);
    const start = snapshots.at(-1);
    expect(start?.visible).toBe(true);
    const action = {"buffering-basics":"send", "process-thread":"run", bridge:"enterSN"}[topic] ?? "next";
    control(action, w);
    control("request");
    expect(snapshots.at(-1)).toEqual(start);
    if (topic !== "file-bitmap") {
      control(action);
      control("request");
      expect(snapshots.at(-1)).not.toEqual(start);
    }
    for (const id of ["model-panel", "q-feedback", "q-steps"]) expect(w.document.getElementById(id)?.hidden, id).toBe(true);
    expect(w.document.getElementById("q-submit")?.disabled).toBe(true);
    control("request", host, false);
    expect(snapshots.at(-1)?.visible).toBe(false);
    expect(errors).toEqual([]);
  } finally { w.close(); }
});
