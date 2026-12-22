// Главная: Земля в космосе, рейсы из Франкфурта. Адрес сцены: [data-globe], страны: JSON в data-places.
// Без WebGL и при «меньше движения» остаётся неподвижный кадр (poster), собранный из этой же сцены.
import { AdditiveBlending, BufferAttribute, BufferGeometry, Color, LoadingManager, Mesh, MeshBasicMaterial, DoubleSide, PerspectiveCamera, Points, CubicBezierCurve3,
  Matrix4, Scene, ShaderMaterial, Shape, ShapeGeometry, TextureLoader, TubeGeometry, Vector3, WebGLRenderer } from "three";
import { RAD, makeEarth, point } from "./earth.js";

const HOME = [50.11, 8.68];
const FLY = 3.2, HOLD = 2.6;           // секунды: полёт и пауза с подписью
const ease = (t) => (t < .5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2);
const clamp = (v, a, b) => Math.min(b, Math.max(a, v));

function route(to) {
  const a = point(HOME[0], HOME[1]), b = point(to[0], to[1]);
  const angle = a.angleTo(b), lift = 1 + clamp(angle * .34, .035, .62);
  const slerp = (t) => { const s = Math.sin(angle); return a.clone().multiplyScalar(Math.sin((1 - t) * angle) / s).add(b.clone().multiplyScalar(Math.sin(t * angle) / s)); };
  return new CubicBezierCurve3(a.clone().multiplyScalar(1.003), slerp(.25).multiplyScalar(lift), slerp(.75).multiplyScalar(lift), b.clone().multiplyScalar(1.003));
}

const LINE_V = `varying float vT; void main(){ vT=uv.x; gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.); }`;
const LINE_F = `uniform float uHead,uGlow,uFade; varying float vT; void main(){
  float on=step(vT,uHead); float tail=exp(-(uHead-vT)*7.)*on;
  vec3 c=mix(vec3(.55,.85,.82),vec3(1.,.72,.36),uGlow); float a=mix(.1,on*(.34+tail),uGlow);
  gl_FragColor=vec4(c*a*uFade,1.); }`;

function planeShape() {
  const s = new Shape();
  [[0, 1], [.1, .82], [.12, .3], [.95, -.18], [.95, -.36], [.12, -.1], [.08, -.62], [.36, -.84], [.36, -.98], [0, -.86],
   [-.36, -.98], [-.36, -.84], [-.08, -.62], [-.12, -.1], [-.95, -.36], [-.95, -.18], [-.12, .3], [-.1, .82]]
    .forEach(([x, y], i) => (i ? s.lineTo(x, y) : s.moveTo(x, y)));
  return new ShapeGeometry(s);
}

