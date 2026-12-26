import {
  BoxGeometry, BufferGeometry, Color, CylinderGeometry, DirectionalLight, DoubleSide,
  ExtrudeGeometry, Group, HemisphereLight, InstancedMesh,
  LatheGeometry, Material, Matrix4, Mesh, MeshBasicMaterial, MeshStandardMaterial,
  OrthographicCamera, Path, RingGeometry, Scene, ShaderMaterial, Shape, Vector2, Vector3,
  WebGLRenderer,
} from "three";

export interface DiskSceneState {
  mode: "structure" | "rotation" | "seek";
  surfaces: number;
  tracksPerSurface: number;
  sectorsPerTrack: number;
  selectedSurface: number;
  selectedTrack: number;
  selectedSector: number;
  rotationRadians: number;
  phase: "idle" | "wait" | "read" | "process";
  exploded: boolean;
  recordLabels?: readonly string[];
  seekFromTrack?: number;
}

export interface DiskRecordMarker {
  record: string;
  sector: number;
  x: number;
  y: number;
  selected: boolean;
}

export type DiskShot = "wide" | "head" | "surface";

const cameraViews = {
  wide: { yaw: 0.31, elevation: 0.64, head: 0, surface: 0, zoom: 1 },
  head: { yaw: -0.42, elevation: 0.53, head: 1, surface: 0, zoom: 1 },
  surface: { yaw: 0.92, elevation: 0.36, head: 0, surface: 1, zoom: 1 },
};

const TAU = Math.PI * 2;
const RIM = 2.12;
const INNER = 0.70;
const OUTER = 2.015;
// Keep the request range visibly inside the recording band. The exercise does
// not identify its largest request with the physical inner edge of a drive.
const SEEK_INNER = INNER + 0.23;
const SEEK_OUTER = OUTER - 0.13;
const HALF = 0.053;
const SLIDE_X = 1.13;
const SLIDE_Z = -1.57;
const SLIDE_LENGTH = Math.hypot(SLIDE_X, SLIDE_Z);
const SEGMENTS = 120;

function indexWithin(value: number, count: number) {
  return Number.isFinite(value) ? Math.max(0, Math.min(count - 1, Math.trunc(value))) : 0;
}

function radiusForTrack(track: number, tracks: number, seek = false) {
  const inner = seek ? SEEK_INNER : INNER, outer = seek ? SEEK_OUTER : OUTER;
  return outer - (track + 0.5) / tracks * (outer - inner);
}

// Even surfaces are upper faces. Track zero is the outermost data track.
export function diskPlacement(state: DiskSceneState) {
  const { surfaces, tracksPerSurface: tracks, sectorsPerTrack: sectors } = state;
  if (![surfaces, tracks, sectors].every(n => Number.isSafeInteger(n) && n > 0)) {
    throw new RangeError("Invalid disk dimensions");
  }
  const surface = indexWithin(state.selectedSurface, surfaces);
  const track = indexWithin(state.selectedTrack, tracks);
  const sector = indexWithin(state.selectedSector, sectors);
  const count = Math.ceil(surfaces / 2);
  const index = Math.floor(surface / 2);
  const side = surface % 2 === 0 ? 1 : -1;
  const pitch = state.exploded ? 0.50 : 0.225;
  const top = (count - 1) * pitch / 2;
  const faceY = top - index * pitch + side * (HALF + 0.004);
  const radius = radiusForTrack(track, tracks, state.mode === "seek");
  return { count, index, side, pitch, top, faceY, radius, surface, track, sector };
}

type Placement = ReturnType<typeof diskPlacement>;

