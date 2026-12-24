// «Как это работает»: паспорт парит в луче света, раскрывается, получает визу и штамп — по шагу на каждый пункт списка.
// Всё нарисовано кодом: обложка, страницы и штамп — canvas, свет — своя маленькая студия для отражений.
import { ACESFilmicToneMapping, CanvasTexture, Color, DirectionalLight, DoubleSide, ExtrudeGeometry, FrontSide, BackSide, Group, Mesh, MeshBasicMaterial, MeshPhysicalMaterial, MeshStandardMaterial,
  PerspectiveCamera, PlaneGeometry, PMREMGenerator, Scene, Shape, SRGBColorSpace, WebGLRenderer, BoxGeometry, RepeatWrapping } from "three";

const PW = .88, PH = 1.25, TAU = Math.PI * 2;
const clamp = (v, a = 0, b = 1) => Math.min(b, Math.max(a, v));
const smooth = (t) => t * t * t * (t * (6 * t - 15) + 10);
const DISPLAY = '"Ysabeau SF", "Gill Sans", sans-serif', TEXT = '"Inter VC", Inter, sans-serif';
let seed = 3; const rnd = () => ((seed = (seed * 16807) % 2147483647) / 2147483647);

function canvas(w, h, draw) { const c = document.createElement("canvas"); c.width = w; c.height = h; draw(c.getContext("2d"), w, h); return c; }
function texture(c, color = true) { const t = new CanvasTexture(c); if (color) t.colorSpace = SRGBColorSpace; t.anisotropy = 8; return t; }

// крыло-стрелка из логотипа
function wing(g, x, y, s) {
  g.beginPath(); g.moveTo(x - s, y - s * .5); g.lineTo(x + s, y - s * .72); g.lineTo(x + s * .12, y + s * .78); g.lineTo(x + s * .02, y + s * .08); g.closePath(); g.fill();
}
function rosette(g, x, y, r, a, b, k = 9, turns = 40) {
  g.beginPath();
  for (let i = 0; i <= 2400; i++) { const t = i / 2400 * TAU * turns / 4, q = r * (a + b * Math.cos(t * k / 4.03)); const X = x + q * Math.cos(t), Y = y + q * Math.sin(t); i ? g.lineTo(X, Y) : g.moveTo(X, Y); }
  g.stroke();
}
function guilloche(g, w, h, c1, c2) {
  g.lineWidth = 1;
  for (let i = 0; i < 46; i++) {
    g.strokeStyle = i % 2 ? c1 : c2; g.beginPath();
    for (let x = 0; x <= w; x += 8) { const y = h * (i / 45) + Math.sin(x * .012 + i * .34) * 22 + Math.sin(x * .031 - i * .2) * 9; x ? g.lineTo(x, y) : g.moveTo(x, y); }
    g.stroke();
  }
}
const spaced = (g, s, x, y, sp) => { g.letterSpacing = sp + "px"; g.fillText(s, x + sp / 2, y); g.letterSpacing = "0px"; };

