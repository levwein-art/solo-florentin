// Собирает кадры стран «с орбиты» для карточек и шапок. Нужны Playwright, esbuild в PATH (или ESBUILD=…) и frontend/node_modules.
// node tools/brand/make_orbit.js [страна …]   →  PNG в $OUT (по умолчанию /tmp/orbit); второй шаг: python tools/brand/pack_orbit.py
const { chromium } = require("playwright"), fs = require("fs"), path = require("path"), http = require("http"), { execFileSync } = require("child_process");
const root = path.join(__dirname, "../.."), out = process.env.OUT || "/tmp/orbit";
const F = {
  usa: { at: [38, -86], az: 20, dist: .62, cloud: .02 }, uk: { at: [53, -2.5], az: 15, dist: .38, cloud: .85 },
  india: { at: [21, 78], az: 0, dist: .6, cloud: .1 }, russia: { at: [56, 44], az: 40, dist: .62, cloud: .1 },
  china: { at: [32, 111], az: 25, dist: .62, cloud: .5 }, "saudi-arabia": { at: [24, 44], az: -30, dist: .55, cloud: .7 },
  vietnam: { at: [15.5, 107], az: 10, dist: .5, cloud: .2 }, thailand: { at: [12.5, 101], az: -15, dist: .42, cloud: .04 },
  egypt: { at: [26.5, 31.5], az: 25, dist: .45, cloud: .7 }, kenya: { at: [0, 38.5], az: -20, dist: .5, cloud: .15 },
  cambodia: { at: [11.5, 105], az: 30, dist: .34, cloud: .98 }, australia: { at: [-27, 142], az: -40, dist: .7, cloud: .7 },
  "new-zealand": { at: [-41, 173], az: 25, dist: .5, cloud: .1 }, uzbekistan: { at: [41, 64], az: 80, dist: .5, cloud: .3 },
  belarus: { at: [53.5, 28], az: -30, dist: .5, cloud: .8 }, kazakhstan: { at: [47.5, 68], az: 40, dist: .55, cloud: .5 },
};
(async () => {
  fs.mkdirSync(out, { recursive: true });
  execFileSync(process.env.ESBUILD || "esbuild", ["frames.js", "--bundle", "--format=iife", "--outfile=" + out + "/frames.js"], { cwd: root + "/frontend", stdio: "inherit" });
  const srv = http.createServer((q, s) => {
    if (q.url === "/") { s.setHeader("content-type", "text/html"); return s.end("<canvas id=c></canvas><script src=/frames.js></script>"); }
    s.end(fs.readFileSync(q.url === "/frames.js" ? out + "/frames.js" : path.join(root, "app/static/globe", path.basename(q.url))));
  }).listen(8199);
  const b = await chromium.launch(), p = await b.newPage();
  await p.goto("http://localhost:8199/");
  await p.evaluate(async () => { window.shot = await window.orbit(document.getElementById("c"), "/"); });
  for (const k of process.argv.length > 2 ? process.argv.slice(2) : Object.keys(F)) {
    const url = await p.evaluate((o) => window.shot(o), { w: 960, h: 1200, ahead: .1, tilt: 49, fov: 44, sun: 11, side: 75, exp: 1.7, ...F[k] });
    fs.writeFileSync(`${out}/${k}.png`, Buffer.from(url.split(",")[1], "base64"));
    const wide = await p.evaluate((o) => window.shot(o), { w: 2000, h: 900, ahead: .1, tilt: 50, fov: 34, sun: 11, side: 75, exp: 1.7, ...F[k] });
    fs.writeFileSync(`${out}/${k}-wide.png`, Buffer.from(wide.split(",")[1], "base64"));
  }
  await b.close(); srv.close();
})();