export function startGlobe(root, paused) {
  const canvas = root.querySelector("canvas"), pin = root.querySelector("[data-pin]");
  const places = JSON.parse(root.dataset.places);
  const small = window.matchMedia("(max-width: 900px)");
  let renderer;
  try { renderer = new WebGLRenderer({ canvas, antialias: true, alpha: false, powerPreference: "high-performance" }); } catch (e) { return; }
  const probe = renderer.getContext();
  if (!probe || probe.isContextLost()) return;

  renderer.setClearColor(0x020807, 1);
  const scene = new Scene(), camera = new PerspectiveCamera(26, 1, .1, 60);
  const manager = new LoadingManager(), loader = new TextureLoader(manager);
  const { globe, air, u } = makeEarth(loader, root.dataset.base, !small.matches && renderer.capabilities.maxTextureSize >= 4096);
  globe.rotation.order = "XYZ";
  scene.add(globe, air);

  // звёзды
  const n = 1400, pos = new Float32Array(n * 3), size = new Float32Array(n);
  let seed = 11; const rnd = () => ((seed = (seed * 16807) % 2147483647) / 2147483647);
  for (let i = 0; i < n; i++) {
    const v = new Vector3(rnd() - .5, rnd() - .5, rnd() - .5).normalize().multiplyScalar(30);
    pos.set([v.x, v.y, v.z], i * 3); size[i] = 1.3 + Math.pow(rnd(), 5) * 2.6;
  }
  const sg = new BufferGeometry(); sg.setAttribute("position", new BufferAttribute(pos, 3)); sg.setAttribute("size", new BufferAttribute(size, 1));
  const starU = { uFade: u.uFade, uPx: { value: 1 } };
  const stars = new Points(sg, new ShaderMaterial({ uniforms: starU, transparent: true, depthWrite: false, blending: AdditiveBlending,
    vertexShader: `attribute float size; uniform float uPx; varying float vA; void main(){ vA=size/3.; gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.); gl_PointSize=size*uPx; }`,
    fragmentShader: `uniform float uFade; varying float vA; void main(){ float d=length(gl_PointCoord-.5); gl_FragColor=vec4(vec3(.8,.93,.92)*smoothstep(.5,.1,d)*(.35+vA)*uFade,1.); }` }));
  scene.add(stars);

  // маршруты
  const dot = new BufferGeometry(); dot.setAttribute("position", new BufferAttribute(new Float32Array(places.concat({ at: HOME }).flatMap((p) => point(p.at[0], p.at[1], 1.004).toArray())), 3));
  globe.add(new Points(dot, new ShaderMaterial({ uniforms: starU, transparent: true, depthWrite: false, blending: AdditiveBlending,
    vertexShader: `uniform float uPx; void main(){ gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.); gl_PointSize=9.*uPx; }`,
    fragmentShader: `uniform float uFade; void main(){ float d=length(gl_PointCoord-.5); gl_FragColor=vec4(vec3(1.,.78,.46)*(smoothstep(.2,.12,d)+.35*smoothstep(.5,.1,d))*uFade,1.); }` })));
  places.forEach((p) => {
    p.curve = route(p.at); p.end = point(p.at[0], p.at[1], 1.01);
    p.u = { uHead: { value: 0 }, uGlow: { value: 0 }, uFade: u.uFade };
    globe.add(new Mesh(new TubeGeometry(p.curve, 90, .0024, 6), new ShaderMaterial({ uniforms: p.u, vertexShader: LINE_V, fragmentShader: LINE_F, transparent: true, depthWrite: false, blending: AdditiveBlending })));
    // куда смотрит камера: ближе к цели, чем к Франкфурту, но оба конца по возможности в кадре
    const m = p.curve.getPoint(.62).normalize();
    p.view = [Math.asin(m.y) / RAD, Math.atan2(m.z, -m.x) / RAD - 180];
  });
  const plane = new Mesh(planeShape(), new MeshBasicMaterial({ color: new Color("#ffffff"), side: DoubleSide, transparent: true }));
  plane.scale.setScalar(.03); globe.add(plane);

  // размер и место планеты в кадре
  let W = 0, H = 0, cap = 9;
  function layout() {
    W = root.clientWidth; H = root.clientHeight;
    const ratio = Math.min(window.devicePixelRatio || 1, small.matches ? 1.6 : 1.75, cap);
    renderer.setPixelRatio(ratio); renderer.setSize(W, H, false);
    starU.uPx.value = ratio; camera.aspect = W / H;
    const radius = small.matches ? Math.min(W * .56, H * .36) : Math.min(H * .46, W * .3);
    const dist = 5.2; camera.fov = 2 * Math.atan((H / 2 / radius) * (1 / Math.sqrt(dist * dist - 1))) / RAD;
    camera.position.set(0, 0, dist);
    const cx = small.matches ? 0 : W * .235, cy = small.matches ? H * .5 - radius * .7 : H * .015;
    camera.setViewOffset(W, H, -cx, -cy, W, H); camera.updateProjectionMatrix();
  }
  layout();
  new ResizeObserver(layout).observe(root);

  let index = 0, clock = 0, yaw = 0, tilt = 0, from = null, drag = 0, spin = 0, px = 0, py = 0, mx = 0, my = 0, held = false, lastX = 0, frozen = false;
  const target = (p) => [clamp(p.view[0] * .8 + 4, -24, 34) * RAD, -(p.view[1] + 90) * RAD];
  const near = (a, b) => b + Math.round((a - b) / (2 * Math.PI)) * 2 * Math.PI;
  [tilt, yaw] = target(places[0]); yaw += 1.1;
  from = [tilt, yaw];
  const M = new Matrix4(), v = new Vector3(), w = new Vector3();

  function setPin(p, show) {
    if (pin.dataset.key !== p.key) {
      pin.dataset.key = p.key; pin.href = p.href;
      pin.querySelector("b").textContent = p.name; pin.querySelector(".pin-in span").textContent = p.price;
    }
    pin.classList.toggle("is-on", show);
  }
  function step(dt) {
    clock += dt; if (!frozen) u.uCloud.value += dt * .0006;
    const p = places[index], t = clamp(clock / FLY, 0, 1), e = ease(t);
    const [tx, ty] = target(p);
    tilt = from[0] + (tx - from[0]) * e; yaw = from[1] + (near(from[1], ty) - from[1]) * e;
    if (!held) { drag += spin; spin *= .94; drag *= Math.pow(.55, dt); }
    mx += (px - mx) * .05; my += (py - my) * .05;
    globe.rotation.set(tilt + my * .06, yaw + drag + mx * .1 + Math.max(0, clock - FLY) * .012, 0);
    stars.rotation.set(my * .02, mx * .04 + yaw * .06, 0);
    places.forEach((q, i) => { q.u.uGlow.value += ((i === index ? 1 : 0) - q.u.uGlow.value) * Math.min(1, dt * 5); });
    p.u.uHead.value = Math.max(.001, e);
    // самолёт: нос по касательной, спиной наружу
    const at = clamp(e, .002, .998); p.curve.getPoint(at, v); p.curve.getTangent(at, w);
    const up = v.clone().normalize(), right = new Vector3().crossVectors(w, up).normalize();
    M.makeBasis(right, w, new Vector3().crossVectors(right, w)); plane.quaternion.setFromRotationMatrix(M); plane.position.copy(v).addScaledVector(up, .004);
    plane.material.opacity = clamp(Math.min(e * 14, (1 - e) * 14), 0, 1) * u.uFade.value;
    // подпись
    globe.updateMatrixWorld(); v.copy(p.end).applyMatrix4(globe.matrixWorld);
    const facing = v.clone().normalize().dot(camera.position.clone().sub(v).normalize());
    v.project(camera);
    pin.style.transform = `translate3d(${Math.round((v.x * .5 + .5) * W)}px,${Math.round((-v.y * .5 + .5) * H)}px,0)`;
    pin.classList.toggle("is-left", (v.x * .5 + .5) * W > W - 190);
    setPin(p, t > .93 && facing > .1 && clock < FLY + HOLD - .3);
    if (clock > FLY + HOLD && !held) { clock = 0; from = [tilt, yaw + drag]; drag = 0; index = (index + 1) % places.length; }
  }

  // мышь и палец
  window.addEventListener("pointermove", (ev) => {
    if (held) { const d = (ev.clientX - lastX) / Math.max(320, W) * 3.4; lastX = ev.clientX; drag += d; spin = d; return; }
    if (ev.pointerType === "mouse") { px = ev.clientX / window.innerWidth * 2 - 1; py = ev.clientY / window.innerHeight * 2 - 1; }
  }, { passive: true });
  canvas.addEventListener("pointerdown", (ev) => { held = true; lastX = ev.clientX; spin = 0; root.classList.add("is-held"); });
  ["pointerup", "pointercancel", "blur"].forEach((k) => window.addEventListener(k, () => { held = false; root.classList.remove("is-held"); }));

  let raf = 0, last = 0, seen = true, born = 0, slow = 0, count = 0, off = false;
  function frame(now) {
    raf = requestAnimationFrame(frame);
    const raw = now - last, dt = Math.min(.05, raw / 1000 || 0); last = now;
    // слабый компьютер: сначала меньше точек, потом неподвижный кадр
    if (raw < 400) { slow += raw; if (++count === 45) { if (slow / count > 55) { if (cap === 1) { off = true; run(); root.classList.remove("is-live"); setPin(places[index], false); return; } cap = 1; layout(); } slow = count = 0; } }
    born = Math.min(1, born + dt / 1.6); u.uFade.value = ease(born);
    if (!paused() || born < 1) { step(dt); renderer.render(scene, camera); }
  }
  const run = () => { const on = seen && !off && !document.hidden; if (on && !raf) { last = performance.now(); raf = requestAnimationFrame(frame); } if (!on && raf) { cancelAnimationFrame(raf); raf = 0; } };
  manager.onLoad = () => {
    if (root.dataset.still) {  // кадр для poster и проверок: data-still="номер страны"
      frozen = true; index = +root.dataset.still; from = target(places[index]); clock = FLY * .72; u.uFade.value = 1; places[index].u.uGlow.value = 1; layout(); step(0); places[index].u.uGlow.value = 1; renderer.render(scene, camera); root.classList.add("is-live"); root.dataset.ready = "1"; return;
    }
    root.classList.add("is-live");
    new IntersectionObserver((es) => { seen = es[0].isIntersecting; run(); }).observe(root);
    document.addEventListener("visibilitychange", run); run();
  };
  canvas.addEventListener("webglcontextlost", () => { cancelAnimationFrame(raf); raf = 0; root.classList.remove("is-live"); });
}