const W = 880, H = 1250;
function coverArt(g, base, ink) {
  g.fillStyle = base; g.fillRect(0, 0, W, H); g.fillStyle = g.strokeStyle = ink; g.textAlign = "center";
  g.font = `600 62px ${DISPLAY}`; spaced(g, "SOLO", W / 2, 190, 16); spaced(g, "FLORENTIN", W / 2, 264, 16);
  g.lineWidth = 3; g.beginPath(); g.arc(W / 2, 610, 186, 0, TAU); g.stroke();
  g.lineWidth = 1.6; rosette(g, W / 2, 610, 214, .92, .06, 38, 16);
  g.lineWidth = 2; for (const k of [.36, .72]) { g.beginPath(); g.ellipse(W / 2, 610, 186 * k, 186, 0, 0, TAU); g.stroke(); }
  for (const k of [-.55, 0, .55]) { g.beginPath(); g.moveTo(W / 2 - 186 * Math.cos(Math.asin(k)), 610 + 186 * k); g.lineTo(W / 2 + 186 * Math.cos(Math.asin(k)), 610 + 186 * k); g.stroke(); }
  g.fillStyle = base; g.beginPath(); g.arc(W / 2, 612, 104, 0, TAU); g.fill(); g.fillStyle = ink; wing(g, W / 2, 612, 74);
  g.font = `600 70px ${DISPLAY}`; spaced(g, "PASSPORT", W / 2, 992, 14);
  g.lineWidth = 6; g.strokeRect(W / 2 - 52, 1072, 104, 66); g.beginPath(); g.arc(W / 2, 1105, 17, 0, TAU); g.moveTo(W / 2 - 52, 1105); g.lineTo(W / 2 - 17, 1105); g.moveTo(W / 2 + 17, 1105); g.lineTo(W / 2 + 52, 1105); g.stroke();
}
const rounded = (g, side) => { g.globalCompositeOperation = "destination-in"; g.beginPath(); g.roundRect(0, 0, W, H, side === "left" ? [44, 0, 0, 44] : [0, 44, 44, 0]); g.fill(); g.globalCompositeOperation = "source-over"; };
function paper(g, side) {
  g.fillStyle = "#eef0e6"; g.fillRect(0, 0, W, H); guilloche(g, W, H, "rgba(30,120,100,.5)", "rgba(214,120,50,.42)");
  const s = g.createLinearGradient(side === "left" ? W : 0, 0, side === "left" ? W - 170 : 170, 0); s.addColorStop(0, "rgba(20,40,34,.42)"); s.addColorStop(1, "rgba(20,40,34,0)"); g.fillStyle = s; g.fillRect(0, 0, W, H);
}
function field(g, x, y, label, value, size = 34) { g.fillStyle = "#5d7a70"; g.font = `500 19px ${TEXT}`; g.fillText(label, x, y); g.fillStyle = "#12352c"; g.font = `600 ${size}px ${TEXT}`; g.fillText(value, x, y + size + 6); }
function dataPage(g) {
  paper(g, "left"); g.strokeStyle = "rgba(20,97,79,.3)"; g.lineWidth = 1.2; rosette(g, 620, 420, 250, .7, .28, 13, 24);
  g.textAlign = "left"; g.fillStyle = "#14614f"; g.font = `650 58px ${DISPLAY}`; g.fillText("Passport", 70, 130);
  // портрет: силуэт против света
  g.save(); g.beginPath(); g.roundRect(70, 200, 310, 400, 14); g.clip();
  const b = g.createLinearGradient(70, 200, 380, 600); b.addColorStop(0, "#cfe0d6"); b.addColorStop(1, "#8fb3a5"); g.fillStyle = b; g.fillRect(70, 200, 310, 400);
  const k = g.createLinearGradient(130, 260, 330, 600); k.addColorStop(0, "#2b5a4d"); k.addColorStop(1, "#0d2a23"); g.fillStyle = k;
  g.beginPath(); g.ellipse(225, 345, 66, 84, 0, 0, TAU); g.fill(); g.beginPath(); g.moveTo(193, 400); g.lineTo(193, 452); g.bezierCurveTo(120, 470, 92, 520, 86, 610); g.lineTo(364, 610); g.bezierCurveTo(358, 520, 330, 470, 257, 452); g.lineTo(257, 400); g.fill(); g.restore();
  field(g, 420, 226, "Surname", "MUSTERMANN"); field(g, 420, 326, "Given names", "ERIKA"); field(g, 420, 426, "Nationality", "DEUTSCH"); field(g, 420, 526, "Date of birth", "12.08.1986");
  field(g, 70, 690, "Date of issue", "04.03.2024"); field(g, 420, 690, "Date of expiry", "03.03.2034");
  g.strokeStyle = "#12352c"; g.lineWidth = 4; g.lineCap = "round"; g.beginPath(); g.moveTo(90, 900); g.bezierCurveTo(130, 800, 160, 830, 140, 890); g.bezierCurveTo(130, 930, 190, 860, 215, 860); g.bezierCurveTo(240, 860, 215, 905, 245, 900); g.bezierCurveTo(300, 885, 300, 840, 330, 880); g.lineTo(400, 868); g.stroke();
  g.fillStyle = "rgba(255,255,255,.66)"; g.fillRect(0, 1030, W, 170); g.fillStyle = "#1b2f29"; g.font = '600 35px "DejaVu Sans Mono", Menlo, Consolas, monospace';
  g.fillText("P<D<<MUSTERMANN<<ERIKA<<<<<<<<<<<<<<", 52, 1095); g.fillText("C01X00T478D<<8608124F3403034<<<<<<<6", 52, 1155); rounded(g, "left");
}
function visaPage(g) {
  paper(g, "right"); g.save(); g.shadowColor = "rgba(10,40,32,.35)"; g.shadowBlur = 22; g.shadowOffsetY = 6; g.fillStyle = "#e4f1ea"; g.beginPath(); g.roundRect(70, 120, W - 140, 560, 10); g.fill(); g.restore();
  g.save(); g.beginPath(); g.roundRect(70, 120, W - 140, 560, 10); g.clip(); const b = g.createLinearGradient(70, 120, 810, 680); b.addColorStop(0, "#bfe0d2"); b.addColorStop(.5, "#f4ead2"); b.addColorStop(1, "#f0c79a"); g.fillStyle = b; g.fillRect(70, 120, W, 560);
  g.lineWidth = 1.1; g.strokeStyle = "rgba(20,97,79,.42)"; rosette(g, 640, 390, 250, .66, .32, 17, 28); g.strokeStyle = "rgba(200,96,40,.38)"; rosette(g, 640, 390, 170, .6, .38, 11, 24); g.restore();
  g.textAlign = "left"; g.fillStyle = "#0f3d33"; g.font = `700 104px ${DISPLAY}`; spaced(g, "VISA", 108, 238, 10);
  field(g, 110, 300, "Valid from", "05.01.2027"); field(g, 110, 392, "Valid until", "04.01.2028"); field(g, 110, 484, "Number of entries", "MULTIPLE");
  g.fillStyle = "#1b2f29"; g.font = '600 31px "DejaVu Sans Mono", Menlo, Consolas, monospace'; g.fillText("VISA<<MUSTERMANN<<ERIKA<<<<<<<<<<<<", 108, 646); rounded(g, "right");
}
function stampArt(g, w, h) {
  g.translate(w / 2, h / 2); g.rotate(-.2); g.strokeStyle = g.fillStyle = "#b3341d"; g.lineWidth = 9; g.beginPath(); g.ellipse(0, 0, w * .43, h * .36, 0, 0, TAU); g.stroke(); g.lineWidth = 4; g.beginPath(); g.ellipse(0, 0, w * .39, h * .315, 0, 0, TAU); g.stroke();
  g.textAlign = "center"; g.font = `700 58px ${DISPLAY}`; spaced(g, "FRANKFURT", 0, -44, 8); g.font = `700 74px ${TEXT}`; g.fillText("05 01 27", 0, 42); g.save(); g.translate(0, 98); wing(g, 0, 0, 34); g.restore();
  g.globalCompositeOperation = "destination-out"; for (let i = 0; i < 5200; i++) { g.globalAlpha = rnd() * .5; g.beginPath(); g.arc((rnd() - .5) * w, (rnd() - .5) * h, rnd() * 2.6, 0, TAU); g.fill(); }
}

