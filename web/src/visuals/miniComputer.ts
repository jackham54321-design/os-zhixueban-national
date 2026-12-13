import {
  BoxGeometry, BufferGeometry, CanvasTexture, CircleGeometry, CylinderGeometry,
  DirectionalLight, DoubleSide, ExtrudeGeometry, Group, HemisphereLight, Material,
  Mesh, MeshBasicMaterial, MeshStandardMaterial, OrthographicCamera, Path, PCFShadowMap,
  PlaneGeometry, Raycaster, RingGeometry, Scene, Shape, SphereGeometry, SRGBColorSpace,
  Texture, Vector2, Vector3, WebGLRenderer,
} from 'three';
import { RoundedBoxGeometry } from 'three/addons/geometries/RoundedBoxGeometry.js';
import { mergeGeometries } from 'three/addons/utils/BufferGeometryUtils.js';

type Part = 'cpu' | 'ram' | 'disk';
type Focus = Part | 'all';
interface ViewState {
  width: number; height: number; dpr: number; focus: Focus; split: boolean;
  yaw: number; pitch: number; time: number; flow: number; delta: number; motion: boolean;
  guided?: boolean;
}

const TAU = Math.PI * 2;

function roundedPath(path: Path | Shape, w: number, h: number, r: number) {
  const x = w / 2, y = h / 2;
  path.moveTo(-x + r, -y);
  path.lineTo(x - r, -y); path.quadraticCurveTo(x, -y, x, -y + r);
  path.lineTo(x, y - r); path.quadraticCurveTo(x, y, x - r, y);
  path.lineTo(-x + r, y); path.quadraticCurveTo(-x, y, -x, y - r);
  path.lineTo(-x, -y + r); path.quadraticCurveTo(-x, -y, -x + r, -y);
  return path;
}

function canvasMap(w: number, h: number, draw: (ctx: CanvasRenderingContext2D) => void) {
  const c = document.createElement('canvas');
  c.width = w; c.height = h;
  const ctx = c.getContext('2d');
  if (!ctx) throw new Error('Canvas 2D unavailable');
  draw(ctx);
  const map = new CanvasTexture(c);
  map.colorSpace = SRGBColorSpace;
  return map;
}

// A silk screen and copper artwork painted in board coordinates. Geometry above it
// carries the ports, sockets and components visible when the case is taken apart.
function boardMap() {
  return canvasMap(896, 576, c => {
    c.fillStyle = '#335a52'; c.fillRect(0, 0, 896, 576);
    c.lineCap = 'round'; c.lineJoin = 'round';
    let random = 72391;
    const roll = () => ((random = (1664525 * random + 1013904223) >>> 0) / 4294967296);
    for (let bank = 0; bank < 31; bank++) {
      const x = roll() * 830 + 17, y = roll() * 522 + 10;
      const s = roll() > .5 ? 1 : -1, t = roll() > .5 ? 1 : -1;
      const run = 22 + roll() * 66, elbow = 9 + roll() * 29;
      const tail = (11 + roll() * 42) * t, count = 2 + Math.floor(roll() * 4);
      c.strokeStyle = bank % 5 === 0 ? '#8b9871' : '#578174';
      c.lineWidth = 1.6;
      for (let i = 0; i < count; i++) {
        const a = x + i * 4.8, b = y + i * 4.8;
        const ex = a + (run + elbow) * s, ey = b + elbow * t + tail;
        c.beginPath(); c.moveTo(a, b); c.lineTo(a + run * s, b);
        c.lineTo(ex, b + elbow * t); c.lineTo(ex, ey); c.stroke();
        c.fillStyle = '#b5a47a'; c.beginPath(); c.arc(ex, ey, 2.5, 0, TAU); c.fill();
        c.fillStyle = '#304e47'; c.beginPath(); c.arc(ex, ey, 1.1, 0, TAU); c.fill();
      }
    }
    c.strokeStyle = '#8aa997'; c.lineWidth = 2;
    c.strokeRect(16, 16, 864, 544);
    for (const [x, y] of [[28, 30], [846, 30], [28, 533], [846, 533]]) {
      c.beginPath(); c.arc(x, y, 7, 0, TAU); c.stroke();
    }
  });
}