export function projectDiskRecords(
  state: DiskSceneState, rotor: Matrix4, camera: OrthographicCamera, width: number, height: number,
): DiskRecordMarker[] {
  const labels = state.recordLabels;
  if (state.mode !== "rotation" || state.sectorsPerTrack !== 8 || !Array.isArray(labels) || labels.length !== 8) return [];
  if (!labels.every(label => typeof label === "string" && /^[A-H]$/.test(label)) || new Set(labels).size !== 8) return [];
  const anchor = new Vector3();
  const selected = indexWithin(state.selectedSector, labels.length);
  return labels.map((record, sector) => {
    // Increasing atan2(z, x) is clockwise from above. Positive rotation about
    // +Y brings successive numbered sectors to the stationary reading axis +X.
    const angle = sector * TAU / labels.length;
    const radius = OUTER - 0.25;
    anchor.set(radius * Math.cos(angle), 0, radius * Math.sin(angle));
    anchor.applyMatrix4(rotor).project(camera);
    return {
      record, sector, x: (1 + anchor.x) * width / 2, y: (1 - anchor.y) * height / 2,
      selected: sector === selected,
    };
  });
}

// The grid and its exact selected cell occupy one annulus and one draw call.
// Screen-space derivatives fade subpixel rules instead of aliasing dense tracks.
const faceVertex = `
  varying vec2 p;
  varying vec2 worldRadial;
  void main() {
    p = position.xz;
    worldRadial = (modelMatrix * vec4(position, 1.0)).xz;
    gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
  }
`;

const faceFragment = `
  uniform vec2 radii;
  uniform vec2 seekRadii;
  uniform vec2 counts;
  uniform vec2 selected;
  uniform float isSeek;
  uniform float seekFrom;
  uniform vec3 steel, silver, ink, violet, lime;
  varying vec2 p;
  varying vec2 worldRadial;
  const float tau = 6.28318530718;
  float rule(float coord, float footprint) {
    float edge = abs(fract(coord + 0.5) - 0.5);
    return 1.0 - smoothstep(0.0, max(0.001, footprint * 0.84), edge);
  }
  void main() {
    float r = length(p);
    float pitch = (radii.y - radii.x) / counts.x;
    float track = (radii.y - r) / pitch;
    float angle = atan(p.y, p.x) / tau;
    float sector = fract(angle + 0.5 / counts.y + 1.0) * counts.y;
    float pixel = max(fwidth(r), 0.00001);
    float dt = pixel / pitch;
    float ds = max(length(fwidth(p)) * counts.y / (tau * r), 0.0001);
    vec2 lightAxis = cameraPosition.xz + vec2(-3.0, 2.0);
    lightAxis /= max(length(lightAxis), 0.0001);
    float stripe = pow(abs(dot(normalize(worldRadial), lightAxis)), 3.2);
    vec3 color = mix(steel, silver, 0.16 + 0.66 * stripe);
    if (isSeek > 0.5) {
      // This lesson gives a range of requests, not a physical track count.
      // The quiet locating circles are illustrative; source and destination
      // radii follow the actual track numbers supplied by the course.
      float spacing = (radii.y - radii.x) / 7.0;
      float seekPitch = (seekRadii.y - seekRadii.x) / counts.x;
      color = mix(color, ink, 0.37 * rule((r - radii.x) / spacing, pixel / spacing));
      float width = max(0.013, pixel * 1.3);
      if (seekFrom >= 0.0 && seekFrom != selected.x) {
        float src = abs(r - (seekRadii.y - (seekFrom + 0.5) * seekPitch));
        float dash = smoothstep(-0.12, 0.12, cos(angle * tau * 36.0));
        color = mix(color, violet, (1.0 - smoothstep(width * 0.5, width * 1.4, src)) * dash);
      }
      float dst = abs(r - (seekRadii.y - (selected.x + 0.5) * seekPitch));
      color = mix(color, ink, 1.0 - smoothstep(width, width * 2.1, dst));
      color = mix(color, lime, 1.0 - smoothstep(width * 0.55, width * 1.25, dst));
    } else {
    float sa = abs(sector - selected.y - 0.5);
    sa = min(sa, counts.y - sa);
    float sectorMask = 1.0 - smoothstep(0.5 - ds * 0.5, 0.5 + ds * 0.5, sa);
    float ta = abs(track - selected.x - 0.5);
    float trackMask = 1.0 - smoothstep(0.5 - dt * 0.5, 0.5 + dt * 0.5, ta);
    color = mix(color, violet, sectorMask * (counts.x > 1.0 ? 0.19 : 0.42));
    float major = counts.x >= 55.0 ? 10.0 : (counts.x >= 24.0 ? 5.0 : 1.0);
    float minorInk = rule(track, dt) * (1.0 - smoothstep(0.23, 0.90, dt)) * 0.37;
    float majorInk = rule(track / major, dt / major) * 0.53;
    color = mix(color, ink, max(max(minorInk, majorInk), rule(sector, ds) * 0.78));
    if (counts.x > 1.0) color = mix(color, violet, trackMask * 0.82);
    color = mix(color, lime, trackMask * sectorMask * 0.99);
    // Locator ticks mark the two ends of this one track's cell, even when the
    // transducer covers its midpoint. The highlighted band retains its pitch.
    if (counts.x > 1.0 && counts.y > 1.0) {
      float endpoint = abs(sa - 0.5);
      float radialDistance = ta * pitch;
      float darkTick = (1.0 - smoothstep(ds * 0.65, ds * 1.4, endpoint))
        * (1.0 - smoothstep(0.035, 0.052, radialDistance));
      float brightTick = (1.0 - smoothstep(ds * 0.18, ds * 0.72, endpoint))
        * (1.0 - smoothstep(0.024, 0.035, radialDistance));
      color = mix(mix(color, ink, darkTick), lime, brightTick);
    }
    // A paired physical index mark turns with sector zero even when the sector
    // currently below the fixed head is highlighted on every time step.
    float a = abs(angle);
    float aa = max(ds / counts.y, 0.0001);
    float indexMark = 1.0 - smoothstep(0.004, 0.004 + aa, abs(a - 0.011));
    float edgeBand = smoothstep(radii.y - 0.108, radii.y - 0.091, r);
    color = mix(color, ink, indexMark * edgeBand * 0.94);
    }
    gl_FragColor = vec4(color, 1.0);
    #include <tonemapping_fragment>
    #include <colorspace_fragment>
  }
`;