function slab(w, h, d, r) {       // обложка: прямой корешок слева, скруглённые углы справа, фаска по краю
  const s = new Shape(); s.moveTo(0, -h / 2); s.lineTo(w - r, -h / 2); s.absarc(w - r, -h / 2 + r, r, -Math.PI / 2, 0); s.lineTo(w, h / 2 - r); s.absarc(w - r, h / 2 - r, r, 0, Math.PI / 2); s.lineTo(0, h / 2);
  const g = new ExtrudeGeometry(s, { depth: d, bevelEnabled: true, bevelSize: .006, bevelThickness: .004, bevelSegments: 3, curveSegments: 10 });
  const p = g.attributes.position, uv = g.attributes.uv; for (let i = 0; i < p.count; i++) uv.setXY(i, clamp(p.getX(i) / w), clamp(p.getY(i) / h + .5)); return g;
}
function studio(renderer) {
  const s = new Scene(); s.background = new Color("#04110e"); const add = (c, k, w, h, x, y, z) => { const m = new Mesh(new PlaneGeometry(w, h), new MeshBasicMaterial({ color: new Color(c).multiplyScalar(k), side: DoubleSide })); m.position.set(x, y, z); m.lookAt(0, 0, 0); s.add(m); };
  add("#ffd9a6", 16, 3, 5, 5, 4, 3); add("#4fd0c2", 7, 2, 7, -6, 1, -1); add("#ffffff", 4, 6, 1.2, 0, 6, 2); add("#ff9a52", 6, 5, .7, 1, -5, 3);
  const p = new PMREMGenerator(renderer), t = p.fromScene(s, .03).texture; p.dispose(); return t;
}

