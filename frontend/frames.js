// Кадры стран «с орбиты» (app/static/orbit/<key>.webp): низкий свет, горизонт, облака. Сборка: tools/brand/make_orbit.js
import { PerspectiveCamera, Scene, TextureLoader, LoadingManager, Vector3, WebGLRenderer, Points, BufferGeometry, BufferAttribute, PointsMaterial } from "three";
import { makeEarth, point } from "./earth.js";

window.orbit = (canvas, base) => new Promise((ready) => {
  const r = new WebGLRenderer({ canvas, antialias: true, preserveDrawingBuffer: true });
  const scene = new Scene(), m = new LoadingManager();
  const { globe, air, u } = makeEarth(new TextureLoader(m), base, true, 256);
  scene.add(globe, air);
  const n = 700, a = new Float32Array(n * 3); let s = 5; const rnd = () => ((s = (s * 16807) % 2147483647) / 2147483647);
  for (let i = 0; i < n; i++) a.set(new Vector3(rnd() - .5, rnd() - .5, rnd() - .5).normalize().multiplyScalar(20).toArray(), i * 3);
  const g = new BufferGeometry(); g.setAttribute("position", new BufferAttribute(a, 3));
  scene.add(new Points(g, new PointsMaterial({ color: 0x9fc4c0, size: 1.4, sizeAttenuation: false })));
  m.onLoad = () => ready((o) => {
    r.setPixelRatio(1); r.setSize(o.w, o.h, false);
    const cam = new PerspectiveCamera(o.fov || 30, o.w / o.h, .01, 60);
    const t = point(o.at[0], o.at[1]), up = t.clone();
    const north = new Vector3(0, 1, 0).addScaledVector(up, -up.y).normalize(), east = new Vector3().crossVectors(north, up).normalize();
    const az = (o.az || 0) * Math.PI / 180, dir = north.clone().multiplyScalar(Math.cos(az)).addScaledVector(east, Math.sin(az));
    const tilt = (o.tilt || 42) * Math.PI / 180;
    cam.position.copy(t).addScaledVector(up, Math.cos(tilt) * o.dist).addScaledVector(dir, -Math.sin(tilt) * o.dist);
    cam.up.copy(up); cam.lookAt(t.clone().addScaledVector(dir, (o.ahead || 0)));
    cam.updateMatrixWorld();
    const sun = up.clone().multiplyScalar(Math.sin((o.sun || 16) * Math.PI / 180));
    const sa = az + (o.side || 60) * Math.PI / 180;
    sun.add(north.clone().multiplyScalar(Math.cos(sa)).addScaledVector(east, Math.sin(sa)).multiplyScalar(Math.cos((o.sun || 16) * Math.PI / 180)));
    u.uSun.value.copy(sun.normalize().transformDirection(cam.matrixWorldInverse));
    u.uExp.value = o.exp || 1.5; u.uCloud.value = o.cloud || 0;
    r.render(scene, cam);
    return canvas.toDataURL("image/png");
  });
});
