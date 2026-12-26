import { flushPromises, mount } from "@vue/test-utils";
import { nextTick } from "vue";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Matrix4, OrthographicCamera } from "three";
import DiskScene3D from "./DiskScene3D.vue";
import { diskPlacement, projectDiskRecords, type DiskRecordMarker, type DiskSceneState } from "../visuals/diskScene3d";

const render = vi.hoisted(() => ({
  update: vi.fn(), draw: vi.fn((): DiskRecordMarker[] => []), dispose: vi.fn(), orbit: vi.fn(), setTop: vi.fn(), setZoom: vi.fn(),
  advanceShot: vi.fn(() => false),
}));
const create = vi.hoisted(() => vi.fn(() => render));
vi.mock("../visuals/diskScene3d", async importOriginal => ({
  ...(await importOriginal<typeof import("../visuals/diskScene3d")>()), createDiskRenderer: create,
}));

const initial: DiskSceneState = {
  mode: "structure", surfaces: 10, tracksPerSurface: 100, sectorsPerTrack: 16, selectedSurface: 0,
  selectedTrack: 0, selectedSector: 0, rotationRadians: 0, phase: "idle", exploded: false,
};

describe("disk address geometry", () => {
  it("pairs the upper and lower recording faces, including an unpaired last face", () => {
    const faces = Array.from({ length: 10 }, (_, selectedSurface) => diskPlacement({ ...initial, selectedSurface }));
    expect(faces.map(f => f.index)).toEqual([0, 0, 1, 1, 2, 2, 3, 3, 4, 4]);
    expect(faces.map(f => f.side)).toEqual([1, -1, 1, -1, 1, -1, 1, -1, 1, -1]);
    expect(faces.every((f, i) => f.count === 5 && (!i || f.faceY < faces[i - 1]!.faceY))).toBe(true);
    expect(diskPlacement({ ...initial, surfaces: 9, selectedSurface: 8 })).toMatchObject({ count: 5, index: 4, side: 1 });
    expect(diskPlacement({ ...initial, exploded: true }).pitch).toBeGreaterThan(faces[0]!.pitch);
  });

  it("keeps the central non-data area and projects successive records to one fixed reading station", () => {
    const outer = diskPlacement(initial), inner = diskPlacement({ ...initial, selectedTrack: 99 });
    expect(outer.radius).toBeGreaterThan(inner.radius);
    expect(inner.radius).toBeGreaterThan(0.7);
    const camera = new OrthographicCamera(-3, 3, 3, -3, 0.1, 30);
    camera.position.set(2, 5, 7);
    camera.lookAt(0, 0, 0); camera.updateMatrixWorld();
    const state: DiskSceneState = { ...initial, mode: "rotation", tracksPerSurface: 1, sectorsPerTrack: 8, recordLabels: [..."ABCDEFGH"] };
    const markers = (i: number, labels = state.recordLabels) => projectDiskRecords(
      { ...state, selectedSector: i, recordLabels: labels }, new Matrix4().makeRotationY(i * Math.PI / 4), camera, 600, 360,
    );
    const first = markers(0)[0]!;
    for (let i = 0; i < 8; i++) {
      const point = markers(i).find(marker => marker.selected)!;
      expect(point.x).toBeCloseTo(first.x);
      expect(point.y).toBeCloseTo(first.y);
    }
    const original = markers(3)[3]!, interleaved = markers(3, [..."ADGBEHCF"])[3]!;
    expect(original).toMatchObject({ sector: 3, record: "D", selected: true });
    expect(interleaved).toEqual({ ...original, record: "B" });
    expect(markers(0, [..."ABCDEFGG"])).toEqual([]);
    expect(projectDiskRecords({ ...initial, recordLabels: [..."ABCDEFGH"] }, new Matrix4(), camera, 600, 360)).toEqual([]);
  });

  it("places the seek request range inside the recording band, leaving room beyond track 220", () => {
    const geometry = { ...initial, tracksPerSurface: 221, sectorsPerTrack: 1 };
    const radius = (mode: DiskSceneState["mode"], selectedTrack: number) => diskPlacement({ ...geometry, mode, selectedTrack }).radius;
    expect(radius("seek", 0)).toBeLessThan(radius("structure", 0));
    expect(radius("seek", 220)).toBeGreaterThan(radius("structure", 220));
    expect(radius("seek", 72)).toBeGreaterThan(radius("seek", 98));
  });
});

