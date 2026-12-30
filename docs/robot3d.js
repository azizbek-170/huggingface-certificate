// Zukkobekning 3D ko'rinishi. Rasm fayli yo'q: hammasi shu yerda, kod bilan yasalgan.
import * as THREE from "./vendor/three.js";

const TURQUOISE = 0x4fe3d2;
const AMBER = 0xf3a92f;

// Burchaklari yumaloq quti bilan shar orasidagi shakl. power qancha katta bo'lsa, shuncha qutiga o'xshaydi.
function softBox(width, height, depth, power, detail = 96) {
  const shape = new THREE.SphereGeometry(1, detail, detail);
  const place = shape.attributes.position, normal = shape.attributes.normal;
  const size = [width, height, depth], v = new THREE.Vector3(), n = new THREE.Vector3();
  for (let i = 0; i < place.count; i++) {
    v.fromBufferAttribute(place, i);
    const k = (Math.abs(v.x) ** power + Math.abs(v.y) ** power + Math.abs(v.z) ** power) ** (-1 / power);
    v.multiplyScalar(k);
    n.set(...v.toArray().map((c, axis) => (Math.sign(c) * Math.abs(c) ** (power - 1)) / size[axis])).normalize();
    place.setXYZ(i, v.x * width, v.y * height, v.z * depth);
    normal.setXYZ(i, n.x, n.y, n.z);
  }
  return shape;
}

const HEAD = { w: 1.32, h: 1.02, d: 1.02, power: 3 };
// Bosh yuzasidagi (x, y) nuqtaning chuqurligi
function headDepth(x, y) {
  const rest = 1 - Math.abs(x / HEAD.w) ** HEAD.power - Math.abs(y / HEAD.h) ** HEAD.power;
  return HEAD.d * Math.max(rest, 0) ** (1 / HEAD.power);
}

// Bosh yuzasiga yopishgan yumaloq bo'lak: oyna, ko'z
function patch(cx, cy, w, h, power, lift, bulge = 0) {
  const rings = 28, around = 96, points = [], faces = [];
  for (let r = 0; r <= rings; r++) {
    for (let a = 0; a < around; a++) {
      const t = (a / around) * Math.PI * 2, q = r / rings, c = Math.cos(t), s = Math.sin(t);
      const x = cx + Math.sign(c) * Math.abs(c) ** (2 / power) * w * q;
      const y = cy + Math.sign(s) * Math.abs(s) ** (2 / power) * h * q;
      points.push(x, y, headDepth(x, y) + lift * (1 - q ** 10) + bulge * (1 - q * q));
      if (r < rings) {
        const i = r * around + a, j = r * around + ((a + 1) % around);
        faces.push(i, i + around, j, j, i + around, j + around);
      }
    }
  }
  const shape = new THREE.BufferGeometry();
  shape.setAttribute("position", new THREE.Float32BufferAttribute(points, 3));
  shape.setIndex(faces);
  shape.computeVertexNormals();
  return shape;
}

// Bosh yuzasi bo'ylab ingichka naycha: oyna hoshiyasi, chok, tabassum
function line(points, thickness, lift, closed) {
  const path = points.map(([x, y]) => new THREE.Vector3(x, y, headDepth(x, y) + lift));
  return new THREE.TubeGeometry(new THREE.CatmullRomCurve3(path, closed), 160, thickness, 12, closed);
}
const outline = (w, h, power, cy) =>
  Array.from({ length: 64 }, (_, i) => {
    const t = (i / 64) * Math.PI * 2, c = Math.cos(t), s = Math.sin(t);
    return [Math.sign(c) * Math.abs(c) ** (2 / power) * w, cy + Math.sign(s) * Math.abs(s) ** (2 / power) * h];
  });

function glowPicture() {
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = 128;
  const pen = canvas.getContext("2d"), light = pen.createRadialGradient(64, 64, 0, 64, 64, 64);
  light.addColorStop(0, "rgba(255,255,255,1)");
  light.addColorStop(0.25, "rgba(255,255,255,.35)");
  light.addColorStop(1, "rgba(255,255,255,0)");
  pen.fillStyle = light;
  pen.fillRect(0, 0, 128, 128);
  return new THREE.CanvasTexture(canvas);
}