function plateProfile(points: number[][], segments = SEGMENTS) {
  return new LatheGeometry(points.map(([r, y]) => new Vector2(r, y)), segments);
}

function washer(inner: number, outer: number) {
  return new RingGeometry(inner, outer, SEGMENTS).rotateX(-Math.PI / 2);
}

// Milled arm in the XZ plane. The carriage and fixed-length arm travel together
// on linear guides so the reading station stays on the same angular reference.
function armGeometry() {
  const l = SLIDE_LENGTH;
  const shape = new Shape();
  shape.moveTo(-0.10, -0.205);
  shape.quadraticCurveTo(-0.30, 0, -0.10, 0.205);
  shape.lineTo(0.30, 0.23);
  shape.lineTo(l - 0.18, 0.073);
  shape.lineTo(l - 0.038, 0.045);
  shape.lineTo(l - 0.038, -0.045);
  shape.lineTo(l - 0.18, -0.073);
  shape.lineTo(0.30, -0.23);
  shape.closePath();
  for (const [start, end, width] of [[0.27, 0.77, 0.093], [0.86, l - 0.32, 0.065]]) {
    const hole = new Path();
    hole.moveTo(start, -width * 0.62);
    hole.quadraticCurveTo(start - 0.075, 0, start, width);
    hole.lineTo(end, width * 0.30);
    hole.quadraticCurveTo(end + 0.060, 0, end, -width * 0.30);
    hole.closePath();
    shape.holes.push(hole);
  }
  return new ExtrudeGeometry(shape, {
    depth: 0.047, bevelEnabled: true, bevelSegments: 1,
    bevelSize: 0.009, bevelThickness: 0.009, curveSegments: 8,
  }).rotateX(-Math.PI / 2).translate(0, -0.0235, 0);
}