describe("optional disk viewer lifecycle", () => {
  let visibility: (onScreen: boolean) => void;
  let frames: Map<number, FrameRequestCallback>;
  let serial = 0;
  const disconnectSize = vi.fn(), disconnectVisibility = vi.fn();
  beforeEach(() => {
    vi.clearAllMocks();
    frames = new Map(); serial = 0;
    vi.spyOn(document, "hidden", "get").mockReturnValue(false);
    vi.stubGlobal("IntersectionObserver", class {
      constructor(callback: IntersectionObserverCallback) {
        visibility = onScreen => callback([{ isIntersecting: onScreen } as IntersectionObserverEntry], this as unknown as IntersectionObserver);
      }
      observe() {}
      disconnect = disconnectVisibility;
    });
    vi.stubGlobal("ResizeObserver", class { observe() {} disconnect = disconnectSize; });
    vi.stubGlobal("requestAnimationFrame", (callback: FrameRequestCallback) => {
      frames.set(++serial, callback);
      return serial;
    });
    vi.stubGlobal("cancelAnimationFrame", (id: number) => frames.delete(id));
  });
  afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); });

  function open() {
    const wrapper = mount(DiskScene3D, { props: { state: { ...initial } } });
    Object.defineProperties(wrapper.get(".disk-viewport").element, {
      clientWidth: { value: 560 }, clientHeight: { value: 320 },
    });
    return wrapper;
  }
  async function paint(time = 0) {
    const callbacks = [...frames.values()];
    frames.clear();
    callbacks.forEach(callback => callback(time));
    await nextTick();
  }

  it("coalesces changes, pauses offscreen, inactive and hidden, and renders the latest state when visible", async () => {
    const wrapper = open();
    expect(create).not.toHaveBeenCalled();
    visibility(true); await flushPromises(); await paint();
    expect(render.draw).toHaveBeenCalledExactlyOnceWith(560, 320);
    expect(frames.size).toBe(0);
    await wrapper.setProps({ state: { ...initial, selectedTrack: 80 } });
    expect(frames.size).toBe(1);
    visibility(false);
    expect(frames.size).toBe(0);
    await wrapper.setProps({ active: false });
    visibility(true);
    expect(frames.size).toBe(0);
    const latest: DiskSceneState = { ...initial, selectedTrack: 72, rotationRadians: 2.3 };
    await wrapper.setProps({ state: latest, motion: false, active: true });
    vi.spyOn(document, "hidden", "get").mockReturnValue(true);
    document.dispatchEvent(new Event("visibilitychange"));
    expect(frames.size).toBe(0);
    vi.spyOn(document, "hidden", "get").mockReturnValue(false);
    document.dispatchEvent(new Event("visibilitychange"));
    await paint();
    expect(render.update).toHaveBeenLastCalledWith(latest);
    expect(render.draw).toHaveBeenCalledTimes(2);
    await wrapper.get("canvas").trigger("keydown", { key: "ArrowLeft" });
    expect(render.orbit).toHaveBeenCalledOnce();
    await paint();
    expect(render.update).toHaveBeenLastCalledWith(latest);
    expect(frames.size).toBe(0);
    wrapper.unmount();
    expect(render.dispose).toHaveBeenCalledOnce();
    expect(disconnectSize).toHaveBeenCalledOnce();
    expect(disconnectVisibility).toHaveBeenCalledOnce();
  });

  it("leaves vertical touch gestures to scrolling and captures a horizontal drag only after its threshold", async () => {
    const wrapper = open();
    visibility(true); await flushPromises(); await paint();
    const canvas = wrapper.get("canvas").element;
    const captured = new Set<number>();
    const capture = vi.fn((id: number) => { captured.add(id); });
    const release = vi.fn((id: number) => { captured.delete(id); });
    canvas.setPointerCapture = capture;
    canvas.hasPointerCapture = id => captured.has(id);
    canvas.releasePointerCapture = release;
    function touch(type: string, id: number, x: number, y: number) {
      const event = new PointerEvent(type, {
        pointerType: "touch", pointerId: id, isPrimary: true, button: 0,
        clientX: x, clientY: y, bubbles: true, cancelable: true,
      });
      canvas.dispatchEvent(event);
      return event;
    }

    touch("pointerdown", 1, 20, 20);
    expect(touch("pointermove", 1, 22, 32).defaultPrevented).toBe(false);
    touch("pointermove", 1, 55, 33);
    expect(capture).not.toHaveBeenCalled();
    expect(render.orbit).not.toHaveBeenCalled();
    touch("pointerup", 1, 55, 33);

    for (const [id, end] of [[2, "pointercancel"], [3, "pointerup"]] as const) {
      const previous = render.orbit.mock.calls.length;
      touch("pointerdown", id, 40, 20);
      touch("pointermove", id, 45, 22);
      expect(captured.size).toBe(0);
      expect(render.orbit).toHaveBeenCalledTimes(previous);
      touch("pointermove", id, 50, 23);
      expect(capture).toHaveBeenLastCalledWith(id);
      expect(render.orbit).toHaveBeenLastCalledWith(10, 0);
      touch(end, id, 50, 23);
      expect(release).toHaveBeenLastCalledWith(id);
      expect(captured.size).toBe(0);
      touch("pointermove", id, 63, 23);
      expect(render.orbit).toHaveBeenCalledTimes(previous + 1);
    }
    wrapper.unmount();
  });

  it("interpolates only the seek head, retargets from its last position, and stops after 600 ms", async () => {
    const wrapper = open();
    const state: DiskSceneState = { ...initial, mode: "seek", surfaces: 1, tracksPerSurface: 221, sectorsPerTrack: 1, selectedTrack: 72 };
    await wrapper.setProps({ state });
    visibility(true); await flushPromises(); await paint(0);
    expect(render.update).toHaveBeenLastCalledWith(state, 72);
    expect(frames.size).toBe(0);
    const next = { ...state, seekFromTrack: 72, selectedTrack: 98 };
    await wrapper.setProps({ state: next }); await paint(10); await paint(310);
    expect(render.update).toHaveBeenLastCalledWith(next, 85);
    const latest = { ...next, seekFromTrack: 98, selectedTrack: 220 };
    await wrapper.setProps({ state: latest }); await paint(315);
    expect(render.update).toHaveBeenLastCalledWith(latest, 85);
    await paint(915);
    expect(render.update).toHaveBeenLastCalledWith(latest, 220);
    expect(frames.size).toBe(0);
    await wrapper.setProps({ state: next }); await paint(1000);
    visibility(false);
    expect(frames.size).toBe(0);
    visibility(true); await paint(1100);
    expect(render.update).toHaveBeenLastCalledWith(next, 98);
    expect(frames.size).toBe(0);
    wrapper.unmount();
  });

  it("snaps a seek to the final track for both host and operating-system reduced motion", async () => {
    const media = new EventTarget() as MediaQueryList;
    Object.defineProperty(media, "matches", { writable: true, value: true });
    vi.stubGlobal("matchMedia", () => media);
    const wrapper = open();
    const state: DiskSceneState = { ...initial, mode: "seek", surfaces: 1, tracksPerSurface: 221, sectorsPerTrack: 1, selectedTrack: 72 };
    await wrapper.setProps({ state });
    visibility(true); await flushPromises(); await paint();
    const next = { ...state, selectedTrack: 220 };
    await wrapper.setProps({ state: next }); await paint(25);
    expect(render.update).toHaveBeenLastCalledWith(next, 220);
    expect(frames.size).toBe(0);
    Object.defineProperty(media, "matches", { value: false });
    media.dispatchEvent(new Event("change"));
    await wrapper.setProps({ state, motion: false }); await paint(40);
    expect(render.update).toHaveBeenLastCalledWith(state, 72);
    expect(frames.size).toBe(0);
    wrapper.unmount();
  });

  it("animates shot changes while visible, and snaps on resume or when motion is disabled", async () => {
    const media = new EventTarget() as MediaQueryList;
    Object.defineProperty(media, "matches", { writable: true, value: false });
    vi.stubGlobal("matchMedia", () => media);
    const wrapper = open();
    visibility(true); await flushPromises(); await paint(0);
    expect(render.advanceShot).toHaveBeenLastCalledWith("wide", 0, false);
    render.advanceShot.mockReturnValueOnce(true);
    await wrapper.setProps({ shot: "head" }); await paint(10);
    expect(render.advanceShot).toHaveBeenLastCalledWith("head", 10, true);
    expect(frames.size).toBe(1);
    visibility(false);
    expect(frames.size).toBe(0);
    await wrapper.setProps({ shot: "surface" });
    visibility(true); await paint(100);
    expect(render.advanceShot).toHaveBeenLastCalledWith("surface", 100, false);
    await wrapper.setProps({ shot: "wide", motion: false }); await paint(110);
    expect(render.advanceShot).toHaveBeenLastCalledWith("wide", 110, false);
    Object.defineProperty(media, "matches", { value: true });
    media.dispatchEvent(new Event("change"));
    await wrapper.setProps({ shot: "head", motion: true }); await paint(120);
    expect(render.advanceShot).toHaveBeenLastCalledWith("head", 120, false);
    expect(frames.size).toBe(0);
    wrapper.unmount();
  });

  it("abandons a pending import when closed and reports a lost context just once", async () => {
    const closed = open();
    visibility(true);
    closed.unmount();
    await flushPromises();
    expect(create).not.toHaveBeenCalled();
    const wrapper = open();
    visibility(true); await flushPromises(); await paint();
    await wrapper.get("canvas").trigger("webglcontextlost");
    await wrapper.get("canvas").trigger("webglcontextlost");
    expect(wrapper.emitted("unavailable")).toHaveLength(1);
    wrapper.unmount();
    expect(render.dispose).toHaveBeenCalledOnce();
  });

  it("times out a stalled visible import once and ignores the module when it finally arrives", async () => {
    const normalModule = await import("../visuals/diskScene3d");
    let start!: () => void, resume!: () => void;
    const started = new Promise<void>(resolve => { start = resolve; });
    const gate = new Promise<void>(resolve => { resume = resolve; });
    const load = vi.fn(async () => { start(); await gate; return normalModule; });
    vi.doMock("../visuals/diskScene3d", load);
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
    const wrapper = open();
    try {
      await vi.advanceTimersByTimeAsync(20_000);
      expect(load).not.toHaveBeenCalled();
      expect(wrapper.emitted("unavailable")).toBeUndefined();
      visibility(true);
      await started;
      expect(load).toHaveBeenCalledOnce();
      await vi.advanceTimersByTimeAsync(14_999);
      expect(wrapper.emitted("unavailable")).toBeUndefined();
      await vi.advanceTimersByTimeAsync(1);
      expect(wrapper.emitted("unavailable")).toHaveLength(1);
      resume();
      await vi.dynamicImportSettled();
      await paint();
      expect(create).not.toHaveBeenCalled();
      expect(render.draw).not.toHaveBeenCalled();
      expect(wrapper.emitted("unavailable")).toHaveLength(1);
      expect(vi.getTimerCount()).toBe(0);
    } finally {
      resume();
      wrapper.unmount();
      vi.useRealTimers();
      vi.doMock("../visuals/diskScene3d", () => normalModule);
    }
  });
});