export function startPassport(root, paused) {
  const el = root.querySelector("canvas"), stage = el.parentElement, items = root.querySelectorAll(".how-steps li"); let renderer;
  try { renderer = new WebGLRenderer({ canvas: el, antialias: true, alpha: true }); } catch (e) { return; }
  renderer.toneMapping = ACESFilmicToneMapping; renderer.toneMappingExposure = 1.05;
  const scene = new Scene(), camera = new PerspectiveCamera(28, 1, .1, 30); scene.environment = studio(renderer); scene.environmentIntensity = .42;
  const key = new DirectionalLight("#ffe6c8", 2.5); key.position.set(3, 2.4, 1.9); const rim = new DirectionalLight("#5fe0d0", 2.2); rim.position.set(-3, .6, -1.6); scene.add(key, rim);

  const grain = texture(canvas(512, 512, (g) => { g.fillStyle = "#808080"; g.fillRect(0, 0, 512, 512); for (let i = 0; i < 15000; i++) { const v = rnd() * 255 | 0; g.fillStyle = `rgba(${v},${v},${v},.3)`; g.beginPath(); g.ellipse(rnd() * 512, rnd() * 512, 1 + rnd() * 3, 1 + rnd() * 2, rnd() * 3, 0, TAU); g.fill(); } }), false);
  grain.wrapS = grain.wrapT = RepeatWrapping; grain.repeat.set(2, 3);
  const leather = { color: "#0c4a3b", roughness: .62, bumpMap: grain, bumpScale: .7, envMapIntensity: 1.1 };
  const front = new MeshPhysicalMaterial({ specularIntensity: .22, map: texture(canvas(W, H, (g) => { coverArt(g, "#0c4a3b", "#eebb6c"); rounded(g, "right"); })), alphaTest: .5, metalnessMap: texture(canvas(W, H, (g) => coverArt(g, "#000000", "#ffffff")), false), metalness: .62,
    roughnessMap: texture(canvas(W, H, (g) => coverArt(g, "#ffffff", "#606060")), false), roughness: .62, bumpMap: grain, bumpScale: .7, envMapIntensity: 1.1 });
  const hide = new MeshPhysicalMaterial({ ...leather, specularIntensity: .22 }), edge = new MeshStandardMaterial({ color: "#e7e4d4", roughness: .9 });

  const book = new Group(), left = new Group(), leaf = new Group(); scene.add(book);
  const back = new Mesh(slab(PW + .02, PH + .03, .012, .06), hide); back.position.z = -.052;
  const block = new Mesh(slab(PW, PH, .026, .06), edge); block.position.z = -.034;
  const cover = new Mesh(slab(PW + .02, PH + .03, .012, .06), hide); cover.position.z = .004;
  const face = new Mesh(new PlaneGeometry(PW + .016, PH + .026).translate(PW / 2 + .008, 0, 0), front); face.position.z = .0208; left.add(cover, face);
  const page = (draw, side) => new MeshStandardMaterial({ map: texture(canvas(W, H, draw)), roughness: .82, transparent: true, alphaTest: .5, side });
  const sheet = () => new PlaneGeometry(PW, PH, 28, 1).translate(PW / 2, 0, 0);
  const right = new Mesh(sheet(), page(visaPage, FrontSide)); right.position.z = .0005;
  const leafGeo = sheet(), rest = leafGeo.attributes.position.array.slice();
  const blankPage = page((g) => { paper(g, "right"); g.strokeStyle = "rgba(20,97,79,.35)"; rosette(g, W / 2, H / 2, 300, .66, .3, 15, 28); rounded(g, "right"); }, FrontSide);
  const data = page((g) => { g.translate(W, 0); g.scale(-1, 1); dataPage(g); }, BackSide);
  leaf.add(new Mesh(leafGeo, blankPage), new Mesh(leafGeo, data)); leaf.position.z = .002;
  const ink = new Mesh(new PlaneGeometry(.5, .4), new MeshStandardMaterial({ map: texture(canvas(640, 512, stampArt)), transparent: true, roughness: .9, depthWrite: false, polygonOffset: true, polygonOffsetFactor: -2 })); ink.position.set(.52, -.27, .004);
  const spine = new Mesh(new BoxGeometry(.016, PH + .036, .07), hide); spine.position.set(-.006, 0, -.022);
  book.add(spine, back, block, right, leaf, left, ink);

  let w = 0, h = 0; const layout = () => { w = stage.clientWidth; h = stage.clientHeight; renderer.setPixelRatio(Math.min(devicePixelRatio || 1, 1.75)); renderer.setSize(w, h, false); camera.aspect = w / h; camera.position.set(0, 0, w / h > 1.05 ? 3.75 : 3.75 * 1.05 / (w / h)); camera.updateProjectionMatrix(); };
  layout(); new ResizeObserver(layout).observe(stage);

  const MARK = [2.6, 6.2, 10.6];     // секунды: закрыт → раскрыт → штамп → сначала
  let clock = 0, time = 0, open = 0, turn = 0, hit = 0, shown = -1, mx = 0, my = 0, px = 0, py = 0;
  window.addEventListener("pointermove", (e) => { if (e.pointerType === "mouse") { px = e.clientX / innerWidth * 2 - 1; py = e.clientY / innerHeight * 2 - 1; } }, { passive: true });
  function pose() {
    const o = smooth(open), l = smooth(turn), spin = Math.sin(time * .55);
    left.rotation.y = -o * Math.PI * .985; leaf.rotation.y = -l * Math.PI * .97; leaf.visible = open > .001;
    const bend = Math.sin(l * Math.PI) * .2 - l * .035, p = leafGeo.attributes.position; for (let i = 0; i < p.count; i++) p.setZ(i, Math.sin(rest[i * 3] / PW * Math.PI * .9) * bend); p.needsUpdate = true; leafGeo.computeVertexNormals();
    book.position.set(-PW / 2 * (1 - o), Math.sin(time * .9) * .025, -o * .55);
    book.rotation.set(-.3 - .14 * o + my * .08 + Math.sin(time * .7) * .02, (1 - o) * (.4 + spin * .3) + o * (-.2 + spin * .08) + mx * .14, (1 - o) * .12 + o * .035);
    const s = clamp(hit * 5.5), sc = 1 + (1 - s) * (1 - s) * 1.1; ink.scale.setScalar(sc); ink.position.z = .004 + (sc - 1) * .5; ink.material.opacity = s * .88; ink.visible = hit > 0;
    if (hit > .18) { const k = Math.exp(-(hit - .18) * 9) * .02; book.position.y -= k * Math.cos((hit - .18) * 40); book.rotation.x += k; }
  }
  function mark(i) { if (i !== shown) { shown = i; items.forEach((li, k) => li.classList.toggle("is-on", k === i)); } }
  function step(dt) {
    time += dt; clock += dt; if (clock > MARK[2]) clock = 0;
    const phase = clock < MARK[0] ? 0 : clock < MARK[1] ? 1 : 2; mark(phase); mx += (px - mx) * .05; my += (py - my) * .05;
    open = clamp(open + (phase ? dt : -dt * 1.2) / 1.7); turn = clamp(turn + (phase && open > .22 ? dt : phase ? 0 : -dt * 1.5) / 1.6); hit = phase === 2 ? hit + dt : 0; pose();
  }
  items.forEach((li, i) => li.addEventListener("click", () => { clock = i ? MARK[i - 1] + .01 : 0; if (paused()) { open = turn = i ? 1 : 0; hit = i === 2 ? 1 : 0; mark(i); pose(); renderer.render(scene, camera); } }));
  if (root.dataset.still) { open = turn = 1; hit = 1; time = 1; mark(2); pose(); renderer.render(scene, camera); root.classList.add("is-live"); root.dataset.ready = "1"; return; }
  let raf = 0, last = 0, seen = false;
  const frame = (now) => { raf = requestAnimationFrame(frame); const dt = Math.min(.05, (now - last) / 1000 || 0); last = now; if (!paused()) { step(dt); renderer.render(scene, camera); } };
  const run = () => { const on = seen && !document.hidden; if (on && !raf) { last = performance.now(); raf = requestAnimationFrame(frame); } if (!on && raf) { cancelAnimationFrame(raf); raf = 0; } };
  pose(); renderer.render(scene, camera); root.classList.add("is-live"); el.addEventListener("webglcontextlost", () => root.classList.remove("is-live"));
  new IntersectionObserver((es) => { seen = es[0].isIntersecting; run(); }, { threshold: .15 }).observe(stage); document.addEventListener("visibilitychange", run);
}
