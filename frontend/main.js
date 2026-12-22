// 3D на главной: Земля и паспорт. Кнопка [data-motion] останавливает всё движение (site.js тоже слушает её).
import { startGlobe } from "./globe.js";
import { startPassport } from "./passport.js";

const html = document.documentElement, paused = () => html.classList.contains("is-paused");
const calm = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
const globe = document.querySelector("[data-globe]"), passport = document.querySelector("[data-passport]");
if (globe && (globe.dataset.still || !calm)) startGlobe(globe, paused);
if (passport && passport.dataset.still) document.fonts.ready.then(() => startPassport(passport, paused));
else if (passport && !calm) {
  // паспорт собираем, только когда до него почти долистали
  const io = new IntersectionObserver((es) => {
    if (!es[0].isIntersecting) return;
    io.disconnect();
    Promise.all(['600 60px "Ysabeau SF"', '600 30px "Inter VC"'].map((f) => document.fonts.load(f))).finally(() => startPassport(passport, paused));
  }, { rootMargin: "600px" });
  io.observe(passport);
}
