import { describe, expect, it } from "vitest";
import { DISK_SCENE_STATE, ownDiskFrame, parseDiskSceneState } from "./diskSceneBridge";

const structure = { type: DISK_SCENE_STATE, topic: "file-bitmap", visible: false,
  surfaces: 10, tracksPerSurface: 100, sectorsPerTrack: 16, sectorBytes: 512 };
const rotation = { type: DISK_SCENE_STATE, topic: "disk-rotation", visible: true,
  cursor: 9, end: 66, layout: "original", sectorUnder: 2, phase: "wait", record: "B" };

describe("only the existing lesson can supply a finite 3D snapshot", () => {
  it("keeps surfaces distinct from platters and accepts the existing two school settings", () => {
    expect(parseDiskSceneState(structure, "file-bitmap")?.topic).toBe("file-bitmap");
    expect(parseDiskSceneState({ ...structure, surfaces: 8 }, "file-bitmap")).toMatchObject({ surfaces: 8 });
    for (const extra of [{ surfaces: 5 }, { surfaces: 100000 }, { tracksPerSurface: 0 },
      { sectorsPerTrack: 8 }, { visible: "true" }, { sectorBytes: 4096 }]) {
      expect(parseDiskSceneState({ ...structure, ...extra }, "file-bitmap")).toBeNull();
    }
  });
  it("preserves original and optimized times without conflating another ten-record exercise", () => {
    expect(parseDiskSceneState(rotation, "disk-rotation")).toMatchObject({ cursor: 9, sectorUnder: 2 });
    expect(parseDiskSceneState({ ...rotation, layout: "optimized", end: 24,
      cursor: 24, sectorUnder: 1, phase: "idle", record: null }, "disk-rotation")).not.toBeNull();
    for (const extra of [{ cursor: NaN }, { cursor: 2.5 }, { cursor: -1 }, { cursor: 67 },
      { sectorUnder: 3 }, { end: 80 }, { phase: "idle" }, { record: "J" }, { record: null }]) {
      expect(parseDiskSceneState({ ...rotation, ...extra }, "disk-rotation")).toBeNull();
    }
  });
  it("rejects cross-topic, null, array and unrecognised messages", () => {
    for (const value of [null, [], "snapshot", { ...rotation, type: "other" }, structure]) {
      expect(parseDiskSceneState(value, "disk-rotation")).toBeNull();
    }
  });
  it("accepts finite seek state from the original lesson without inventing a physical track limit", () => {
    const seek = { type: DISK_SCENE_STATE, topic: "disk-seek", visible: true,
      algorithm: "FCFS", position: 1, path: [72,98,220,37,122,14,124,65,82], distance: 26 };
    const parsed = parseDiskSceneState({ ...seek, maximumPhysicalTrack: 255 }, "disk-seek");
    expect(parsed).toMatchObject({ position: 1, distance: 26 });
    expect(parsed).not.toHaveProperty("maximumPhysicalTrack");
    for (const change of [{ algorithm: "custom" }, { position: 9 }, { position: -1 }, { distance: 27 },
      { path: [72,98] }, { path: [72,98,220,37,122,14,124,65,65] }, { path: [72,98,999,37,122,14,124,65,82] }]) {
      expect(parseDiskSceneState({ ...seek, ...change }, "disk-seek")).toBeNull();
    }
  });
  it("accepts only the exact iframe window inside the current course container", () => {
    const root = document.createElement("section");
    const own = document.createElement("iframe"); own.className = "supplemental-html-demo";
    const external = document.createElement("iframe"); external.className = "supplemental-html-demo";
    root.append(own); document.body.append(root, external);
    expect(ownDiskFrame(root, own.contentWindow)).toBe(own.contentWindow);
    expect(ownDiskFrame(root, external.contentWindow)).toBeNull();
    expect(ownDiskFrame(root, window)).toBeNull();
    expect(ownDiskFrame(null, own.contentWindow)).toBeNull();
    root.remove(); external.remove();
  });
});