function platterMap() {
  return canvasMap(384, 384, c => {
    const cx = 192;
    const sheen = c.createConicGradient(-.45, cx, cx);
    const stops = ['#79918f', '#e8eee2', '#9faeac', '#dbe7e8', '#8e9aac', '#e5dfc7', '#9ca7a0', '#79918f'];
    stops.forEach((color, i) => sheen.addColorStop(i / (stops.length - 1), color));
    c.fillStyle = sheen; c.fillRect(0, 0, 384, 384);
    for (let r = 57; r < 191; r += 3.8) {
      c.strokeStyle = r % 2 < 1 ? 'rgba(49,77,80,.20)' : 'rgba(255,255,244,.32)'; c.lineWidth = 1;
      c.beginPath(); c.arc(cx, cx, r, 0, TAU); c.stroke();
    }
  });
}

function softShadowMap() {
  return canvasMap(192, 128, c => {
    c.scale(192, 128);
    const rad = c.createRadialGradient(.5, .51, .04, .5, .51, .50);
    rad.addColorStop(0, 'rgba(49,61,53,.35)'); rad.addColorStop(.45, 'rgba(58,65,55,.26)');
    rad.addColorStop(.71, 'rgba(56,66,56,.14)'); rad.addColorStop(1, 'rgba(51,64,51,0)');
    c.fillStyle = rad; c.fillRect(0, 0, 1, 1);
  });
}