export function createDiskRenderer(canvas: HTMLCanvasElement) {
  const context=canvas.getContext("webgl2",{alpha:true,antialias:true,powerPreference:"low-power"});
  if(!context) throw new Error("WebGL 2 unavailable");
  const renderer = new WebGLRenderer({ canvas, context, alpha: true, antialias: true, powerPreference: "low-power" });
  const scene = new Scene();
  const geometrySet = new Set<BufferGeometry>();
  const materialSet = new Set<Material>();
  const instances = new Set<InstancedMesh>();
  let disposed = false;
  function dispose() {
    if (disposed) return;
    disposed = true;
    instances.forEach(mesh => mesh.dispose());
    geometrySet.forEach(geometry => geometry.dispose());
    materialSet.forEach(material => material.dispose());
    scene.clear();
    const contextLost = renderer.getContext().isContextLost();
    renderer.dispose();
    if (!contextLost) renderer.forceContextLoss();
  }
  function geometry<T extends BufferGeometry>(value: T) {
    geometrySet.add(value);
    return value;
  }
  function material<T extends Material>(value: T) {
    materialSet.add(value);
    return value;
  }
  function metal(color: string, roughness = 0.37, metalness = 0.32) {
    return material(new MeshStandardMaterial({ color, roughness, metalness, side: DoubleSide }));
  }
  function part(parent: Group | Scene, form: BufferGeometry, finish: Material, x = 0, y = 0, z = 0) {
    const mesh = new Mesh(form, finish);
    mesh.position.set(x, y, z);
    parent.add(mesh);
    return mesh;
  }
  function batch(parent: Group, form: BufferGeometry, finish: Material, xyz: number[][]) {
    if (!xyz.length) return;
    const mesh = new InstancedMesh(form, finish, xyz.length);
    const transform = new Matrix4();
    xyz.forEach(([x, y, z], i) => mesh.setMatrixAt(i, transform.makeTranslation(x, y, z)));
    parent.add(mesh);
    instances.add(mesh);
  }

  try {
    renderer.setClearColor(0xffffff, 0);
    let shaderFailed = false;
    renderer.debug.onShaderError = () => { shaderFailed = true; };
    const camera = new OrthographicCamera(-3, 3, 3, -3, 0.1, 100);
    scene.add(new HemisphereLight(0xfffcf4, 0xc9d1ef, 1.73));
    for (const [x, y, z, intensity, color] of [
      [-4, 6, 5, 2.04, 0xfff9e9], [4, 3, -5, 1.18, 0xd1dcff], [2, -4, 2, 1.42, 0xe5edff],
    ]) {
      const light = new DirectionalLight(color, intensity);
      light.position.set(x, y, z);
      scene.add(light);
    }
    const dark = metal("#303657", 0.38, 0.36);
    const silver = metal("#c2cede", 0.31, 0.48);
    const metalArm = metal("#acb9d0", 0.25, 0.56);
    const recording = metal("#8496c4", 0.33, 0.40);
    const brass = metal("#c48147", 0.39, 0.35);
    const signal = material(new MeshBasicMaterial({ color: "#d7f36a" }));
    const ghost = material(new MeshBasicMaterial({
      color: "#717eaa", transparent: true, opacity: 0.42, depthWrite: false, side: DoubleSide,
    }));
    ghost.forceSinglePass = true;
    const activeFace = material(new ShaderMaterial({
      side: DoubleSide, vertexShader: faceVertex, fragmentShader: faceFragment,
      uniforms: {
        radii: { value: new Vector2(INNER, OUTER) }, seekRadii: { value: new Vector2(SEEK_INNER, SEEK_OUTER) },
        counts: { value: new Vector2(100, 16) },
        selected: { value: new Vector2() }, isSeek: { value: 0 }, seekFrom: { value: -1 },
        steel: { value: new Color("#8e9cd1") },
        silver: { value: new Color("#e2e8f5") }, ink: { value: new Color("#374570") },
        violet: { value: new Color("#7563c5") }, lime: { value: new Color("#ddf86b") },
      },
    }));
    const core = geometry(plateProfile([
      [0.27, -HALF], [RIM - 0.038, -HALF], [RIM, -HALF + 0.027],
      [RIM, HALF - 0.027], [RIM - 0.038, HALF], [0.27, HALF], [0.27, -HALF],
    ]));
    const face = geometry(washer(INNER, OUTER));
    const polishedLip = geometry(washer(OUTER + 0.010, RIM - 0.041));
    const ghostLip = geometry(plateProfile([
      [RIM - 0.018, -0.009], [RIM, -0.009], [RIM, 0.009], [RIM - 0.018, 0.009],
    ]));
    const cylinder = geometry(new CylinderGeometry(1, 1, 1, 48));
    const box = geometry(new BoxGeometry());
    const bolt = geometry(new CylinderGeometry(0.035, 0.035, 0.009, 6));
    const stack = new Group(), rotor = new Group(), guides = new Group(), carriage = new Group();
    scene.add(stack, rotor, guides, carriage);
    part(rotor, face, activeFace);
    const spindle = part(scene, cylinder, silver);
    const capForm = geometry(plateProfile([
      [0, 0], [0.50, 0], [0.54, 0.026], [0.54, 0.054], [0.49, 0.087],
      [0.31, 0.087], [0.29, 0.101], [0.15, 0.101], [0.13, 0.113], [0, 0.113],
    ], 72));
    function hubCap() {
      const cap = new Group();
      part(cap, capForm, silver);
      const inset = part(cap, cylinder, dark, 0, 0.116);
      inset.scale.set(0.105, 0.009, 0.105);
      const bolts = Array.from({ length: 6 }, (_, i) => [
        0.397 * Math.cos(i * TAU / 6), 0.089, 0.397 * Math.sin(i * TAU / 6),
      ]);
      batch(cap, bolt, dark, bolts);
      scene.add(cap);
      return cap;
    }
    const upperCap = hubCap(), lowerCap = hubCap();
    lowerCap.rotation.x = Math.PI;
    const railStart = INNER + SLIDE_X - 0.24, railEnd = OUTER + SLIDE_X + 0.24;
    for (const dz of [-0.12, 0.12]) {
      const bar = part(guides, cylinder, silver, (railStart + railEnd) / 2, 0.013, SLIDE_Z + dz);
      bar.rotation.z = Math.PI / 2;
      bar.scale.set(0.042, railEnd - railStart, 0.042);
    }
    for (const x of [railStart, railEnd]) {
      const end = part(guides, box, dark, x, 0, SLIDE_Z);
      end.scale.set(0.106, 0.16, 0.42);
    }
    const shoe = part(carriage, box, dark, 0, 0.045);
    shoe.scale.set(0.47, 0.11, 0.40);
    const arm = new Group();
    arm.position.y = 0.14;
    arm.rotation.y = -Math.atan2(-SLIDE_Z, -SLIDE_X);
    carriage.add(arm);
    part(arm, geometry(armGeometry()), metalArm);
    const bearing = part(arm, cylinder, silver, 0, 0.033);
    bearing.scale.set(0.17, 0.056, 0.17);
    const bearingInset = part(arm, cylinder, dark, 0, 0.065);
    bearingInset.scale.set(0.087, 0.013, 0.087);
    const flex = part(arm, box, brass, SLIDE_LENGTH * 0.47, 0.029, -0.123);
    flex.rotation.y = -0.082;
    flex.scale.set(SLIDE_LENGTH * 0.83, 0.013, 0.025);
    const head = part(arm, box, dark, SLIDE_LENGTH - 0.025, -0.056);
    head.scale.set(0.165, 0.10, 0.113);
    const transducer = part(arm, box, signal, SLIDE_LENGTH, -0.103);
    transducer.scale.set(0.062, 0.012, 0.075);
    const lamp = part(arm, box, signal, SLIDE_LENGTH - 0.126, 0.031);
    lamp.scale.set(0.063, 0.011, 0.083);

    function rebuildStack(state: DiskSceneState, p: Placement) {
      for (const mesh of [...stack.children]) {
        if (mesh instanceof InstancedMesh) {
          mesh.dispose();
          instances.delete(mesh);
        }
      }
      stack.clear();
      const bodies: number[][] = [], quiet: number[][] = [], lips: number[][] = [], outlines: number[][] = [];
      for (let i = 0; i < p.count; i++) {
        const y = p.top - i * p.pitch;
        // Reveal a buried face through outlines of the plates between it and
        // the viewer. An odd final surface leaves its lower substrate uncoated.
        if ((p.index - i) * p.side > 0) {
          outlines.push([0, y + HALF, 0], [0, y - HALF, 0]);
          continue;
        }
        bodies.push([0, y, 0]);
        for (const [offset, sign] of [[0, 1], [1, -1]]) {
          const index = 2 * i + offset;
          if (index >= state.surfaces) continue;
          const coords = [0, y + sign * (HALF + 0.004), 0];
          lips.push(coords);
          if (index !== p.surface) quiet.push(coords);
        }
      }
      batch(stack, core, dark, bodies);
      batch(stack, face, recording, quiet);
      batch(stack, polishedLip, silver, lips);
      batch(stack, ghostLip, ghost, outlines);
      upperCap.position.y = p.top + HALF + 0.007;
      lowerCap.position.y = -upperCap.position.y;
      spindle.scale.set(0.29, 2 * (p.top + HALF + 0.042), 0.29);
    }

    let layoutKey = "", side = 1, stackTop = 0;
    let shot: DiskShot = "wide";
    const view = { ...cameraViews.wide };
    let move: { start: number; from: typeof view; to: typeof view } | undefined;
    const focus = new Vector3();
    const headAnchor = new Vector3();
    let cssWidth = 0, cssHeight = 0, lastRatio = 0;
    let currentState: DiskSceneState | undefined;
    function update(state: DiskSceneState, displayedSeekTrack?: number) {
      const p = diskPlacement(state);
      const nextKey = [state.surfaces, p.surface, p.pitch].join("/");
      if (layoutKey !== nextKey) {
        rebuildStack(state, p);
        layoutKey = nextKey;
      }
      side = p.side;
      stackTop = p.top;
      activeFace.uniforms.counts.value.set(state.tracksPerSurface, state.sectorsPerTrack);
      activeFace.uniforms.selected.value.set(p.track, p.sector);
      activeFace.uniforms.isSeek.value = state.mode === "seek" ? 1 : 0;
      activeFace.uniforms.seekFrom.value = state.seekFromTrack === undefined
        ? -1 : indexWithin(state.seekFromTrack, state.tracksPerSurface);
      rotor.position.y = p.faceY;
      rotor.rotation.y = Number.isFinite(state.rotationRadians) ? state.rotationRadians % TAU : 0;
      currentState = state;
      guides.position.y = p.faceY;
      const headRadius = state.mode === "seek" && displayedSeekTrack !== undefined && Number.isFinite(displayedSeekTrack)
        ? radiusForTrack(Math.max(0, Math.min(state.tracksPerSurface - 1, displayedSeekTrack)), state.tracksPerSurface, true) : p.radius;
      carriage.position.set(headRadius + SLIDE_X, p.faceY, SLIDE_Z);
      guides.scale.y = carriage.scale.y = side;
      signal.color.set(({ idle: "#e1efaa", wait: "#ffc47c", read: "#dafa58", process: "#b5a7ff" })[state.phase]);
    }

    function advanceShot(next: DiskShot, now: number, animate: boolean) {
      if (next !== shot) {
        shot = next;
        const to = { ...cameraViews[next] };
        const turn = to.yaw - view.yaw;
        to.yaw = view.yaw + Math.atan2(Math.sin(turn), Math.cos(turn));
        move = { start: now, from: { ...view }, to };
      }
      if (!move) return false;
      const t = animate ? Math.min(1, Math.max(0, (now - move.start) / 900)) : 1;
      const eased = t * t * t * (t * (t * 6 - 15) + 10);
      for (const key of ["yaw", "elevation", "head", "surface", "zoom"] as const) {
        view[key] = move.from[key] + (move.to[key] - move.from[key]) * eased;
      }
      if (t === 1) move = undefined;
      return !!move;
    }

    function setCameraAxis(key: "yaw" | "elevation" | "zoom", value: number) {
      view[key] = value;
      if (move) move.from[key] = move.to[key] = value;
    }

    function draw(width: number, height: number): DiskRecordMarker[] {
      if (disposed || width <= 0 || height <= 0) return [];
      const ratio = Math.min(window.devicePixelRatio || 1, 1.75);
      if (ratio !== lastRatio || width !== cssWidth || height !== cssHeight) {
        renderer.setDrawingBufferSize(width, height, ratio);
        cssWidth = width;
        cssHeight = height;
        lastRatio = ratio;
      }
      const a = Math.sin(view.yaw), b = Math.cos(view.yaw);
      const s = Math.sin(view.elevation) * side, c = Math.cos(view.elevation);
      const wide = 1 - view.head - view.surface;
      focus.set(0, 0, 0);
      if (view.head) {
        head.getWorldPosition(headAnchor);
        focus.addScaledVector(headAnchor, view.head);
      }
      if (view.surface) {
        focus.y += rotor.position.y * view.surface;
        focus.z += RIM * 0.30 * view.surface;
      }
      camera.position.set(12 * a * c, 12 * s, 12 * b * c).add(focus);
      camera.up.set(-a * s, c, -b * s);
      camera.lookAt(focus);
      // Fit the projected cylinder and the two guide ends, including the
      // current stack height. The result fits narrow readers after an orbit.
      const h = stackTop + HALF + 0.17;
      let left = -RIM, right = RIM;
      let bottom = -(RIM * Math.abs(s) + h * c), top = -bottom;
      for (const x of [railStart - 0.1, railEnd + 0.1]) {
        for (const z of [SLIDE_Z - 0.24, SLIDE_Z + 0.24]) {
          const u = b * x - a * z, v = -(a * x + b * z) * s;
          left = Math.min(left, u); right = Math.max(right, u);
          bottom = Math.min(bottom, v - (h + 0.22) * c);
          top = Math.max(top, v + (h + 0.22) * c);
        }
      }
      const aspect = width / height;
      const wideHalf = Math.max((right - left) / aspect, top - bottom) * 0.55;
      const halfH = (wide * wideHalf + view.head * Math.max(0.65, 1.05 / aspect)
        + view.surface * Math.max(0.95, 1.70 / aspect)) / view.zoom;
      const cx = wide * (right + left) / 2, cy = wide * (top + bottom) / 2;
      camera.left = cx - halfH * aspect; camera.right = cx + halfH * aspect;
      camera.bottom = cy - halfH; camera.top = cy + halfH;
      camera.updateProjectionMatrix();
      renderer.render(scene, camera);
      if (shaderFailed) throw new Error("Disk shader unavailable");
      // The physical positions use the very same rotor matrix as the data face.
      // Projecting only their anchors keeps the letters upright from all views.
      return currentState ? projectDiskRecords(currentState, rotor.matrixWorld, camera, width, height) : [];
    }

    return {
      update, draw, dispose, advanceShot,
      orbit(dx: number, dy: number) {
        setCameraAxis("yaw", view.yaw - dx * 0.008);
        setCameraAxis("elevation", Math.max(0.22, Math.min(1.38, view.elevation + dy * 0.007 * side)));
      },
      setTop(value: boolean) {
        setCameraAxis("yaw", value ? -Math.PI / 2 : cameraViews[shot].yaw);
        setCameraAxis("elevation", value ? Math.PI / 2 : cameraViews[shot].elevation);
      },
      setZoom(value: number) { setCameraAxis("zoom", value); },
    };
  } catch (error) {
    dispose();
    throw error;
  }
}