// Ko'krakdagi Z nishoni
function badgePicture() {
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = 256;
  const pen = canvas.getContext("2d");
  pen.fillStyle = "#f3a92f";
  pen.fillRect(0, 0, 256, 256);
  pen.strokeStyle = "#3a2204";
  pen.lineWidth = 26;
  pen.lineCap = pen.lineJoin = "round";
  pen.stroke(new Path2D("M84 84h88l-88 88h88"));
  const picture = new THREE.CanvasTexture(canvas);
  picture.colorSpace = THREE.SRGBColorSpace;
  return picture;
}

// Yaltiroq yuzalarda aks etadigan yoritgichlar: studiyadagi kabi yorug' taxtalar
function studio(renderer) {
  const room = new THREE.Scene();
  room.background = new THREE.Color(0x070b1c);
  const panel = (color, power, w, h, x, y, z) => {
    const paint = new THREE.MeshBasicMaterial({ color: new THREE.Color(color).multiplyScalar(power), side: THREE.DoubleSide });
    const board = new THREE.Mesh(new THREE.PlaneGeometry(w, h), paint);
    board.position.set(x, y, z);
    board.lookAt(0, 0, 0);
    room.add(board);
  };
  panel(0xffffff, 9, 5, 2.2, -4, 6, 4);
  panel(0xdfe8ff, 2.2, 3, 7, -7, 1, 3);
  panel(0x3d6bff, 14, 2, 9, 7, 1, -3);
  panel(0x3cc7b8, 7, 1.2, 7, -6, 0, -5);
  panel(0xf3a92f, 3, 7, 1, 1, -5, 5);
  const maker = new THREE.PMREMGenerator(renderer);
  const light = maker.fromScene(room, 0.03).texture;
  maker.dispose();
  return light;
}