export function createMiniComputer(canvas: HTMLCanvasElement) {
  const context=canvas.getContext("webgl2",{alpha:true,antialias:true,powerPreference:"low-power"});
  if(!context) throw new Error("WebGL 2 unavailable");
  const renderer = new WebGLRenderer({ canvas, context, alpha: true, antialias: true, powerPreference: 'low-power' });
  renderer.setClearColor(0xffffff, 0);
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = PCFShadowMap;
  renderer.shadowMap.autoUpdate = false;
  renderer.shadowMap.needsUpdate = true;
  const scene = new Scene();
  const camera = new OrthographicCamera(-3, 3, 2.5, -2.5, .1, 60);
  const machine = new Group(), base = new Group();
  const parts: Record<Part, Group> = { cpu: new Group(), ram: new Group(), disk: new Group() };
  const ids = Object.keys(parts) as Part[];
  scene.add(machine); machine.add(base, ...Object.values(parts));
  const textures: Texture[] = [], materials: Material[] = [];
  const library = new Map<string, BufferGeometry>();
  const solids = new Set<BufferGeometry>();
  function solid(color: string, metalness = .08, roughness = .48) {
    const m = new MeshStandardMaterial({ color, metalness, roughness }); materials.push(m); return m;
  }
  function litMap(texture: Texture, roughness: number, metalness = 0) {
    textures.push(texture);
    const m = new MeshStandardMaterial({ map: texture, roughness, metalness }); materials.push(m); return m;
  }
  const porcelain = solid('#e6e5d9'), rim = solid('#f4f0df'), side = solid('#b5b9aa');
  const dark = solid('#273632'), graphite = solid('#42524b'), rubber = solid('#333e38');
  const silver = solid('#a9b7aa', .46, .34), bright = solid('#d9e1ce', .32, .29);
  const gold = solid('#d3ac64', .3), board = solid('#42695a'), deepMint = solid('#427763');
  const mint = solid('#83cfab'), mintLight = solid('#bae0b9'), olive = solid('#8d9a4c');
  const lime = solid('#c4e867', .05, .36), limeEdge = solid('#a9c866'), ink = solid('#354736');
  const peach = solid('#f49769', .07, .37), peachLight = solid('#ffb487', .05, .40), rust = solid('#bc7156');
  const blue = solid('#72bfe1', .03, .34); blue.emissive.set('#2675ae'); blue.emissiveIntensity = .78;
  const blueWhite = solid('#caefff', .02); blueWhite.emissive.set('#67d1ff'); blueWhite.emissiveIntensity = 1.8;
  const glow = solid('#cbff74'); glow.emissive.set('#96c940'); glow.emissiveIntensity = .5;
  function cached(key: string, make: () => BufferGeometry) {
    let geom = library.get(key);
    if (!geom) { geom = make(); library.set(key, geom); }
    return geom;
  }
  function mesh(g: Group, geo: BufferGeometry, mat: Material, x: number, y: number, z: number) {
    const o = new Mesh(geo, mat); o.position.set(x, y, z); g.add(o); return o;
  }
  function box(g: Group, m: Material, x: number, y: number, z: number, w: number, h: number, d: number, r = 0) {
    return mesh(g, cached(`b${[w, h, d, r]}`, () => r ? new RoundedBoxGeometry(w, h, d, r > .08 ? 3 : 1, r) : new BoxGeometry(w, h, d)), m, x, y, z);
  }
  function cyl(g: Group, m: Material, x: number, y: number, z: number, radius: number, h: number, n = 24) {
    return mesh(g, cached(`c${[radius, h, n]}`, () => new CylinderGeometry(radius, radius, h, n)), m, x, y, z);
  }
  function strut(g: Group, m: Material, a: Vector3, b: Vector3, radius: number) {
    const d = b.clone().sub(a), mid = a.clone().add(b).multiplyScalar(.5);
    const o = cyl(g, m, mid.x, mid.y, mid.z, radius, d.length(), 8);
    o.quaternion.setFromUnitVectors(new Vector3(0, 1, 0), d.normalize());
  }
  function screw(g: Group, x: number, y: number, z: number, radius = .055) {
    cyl(g, graphite, x, y, z, radius, .014, 16);
    cyl(g, silver, x, y + .009, z, radius * .78, .013, 16);
    box(g, dark, x, y + .017, z, radius * .92, .006, radius * .19).rotation.y = -.55;
  }
  function topPlane(g: Group, m: Material, x: number, y: number, z: number, w: number, d: number) {
    const o = mesh(g, cached(`p${[w, d]}`, () => new PlaneGeometry(w, d)), m, x, y, z);
    o.rotation.x = -Math.PI / 2; return o;
  }
  function stamp(g: Group, word: string, x: number, y: number, z: number, width: number, depth: number, color: string) {
    const t = canvasMap(192, 54, c => {
      c.fillStyle = color; c.font = 'bold 38px ui-monospace, monospace'; c.textAlign = 'center'; c.textBaseline = 'middle'; c.fillText(word, 96, 28);
    });
    textures.push(t);
    const m = new MeshBasicMaterial({ map: t, transparent: true, depthWrite: false }); materials.push(m);
    topPlane(g, m, x, y, z, width, depth);
  }

  // The visible shell is a continuous beveled frame with an actual opening.
  for (const x of [-1.76, 1.76]) for (const z of [-1.02, 1.02]) {
    box(base, rubber, x, .09, z, .61, .18, .55, .085);
  }
  box(base, side, 0, .22, 0, 4.75, .31, 3.31, .15);
  box(base, dark, 0, .343, 0, 4.77, .125, 3.32, .061);
  const outer = roundedPath(new Shape(), 4.82, 3.40, .31) as Shape;
  outer.holes.push(roundedPath(new Path(), 4.34, 2.94, .17));
  const frame = new ExtrudeGeometry(outer, { depth: .28, bevelEnabled: true, bevelThickness: .065, bevelSize: .055, bevelSegments: 3, curveSegments: 7 });
  library.set('shell', frame); mesh(base, frame, porcelain, 0, .394, 0).rotation.x = -Math.PI / 2;
  box(base, dark, 0, .458, 0, 4.42, .17, 3.03, .08);
  box(base, board, 0, .558, 0, 4.22, .075, 2.83, .037);
  topPlane(base, litMap(boardMap(), .86), 0, .598, 0, 4.15, 2.76);
  for (const x of [-2.18, 2.18]) for (const z of [-1.49, 1.49]) screw(base, x, .74, z, .066);

  // Front-panel USB sockets, perforated grille, illuminated push button and the side vents.
  for (const x of [-1.63, -1.10]) {
    box(base, silver, x, .536, 1.761, .42, .174, .042, .042);
    box(base, dark, x, .539, 1.789, .336, .106, .018, .025);
    box(base, blue, x, .517, 1.801, .246, .025, .009, .006);
  }
  box(base, graphite, -.50, .54, 1.762, .27, .105, .042, .047);
  box(base, dark, -.50, .54, 1.786, .21, .06, .016, .024);
  for (let i = 0; i < 8; i++) for (let j = 0; j < 2; j++) {
    cyl(base, graphite, .27 + i * .083, .507 + .074 * j, 1.756, .023, .03, 10).rotation.x = Math.PI / 2;
  }
  cyl(base, graphite, 1.76, .55, 1.767, .114, .04).rotation.x = Math.PI / 2;
  cyl(base, mintLight, 1.76, .55, 1.791, .079, .018).rotation.x = Math.PI / 2;
  cyl(base, glow, 1.76, .55, 1.804, .032, .014).rotation.x = Math.PI / 2;
  for (let i = 0; i < 13; i++) box(base, graphite, 2.468, .54, -.91 + i * .135, .018, .16, .049, .009);

  // Rear corner blower. Each swept blade is shaped in the plane of the impeller.
  const fx = -1.53, fz = -.90;
  box(base, dark, fx, .687, fz, .92, .17, .91, .075);
  cyl(base, graphite, fx, .775, fz, .401, .04, 48);
  const blade = new Shape(); blade.moveTo(.08, -.027);
  blade.quadraticCurveTo(.21, -.095, .34, -.045); blade.quadraticCurveTo(.38, -.012, .345, .050);
  blade.quadraticCurveTo(.22, .032, .112, .093); blade.lineTo(.08, -.027);
  const fanBlade = new ExtrudeGeometry(blade, { depth: .028, bevelEnabled: false, curveSegments: 6 });
  fanBlade.rotateX(-Math.PI / 2); library.set('blade', fanBlade);
  const rotor = new Group();
  rotor.position.set(fx,.797,fz); base.add(rotor);
  for (let i = 0; i < 8; i++) mesh(rotor, fanBlade, silver, 0, 0, 0).rotation.y = i * TAU / 8;
  cyl(base, mintLight, fx, .844, fz, .131, .055, 32); cyl(base, deepMint, fx, .875, fz, .044, .008);
  for (const x of [-.38, .38]) for (const z of [-.37, .37]) screw(base, fx + x, .785, fz + z, .035);
  // Rear connector shield and tiny board-mounted passives give the cutaway its scale.
  for (let i = 0; i < 3; i++) {
    const x = -.69 + i * .38;
    box(base, silver, x, .763, -1.29, .30, .29, .31, .035);
    box(base, dark, x, .78, -1.124, .209, .13, .023, .018);
    box(base, gold, x, .752, -1.108, .16, .021, .012);
  }
  for (let i = 0; i < 7; i++) {
    box(base, gold, -1.69 + i * .115, .643, 1.16, .068, .069, .126, .014);
    box(base, rim, -1.69 + i * .115, .68, 1.16, .048, .012, .065);
  }
  for (let i = 0; i < 5; i++) {
    cyl(base, graphite, 1.91, .69, -.89 + i * .25, .077, .17, 16);
    cyl(base, bright, 1.91, .782, -.89 + i * .25, .064, .018, 16);
  }
  for (let i = 0; i < 8; i++) box(base, silver, -1.90, .74, -.14 + i * .11, .25, .19, .041, .016);

  const layout = { cpu: new Vector3(-.85, .615, .36), ram: new Vector3(.52, .62, -.78), disk: new Vector3(1.17, .622, .55) };
  const offsets = { cpu: new Vector3(-.32, .76, .23), ram: new Vector3(.07, 1.04, -.25), disk: new Vector3(.36, .55, .28) };
  for (const id of ids) { parts[id].position.copy(layout[id]); parts[id].userData.part = id; }

  const processor = parts.cpu;
  box(base, graphite, layout.cpu.x, .633, layout.cpu.z, 1.50, .066, 1.31, .03);
  box(base, dark, layout.cpu.x, .665, layout.cpu.z, 1.22, .034, 1.07, .016);
  for (let col = 0; col < 10; col++) for (let row = 0; row < 8; row++) {
    if (col >= 4 && col <= 5 && row >= 3 && row <= 4) continue;
    box(base, gold, layout.cpu.x - .466 + col * .103, .686, layout.cpu.z - .34 + row * .097, .045, .013, .037);
  }
  box(processor, silver, 0, .091, 0, 1.50, .12, 1.34, .051);
  box(processor, dark, 0, .16, 0, 1.37, .085, 1.22, .04);
  for (let i = 0; i < 13; i++) {
    const p = -.54 + i * .09;
    for (const s of [-1, 1]) {
      box(processor, gold, p, .205, s * .614, .046, .07, .122, .011);
      box(processor, gold, s * .665, .205, p * .89, .12, .07, .043, .01);
    }
  }
  box(processor, olive, 0, .257, 0, 1.30, .146, 1.15, .06);
  box(processor, limeEdge, 0, .343, 0, 1.22, .135, 1.075, .061);
  box(processor, lime, 0, .426, 0, 1.15, .16, 1.006, .077);
  // The CPU face is a physical inset on its enamel cap, seen from the front of the chassis.
  for (const x of [-.175, .175]) cyl(processor, ink, x, .51, -.086, .043, .018, 20);
  const smile = [new Vector3(-.142, .515, .047), new Vector3(-.083, .515, .103), new Vector3(0, .515, .121), new Vector3(.083, .515, .103), new Vector3(.142, .515, .047)];
  for (let i = 1; i < smile.length; i++) strut(processor, ink, smile[i - 1], smile[i], .017);
  stamp(processor, 'CPU', 0, .511, .333, .52, .14, '#455438');
  cyl(processor, bright, -.491, .506, -.403, .027, .009, 16);

  const memory = parts.ram;
  for (const z of [-.195, .195]) {
    box(base, dark, layout.ram.x, .66, layout.ram.z + z, 1.99, .10, .177, .035);
    box(base, rubber, layout.ram.x, .708, layout.ram.z + z, 1.79, .034, .090, .012);
    for (let i = 0; i < 16; i++) box(base, gold, layout.ram.x - .805 + i * .108, .727, layout.ram.z + z, .041, .011, .043);
    box(memory, gold, 0, .135, z, 1.74, .175, .07, .022);
    box(memory, deepMint, 0, .474, z, 1.90, .633, .097, .047);
    box(memory, mint, 0, .526, z, 1.84, .55, .142, .055);
    box(memory, mintLight, 0, .785, z, 1.77, .073, .156, .035);
    for (let i = 0; i < 5; i++) {
      const x = -.69 + i * .345;
      box(memory, deepMint, x, .502, z + .080, .232, .284, .042, .023);
      box(memory, graphite, x, .505, z + .104, .192, .227, .018, .014);
      box(memory, mintLight, x, .58, z + .116, .105, .018, .006);
    }
    for (const s of [-1, 1]) {
      box(base, rim, layout.ram.x + .968 * s, layout.ram.y + .212, layout.ram.z + z, .133, .259, .188, .042).rotation.z = -.13 * s;
      cyl(memory, gold, .805 * s, .703, z + .078, .028, .016, 12).rotation.x = Math.PI / 2;
    }
  }
  stamp(memory, 'RAM', -.38, .825, .195, .43, .115, '#405a49');

  const drive = parts.disk;
  box(base, dark, layout.disk.x, .633, layout.disk.z, 1.43, .069, 1.38, .032);
  for (const x of [-.58, .58]) for (const z of [-.55, .55]) {
    cyl(base, rubber, layout.disk.x + x, .676, layout.disk.z + z, .094, .039, 16);
    screw(base, layout.disk.x + x, .699, layout.disk.z + z, .046);
  }
  box(base, graphite, layout.disk.x - .45, .708, layout.disk.z, .165, .077, .55, .02);
  for (let i = 0; i < 6; i++) box(base, gold, layout.disk.x - .45, .752, layout.disk.z - .19 + i * .075, .113, .013, .035);
  box(drive, rust, 0, .117, 0, 1.48, .205, 1.48, .10);
  box(drive, peach, 0, .230, 0, 1.47, .183, 1.48, .09);
  box(drive, peachLight, 0, .318, 0, 1.38, .091, 1.40, .045);
  const px = -.068, pz = -.08;
  cyl(drive, rust, px, .373, pz, .539, .036, 64);
  cyl(drive, bright, px, .404, pz, .487, .053, 64);
  const disc = mesh(drive, cached('platter', () => new CircleGeometry(.482, 64)), litMap(platterMap(), .34, .27), px, .434, pz);
  disc.rotation.x = -Math.PI / 2;
  cyl(drive, graphite, px, .443, pz, .143, .034, 40);
  cyl(drive, bright, px, .469, pz, .11, .038, 32);
  cyl(drive, silver, px, .491, pz, .039, .014, 16);
  for (let i = 0; i < 4; i++) {
    const angle = TAU * i / 4;
    cyl(drive, dark, px + Math.cos(angle) * .076, .491, pz + Math.sin(angle) * .076, .012, .009, 8);
  }
  cyl(drive, rust, .475, .401, .424, .143, .082, 32);
  const arm = new Shape(); arm.moveTo(-.10, -.055); arm.lineTo(.072, -.081); arm.lineTo(.134, .073);
  arm.lineTo(.099, .126); arm.lineTo(-.253, .413); arm.lineTo(-.294, .396); arm.lineTo(-.113, .114); arm.closePath();
  const armGeo = new ExtrudeGeometry(arm, { depth: .026, bevelEnabled: true, bevelSize: .012, bevelThickness: .012, bevelSegments: 1 });
  armGeo.rotateX(-Math.PI / 2); library.set('drive arm', armGeo);
  mesh(drive, armGeo, silver, .43, .461, .411);
  cyl(drive, graphite, .475, .489, .424, .077, .044, 24);
  cyl(drive, bright, .475, .514, .424, .043, .014, 20);
  for (const x of [-.59, .59]) for (const z of [-.60, .60]) screw(drive, x, .369, z, .037);
  stamp(drive, 'HDD', -.25, .369, .515, .41, .115, '#854c36');

  // The data packets follow these exact traces, including the pins under lifted modules.
  const traceY = .632;
  const v = (x: number, z: number) => new Vector3(x, traceY, z);
  const diskBus = [v(.48, .36), v(.39, .36), v(.29, .26), v(.29, -.16), v(.42, -.29), v(.70, -.29), v(.83, -.42), v(.83, -.51)];
  const cpuBus = [v(.30, -.56), v(.30, -.33), v(.14, -.17), v(.14, .60), v(-.02, .76), v(-.18, .76)];
  for (const path of [diskBus, cpuBus]) for (let j = 1; j < path.length; j++) {
    strut(base, blue, path[j - 1], path[j], .026);
    const d = new Vector3(.058, -.007, .045);
    strut(base, silver, path[j - 1].clone().add(d), path[j].clone().add(d), .010);
  }
  for (const p of [diskBus[2], cpuBus[2], cpuBus[4]]) cyl(base, blue, p.x, traceY, p.z, .044, .018, 16);

  // Consolidate by finish and independently moving assembly. The visual detail
  // has a fixed draw cost regardless of the number of pins, tracks and screws.
  function batch(group: Group) {
    const batches = new Map<Material, BufferGeometry[]>();
    for (const child of [...group.children]) {
      if (!(child instanceof Mesh) || Array.isArray(child.material)) continue;
      child.updateMatrix();
      const raw = child.geometry as BufferGeometry;
      const geo = raw.index ? raw.toNonIndexed() : raw.clone(); geo.applyMatrix4(child.matrix);
      const entry = batches.get(child.material) ?? []; entry.push(geo); batches.set(child.material, entry);
      group.remove(child);
    }
    for (const [m, items] of batches) {
      const joined = mergeGeometries(items);
      for (const item of items) item.dispose();
      if (!joined) continue;
      const object = new Mesh(joined, m); object.castShadow = !m.transparent; object.receiveShadow = !m.transparent;
      group.add(object); solids.add(joined);
    }
  }
  for (const g of [rotor,base, ...Object.values(parts)]) batch(g);
  rotor.children.forEach(blade => { blade.castShadow = false; });
  const shadowTexture = softShadowMap(); textures.push(shadowTexture);
  const shadowMat = new MeshBasicMaterial({ map: shadowTexture, transparent: true, depthWrite: false, side: DoubleSide }); materials.push(shadowMat);
  topPlane(machine, shadowMat, .12, -.021, .07, 7.04, 5.47);
  const packetGeo = new SphereGeometry(.083, 12, 8); solids.add(packetGeo);
  const signalGeometry = new RingGeometry(.102, .137, 40);
  const signalInk = new MeshBasicMaterial({ color: "#2048ee", transparent:true, depthWrite:false, depthTest:false });
  solids.add(signalGeometry); materials.push(signalInk);
  const signal = new Mesh(signalGeometry, signalInk);
  signal.renderOrder=5;
  machine.add(signal);
  const packets = Array.from({ length: 3 }, (_, i) => {
    const p = new Mesh(packetGeo, blueWhite); p.scale.setScalar(1 - .21 * i); p.visible = false; machine.add(p); return p;
  });

  scene.add(new HemisphereLight(0xfffcf0, 0xc7d2c1, 2.05));
  const key = new DirectionalLight(0xfff0d9, 2.25); key.position.set(-3.5, 7, 4.4); key.castShadow = true;
  key.shadow.mapSize.set(1024, 1024);
  Object.assign(key.shadow.camera, { left: -4.3, right: 4.3, top: 4.3, bottom: -4.3, near: .5, far: 15 });
  key.shadow.normalBias = .013; key.shadow.bias = -.0003; key.shadow.radius = 2.2;
  scene.add(key);
  const fill = new DirectionalLight(0xc9e4ed, 1.02); fill.position.set(4, 3.7, -3); scene.add(fill);

  const raycaster = new Raycaster(), ndc = new Vector2(), target = new Vector3(0, .51, 0), desired = new Vector3();
  const off = new Vector3(), tmp = new Vector3();
  let width = 0, height = 0, ratio = 0, split = 0, framing = 1, initialized = false, disposed = false;
  const focusHeight = { cpu: .23, ram: .43, disk: .24 };

  function render(s: ViewState) {
    if (disposed || s.width <= 0 || s.height <= 0) return false;
    const dpi = Math.min(Math.max(s.dpr || 1, 1), 2);
    if (width !== s.width || height !== s.height || ratio !== dpi) {
      width = s.width; height = s.height; ratio = dpi;
      renderer.setPixelRatio(ratio); renderer.setSize(width, height, false);
    }
    const k = initialized && s.motion ? 1 - Math.exp(-Math.min(.1, Math.max(.001, s.delta)) * 9.5) : 1;
    const splitGoal = Number(s.split), oldSplit = split;
    split += (splitGoal - split) * k;
    if (Math.abs(split - splitGoal) < .0008) split = splitGoal;
    if (split !== oldSplit || !initialized) renderer.shadowMap.needsUpdate = true;
    for (const id of ids) parts[id].position.copy(layout[id]).addScaledVector(offsets[id], split);
    const aspect = width / height;
    const elevation = Math.max(.22, Math.min(1.37, .77 + s.pitch));
    const yaw = .52 + s.yaw;
    let zoom: number;
    if (s.focus === 'all') {
      desired.set(.025, .54 + split * .43, .025);
      const projectedWidth = Math.abs(Math.cos(yaw)) * 4.88 + Math.abs(Math.sin(yaw)) * 3.50;
      const groundSpan = Math.abs(Math.sin(yaw)) * 4.88 + Math.abs(Math.cos(yaw)) * 3.50;
      const projectedHeight = groundSpan * Math.sin(elevation) + (.76 + split * .68) * Math.cos(elevation);
      zoom = Math.max((projectedWidth + .60 + split * .58) / aspect, projectedHeight + .45);
      if (s.guided && s.motion && s.flow >= 0 && s.flow <= 1) {
        // Ease through RAM so the camera never jumps when the active bus changes.
        const amount = Math.sin(Math.PI*s.flow) ** 2;
        const from = s.flow < .5 ? parts.disk : parts.ram;
        const to = s.flow < .5 ? parts.ram : parts.cpu;
        const t = (s.flow < .5 ? s.flow : s.flow - .5) * 2;
        tmp.lerpVectors(from.position, to.position, t*t*(3-2*t));
        tmp.y += .22;
        desired.lerp(tmp, .105*amount);
        zoom *= 1 - .055*amount;
      }
    } else {
      desired.copy(parts[s.focus].position); desired.y += focusHeight[s.focus];
      zoom = Math.max(s.focus === 'ram' ? 3.02 : 2.84, 3.15 / aspect);
    }
    target.lerp(desired, k); framing += (zoom - framing) * k;
    if (target.distanceToSquared(desired) < .000001) target.copy(desired);
    if (Math.abs(zoom - framing) < .001) framing = zoom;
    camera.top = framing / 2; camera.bottom = -camera.top; camera.right = camera.top * aspect; camera.left = -camera.right;
    off.set(Math.sin(yaw) * Math.cos(elevation), Math.sin(elevation), Math.cos(yaw) * Math.cos(elevation));
    camera.position.copy(target).addScaledVector(off, 13); camera.lookAt(target); camera.updateProjectionMatrix(); camera.updateMatrixWorld();

    const active = s.flow >= 0 && s.flow <= 1;
    signal.visible = active && s.flow < 1;
    if(active && s.motion) rotor.rotation.y = -s.flow * Math.PI * 8;
    if (active) {
      const first = s.flow < .5, path = first ? diskBus : cpuBus;
      const from: Part = first ? 'disk' : 'ram', to: Part = first ? 'ram' : 'cpu';
      const a = path[0].clone().addScaledVector(offsets[from], split); a.y += first ? .23 : .42;
      const b = path[path.length - 1].clone().addScaledVector(offsets[to], split); b.y += first ? .42 : .23;
      const route = [a, ...path, b], lengths: number[] = [0];
      for (let i = 1; i < route.length; i++) lengths.push(lengths[i - 1] + route[i - 1].distanceTo(route[i]));
      const t = first ? s.flow * 2 : (s.flow - .5) * 2;
      for (let i = 0; i < packets.length; i++) {
        const distance = Math.max(0, t - i * .046) * lengths[lengths.length - 1];
        let j = 1; while (j < lengths.length - 1 && distance > lengths[j]) j++;
        tmp.lerpVectors(route[j - 1], route[j], (distance - lengths[j - 1]) / Math.max(.0001, lengths[j] - lengths[j - 1]));
        packets[i].position.copy(tmp); packets[i].position.y += .057; packets[i].visible = i === 0 || t > i * .046;
      }
      signal.position.copy(packets[0].position);
      signal.quaternion.copy(camera.quaternion);
      signal.scale.setScalar(1.1 + .16*Math.sin(s.flow*32));
    } else for (const p of packets) p.visible = false;
    renderer.render(scene, camera); initialized = true;
    return split !== splitGoal || framing !== zoom || !target.equals(desired);
  }
  function pick(x: number, y: number): Part | null {
    if (!initialized || disposed || x < 0 || y < 0 || x > width || y > height) return null;
    ndc.set(x / width * 2 - 1, 1 - y / height * 2); raycaster.setFromCamera(ndc, camera);
    const hit = raycaster.intersectObjects([base, ...Object.values(parts)], true)[0];
    return (hit?.object.parent?.userData.part as Part | undefined) ?? null;
  }
  function dispose() {
    if (disposed) return;
    disposed = true; for (const g of [...library.values(), ...solids]) g.dispose();
    for (const m of materials) m.dispose(); for (const t of textures) t.dispose();
    key.shadow.map?.dispose(); renderer.dispose();
  }
  return { render, pick, dispose };
}