export function start(canvas) {
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true });
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.05;
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFShadowMap;
  renderer.shadowMap.autoUpdate = false; // soya har kadrda emas, ba'zan yangilanadi

  let quality = Math.min(devicePixelRatio, 2); // sekin qurilmada o'zi pasayadi
  const scene = new THREE.Scene();
  scene.environment = studio(renderer);
  scene.fog = new THREE.Fog(0x070b1c, 9, 19);
  const camera = new THREE.PerspectiveCamera(30, 1, 0.1, 60);

  const shell = new THREE.MeshPhysicalMaterial({ color: 0xe9edf5, roughness: 0.34, clearcoat: 0.8, clearcoatRoughness: 0.16 });
  const glass = new THREE.MeshPhysicalMaterial({ color: 0x03050d, roughness: 0.12, clearcoat: 1, clearcoatRoughness: 0.04 });
  const metal = new THREE.MeshStandardMaterial({ color: 0x2a3142, metalness: 0.95, roughness: 0.36 });
  const rubber = new THREE.MeshStandardMaterial({ color: 0x0b0f1c, roughness: 0.62, metalness: 0.3 });
  const blue = new THREE.MeshPhysicalMaterial({ color: 0x1f49b8, roughness: 0.3, metalness: 0.45, clearcoat: 0.7 });
  const lamp = (color, power) => new THREE.MeshBasicMaterial({ color: new THREE.Color(color).multiplyScalar(power), toneMapped: true });
  const cyanLamp = lamp(TURQUOISE, 2.6), amberLamp = lamp(AMBER, 2.4);
  const glowMap = glowPicture();

  const add = (parent, shape, material, x = 0, y = 0, z = 0) => {
    const mesh = new THREE.Mesh(shape, material);
    mesh.position.set(x, y, z);
    mesh.castShadow = mesh.receiveShadow = !material.isMeshBasicMaterial;
    parent.add(mesh);
    return mesh;
  };
  const glow = (parent, color, size, power, x, y, z) => {
    const paint = new THREE.SpriteMaterial({ map: glowMap, color, opacity: power, blending: THREE.AdditiveBlending, depthWrite: false, fog: false });
    const spot = new THREE.Sprite(paint);
    spot.scale.setScalar(size);
    spot.position.set(x, y, z);
    parent.add(spot);
    return spot;
  };

  const robot = new THREE.Group();
  scene.add(robot);

  // ----- Bosh -----
  const head = new THREE.Group();
  head.position.y = 0.72;
  robot.add(head);
  add(head, softBox(HEAD.w, HEAD.h, HEAD.d, HEAD.power, 128), shell);
  add(head, patch(0, -0.04, 1.0, 0.62, 3.4, 0.035), glass);
  add(head, line(outline(1.0, 0.62, 3.4, -0.04), 0.03, 0.012, true), metal);
  // Choklar: peshona va yon tomonlar
  for (const side of [-1, 1]) {
    add(head, line([[side * 0.34, 0.985], [side * 0.36, 0.86], [side * 0.46, 0.74], [side * 0.72, 0.7]], 0.008, 0, false), rubber);
    add(head, line([[side * 0.5, -0.94], [side * 0.56, -0.8], [side * 0.78, -0.74]], 0.008, 0, false), rubber);
  }
  add(head, line([[-0.14, 0.86], [0.14, 0.86]], 0.016, 0.004, false), cyanLamp);

  const face = new THREE.Group();
  head.add(face);
  for (const side of [-1, 1]) {
    add(face, patch(side * 0.4, 0.04, 0.115, 0.205, 2.5, 0.05, 0.008), cyanLamp);
    glow(face, TURQUOISE, 1.25, 0.42, side * 0.4, 0.04, 1.12);
  }
  add(face, line(Array.from({ length: 13 }, (_, i) => {
    const x = (i - 6) / 6;
    return [x * 0.19, -0.31 + x * x * 0.075];
  }), 0.021, 0.05, false), cyanLamp);

  // Quloqlar
  for (const side of [-1, 1]) {
    const ear = new THREE.Group();
    ear.position.set(side * 1.3, -0.02, 0);
    ear.rotation.z = (-side * Math.PI) / 2;
    head.add(ear);
    add(ear, new THREE.CylinderGeometry(0.4, 0.46, 0.22, 64), metal);
    add(ear, new THREE.CylinderGeometry(0.31, 0.36, 0.14, 64), blue, 0, 0.16);
    const ring = add(ear, new THREE.TorusGeometry(0.235, 0.022, 16, 64), amberLamp, 0, 0.235);
    ring.rotation.x = Math.PI / 2;
    add(ear, new THREE.CylinderGeometry(0.13, 0.17, 0.08, 48), metal, 0, 0.25);
    glow(ear, AMBER, 1.1, 0.3, 0, 0.3, 0);
  }
  // Antenna
  add(head, new THREE.CylinderGeometry(0.13, 0.19, 0.12, 48), metal, 0, 1.03);
  add(head, new THREE.CylinderGeometry(0.028, 0.04, 0.34, 24), metal, 0, 1.24);
  add(head, new THREE.SphereGeometry(0.095, 40, 40), amberLamp, 0, 1.46);
  const beacon = glow(head, AMBER, 1.2, 0.6, 0, 1.46, 0.05);

  // ----- Bo'yin -----
  for (let i = 0; i < 5; i++) {
    const ring = add(robot, new THREE.TorusGeometry(0.36 + i * 0.022, 0.062, 20, 72), i % 2 ? metal : rubber, 0, -0.28 - i * 0.095);
    ring.rotation.x = Math.PI / 2;
  }
  add(robot, new THREE.CylinderGeometry(0.32, 0.42, 0.62, 48), rubber, 0, -0.46);
  for (const side of [-1, 1]) {
    const pipe = new THREE.CatmullRomCurve3([[0.3, -0.18, 0.34], [0.47, -0.42, 0.42], [0.44, -0.72, 0.4]].map(([x, y, z]) => new THREE.Vector3(side * x, y, z)));
    add(robot, new THREE.TubeGeometry(pipe, 40, 0.035, 14), metal);
  }

  // ----- Tana -----
  add(robot, softBox(1.22, 1.15, 0.8, 2.7), shell, 0, -1.86, 0);
  const collar = add(robot, new THREE.TorusGeometry(0.6, 0.1, 24, 96), metal, 0, -0.84, 0.02);
  collar.rotation.x = Math.PI / 2;
  collar.scale.set(1.15, 1, 1);
  const badge = new THREE.Group();
  badge.position.set(0, -1.5, 0.79);
  badge.rotation.x = -0.1;
  robot.add(badge);
  const disc = add(badge, new THREE.CylinderGeometry(0.31, 0.35, 0.1, 72), metal);
  disc.rotation.x = Math.PI / 2;
  add(badge, new THREE.TorusGeometry(0.255, 0.02, 16, 72), amberLamp, 0, 0, 0.055);
  add(badge, new THREE.CircleGeometry(0.235, 64), new THREE.MeshPhysicalMaterial({ map: badgePicture(), emissive: 0xffffff, emissiveMap: badgePicture(), emissiveIntensity: 0.55, roughness: 0.25, clearcoat: 1 }), 0, 0, 0.057);
  glow(badge, AMBER, 1.5, 0.26, 0, 0, 0.1);

  for (const side of [-1, 1]) {
    // Yelka
    const shoulder = new THREE.Group();
    shoulder.position.set(side * 1.42, -1.42, -0.02);
    shoulder.rotation.z = -side * 0.26;
    robot.add(shoulder);
    add(shoulder, new THREE.SphereGeometry(0.44, 64, 64), rubber, -side * 0.12, -0.1);
    add(shoulder, softBox(0.52, 0.5, 0.56, 2.6), shell);
    const band = add(shoulder, new THREE.TorusGeometry(0.505, 0.03, 16, 80), blue, 0, -0.13);
    band.rotation.x = Math.PI / 2;
    band.scale.set(1, 1.07, 1);
    add(shoulder, softBox(0.05, 0.15, 0.03, 4, 32), cyanLamp, side * 0.2, 0.1, 0.545);
    glow(shoulder, TURQUOISE, 0.8, 0.3, side * 0.2, 0.1, 0.62);
    // Qo'l
    add(shoulder, new THREE.CapsuleGeometry(0.25, 0.9, 16, 48), metal, side * 0.1, -0.85);
    add(shoulder, softBox(0.33, 0.55, 0.35, 3), shell, side * 0.14, -1.3);
  }

  // ----- Orqa fon: yorug' halqali eshik -----
  const gate = new THREE.Group();
  gate.position.set(0, 0.1, -3.6);
  scene.add(gate);
  const plate = new THREE.MeshStandardMaterial({ color: 0x18213c, metalness: 0.85, roughness: 0.45 });
  for (const [radius, tube, depth] of [[3.15, 0.2, 0], [3.85, 0.34, 0.5], [4.85, 0.5, 1.1]]) {
    add(gate, new THREE.TorusGeometry(radius, tube, 8, 120), plate, 0, 0, depth);
  }
  for (let i = 0; i < 24; i++) {
    const angle = (i / 24) * Math.PI * 2, rib = add(gate, new THREE.BoxGeometry(0.75, 0.16, 0.5), plate, Math.cos(angle) * 3.5, Math.sin(angle) * 3.5, 0.45);
    rib.rotation.z = angle;
  }
  const strips = new THREE.Group();
  gate.add(strips);
  for (const [from, length, color] of [[0.25, 1.15, 0x4f86ff], [1.75, 0.9, 0x4f86ff], [3.0, 1.2, TURQUOISE], [4.6, 0.5, 0x4f86ff], [5.5, 0.55, TURQUOISE]]) {
    const strip = add(strips, new THREE.TorusGeometry(3.42, 0.045, 10, 80, length), lamp(color, 3.2), 0, 0, 0.62);
    strip.rotation.z = from;
    for (let k = 0; k <= 4; k++) {
      const a = from + (length * k) / 4;
      glow(strips, color, 1.9, 0.2, Math.cos(a) * 3.42, Math.sin(a) * 3.42, 0.75);
    }
  }
  glow(scene, 0x2f55e8, 11, 0.75, 0.5, 0.3, -4.4);
  glow(scene, 0x5a86ff, 5.5, 0.3, 1.1, 0.9, -2.6);

  // ----- Chiroqlar -----
  const key = new THREE.SpotLight(0xfff4e2, 95, 20, 0.5, 0.7);
  key.position.set(-3.4, 5.2, 5.4);
  key.castShadow = true;
  key.shadow.mapSize.set(1024, 1024);
  key.shadow.bias = -0.0004;
  key.shadow.normalBias = 0.03;
  key.shadow.radius = 5;
  key.target.position.set(0, -0.4, 0);
  const rim = new THREE.DirectionalLight(0x4d7dff, 5.5);
  rim.position.set(4.5, 2.2, -3);
  const rim2 = new THREE.DirectionalLight(0x3cc7b8, 1.8);
  rim2.position.set(-4.5, 0.5, -3);
  scene.add(key, key.target, rim, rim2);

  // ----- O'lcham: keng ekranda robot o'ngda, telefonda yozuv ostida -----
  function resize() {
    const { clientWidth: width, clientHeight: height } = canvas;
    if (!width || !height) return;
    renderer.setPixelRatio(quality);
    renderer.setSize(width, height, false);
    camera.aspect = width / height;
    const wide = width > 1080;
    camera.position.set(0, 0.1, wide ? 9.3 : 9.6);
    camera.lookAt(0, -0.1, 0);
    if (wide) camera.setViewOffset(width, height, -width * 0.22, -height * 0.035, width, height);
    else camera.clearViewOffset();
    camera.updateProjectionMatrix();
    renderer.shadowMap.needsUpdate = true;
    draw(performance.now());
  }

  const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const look = { x: -0.32, y: 0.02 }, now = { ...look };
  let visible = true, nextBlink = 2500;
  function draw(time) {
    if (!still) {
      now.x += (look.x - now.x) * 0.06;
      now.y += (look.y - now.y) * 0.06;
      robot.position.y = Math.sin(time / 1500) * 0.025;
      beacon.material.opacity = 0.5 + Math.sin(time / 700) * 0.18;
      strips.rotation.z = time / 26000;
      if (time > nextBlink + 150) nextBlink = time + 2600 + Math.random() * 3000;
      const closing = time > nextBlink ? Math.sin(((time - nextBlink) / 150) * Math.PI) : 0;
      face.scale.y = 1 - closing * 0.92;
    }
    head.rotation.set(now.y, now.x, -now.x * 0.08);
    robot.rotation.y = now.x * 0.35;
    renderer.render(scene, camera);
  }
  new ResizeObserver(resize).observe(canvas);
  resize();
  if (still) return;
  addEventListener("pointermove", (event) => {
    const box = canvas.getBoundingClientRect(), wide = box.width > 1080;
    const x = (event.clientX - box.left) / box.width - (wide ? 0.72 : 0.5);
    look.x = Math.max(-0.75, Math.min(0.5, x * 1.1));
    look.y = Math.max(-0.22, Math.min(0.3, ((event.clientY - box.top) / box.height - 0.4) * 0.6));
  });
  // Ekranda ko'rinmasa, chizilmaydi: batareya tejaladi
  new IntersectionObserver(([entry]) => { visible = entry.isIntersecting; }).observe(canvas);
  let frames = 0, since = 0, light = false;
  function makeLight() {
    light = true;
    key.castShadow = false;
    for (const paint of [shell, blue]) {
      paint.clearcoat = 0;
      paint.roughness = 0.24;
      paint.needsUpdate = true;
    }
  }
  renderer.setAnimationLoop((time) => {
    if (!visible || document.hidden) { frames = 0; return; }
    if (!frames++) since = time;
    renderer.shadowMap.needsUpdate = frames % 12 === 1;
    draw(time);
    // Har 25 kadrda tezlik o'lchanadi: 30 kadr/s dan sekin bo'lsa, avval lak va soya, keyin aniqlik kamayadi
    if (frames === 26) {
      if ((time - since) / 25 > 33) {
        if (!light) makeLight();
        else if (quality > 0.65) {
          quality = Math.max(0.65, quality * 0.8);
          resize();
        }
      }
      frames = 0;
    }
  });
}
