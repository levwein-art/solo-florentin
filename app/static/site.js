// Меню на телефоне: кнопка-«бургер» раскрывает навигацию, язык и вход.
(function () {
  "use strict";
  var btn = document.querySelector(".burger");
  var header = document.querySelector(".site-header");
  if (!btn || !header) return;
  function set(open) {
    header.classList.toggle("menu-open", open);
    btn.setAttribute("aria-expanded", open ? "true" : "false");
  }
  btn.addEventListener("click", function () { set(!header.classList.contains("menu-open")); });
  header.querySelectorAll(".nav a").forEach(function (a) { a.addEventListener("click", function () { set(false); }); });
  document.addEventListener("keydown", function (e) { if (e.key === "Escape") set(false); });
  window.matchMedia("(min-width: 901px)").addEventListener("change", function (m) { if (m.matches) set(false); });
})();

// Анкета: условные поля (data-show-field / data-show-in) видны, только если выбран нужный ответ
(function () {
  "use strict";
  var deps = document.querySelectorAll("[data-show-field]");
  if (!deps.length) return;
  function update() {
    deps.forEach(function (el) {
      var form = el.closest("form");
      var ctl = form && form.querySelector("[name='" + el.dataset.showField + "']");
      var visible = !!ctl && !ctl.closest("label[hidden]") && el.dataset.showIn.split("|").indexOf(ctl.value) >= 0;
      el.hidden = !visible;
    });
  }
  document.addEventListener("change", update);
  update();
  update(); // второй проход — для цепочек условий
})();

// Полосы готовности: ширина из data-percent (без inline-стилей из-за CSP)
(function () {
  "use strict";
  var bars = document.querySelectorAll(".meter i[data-percent]");
  requestAnimationFrame(function () {
    bars.forEach(function (el) { el.style.width = Math.max(0, Math.min(100, +el.dataset.percent || 0)) + "%"; });
  });
})();

// Главная: кнопка «остановить движение» для Земли, кольца и паспорта
(function () {
  "use strict";
  var btn = document.querySelector("[data-motion]");
  if (!btn || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  btn.hidden = false;
  btn.addEventListener("click", function () {
    var off = document.documentElement.classList.toggle("is-paused");
    btn.setAttribute("aria-pressed", off ? "true" : "false");
    btn.title = off ? btn.dataset.play : btn.dataset.pause;
    btn.setAttribute("aria-label", btn.title);
  });
})();

// Главная: кольцо стран. Карточки стоят по окружности и медленно вращаются; можно тянуть, листать стрелками и с клавиатуры.
(function () {
  "use strict";
  var ring = document.querySelector("[data-ring]");
  if (!ring || !window.requestAnimationFrame || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  var track = ring.querySelector(".ring-track"), cards = Array.prototype.slice.call(track.children), ctl = document.querySelector(".ring-ctl");
  var n = cards.length, unit = 360 / n, radius = 0, angle = 0, goal = null, speed = 0, held = false, moved = 0, lastX = 0, over = false, seen = false, raf = 0, last = 0;
  ring.classList.add("is-3d"); if (ctl) ctl.hidden = false;
  function layout() {
    var w = cards[0].offsetWidth;
    radius = Math.round((w + w * .09) / 2 / Math.tan(Math.PI / n));
    cards.forEach(function (c, i) { c.style.transform = "rotateY(" + i * unit + "deg) translateZ(" + radius + "px)"; });
    paint();
  }
  function paint() {
    track.style.transform = "translateZ(" + -radius + "px) rotateY(" + angle.toFixed(3) + "deg)";
    cards.forEach(function (c, i) {
      var a = ((i * unit + angle) % 360 + 540) % 360 - 180, k = Math.cos(a * Math.PI / 180);
      c.style.opacity = Math.abs(a) > 84 ? 0 : Math.min(1, .15 + k * 1.05).toFixed(3);
      c.style.pointerEvents = Math.abs(a) > 70 ? "none" : "";
    });
  }
  function frame(now) {
    raf = requestAnimationFrame(frame);
    var dt = Math.min(.05, (now - last) / 1000 || 0); last = now;
    if (held) return;
    if (goal !== null) { angle += (goal - angle) * Math.min(1, dt * 6); if (Math.abs(goal - angle) < .05) { angle = goal; goal = null; } }
    else {
      speed *= Math.pow(.08, dt); angle += speed * dt;
      if (!over && !document.documentElement.classList.contains("is-paused")) angle -= 5 * dt;
      else if (Math.abs(speed) < .1) return;
    }
    paint();
  }
  function run() { var on = seen && !document.hidden; if (on && !raf) { last = performance.now(); raf = requestAnimationFrame(frame); } if (!on && raf) { cancelAnimationFrame(raf); raf = 0; } }
  function turn(d) { speed = 0; goal = Math.round((goal === null ? angle : goal) / unit + d) * unit; }
  ring.addEventListener("pointerenter", function (e) { over = e.pointerType === "mouse"; });
  ring.addEventListener("pointerleave", function () { over = false; });
  ring.addEventListener("pointerdown", function (e) { if (e.button) return; held = true; moved = 0; lastX = e.clientX; speed = 0; goal = null; });
  window.addEventListener("pointermove", function (e) {
    if (!held) return;
    var d = (e.clientX - lastX) / radius * 57.3; lastX = e.clientX; moved += Math.abs(d); angle += d; speed = d * 45; paint();
  }, { passive: true });
  ["pointerup", "pointercancel"].forEach(function (k) { window.addEventListener(k, function () { held = false; }); });
  track.addEventListener("click", function (e) { if (moved > 1.2) e.preventDefault(); });
  track.addEventListener("focusin", function (e) {
    if (!e.target.matches(":focus-visible")) return;
    var i = cards.indexOf(e.target.closest("a")); speed = 0; goal = angle + ((-i * unit - angle) % 360 + 540) % 360 - 180; over = true;
  });
  track.addEventListener("focusout", function () { over = false; });
  if (ctl) { ctl.querySelector("[data-ring-prev]").addEventListener("click", function () { turn(1); }); ctl.querySelector("[data-ring-next]").addEventListener("click", function () { turn(-1); }); }
  document.addEventListener("visibilitychange", run);
  window.addEventListener("resize", layout); layout();
  if ("IntersectionObserver" in window) new IntersectionObserver(function (es) { seen = es[0].isIntersecting; run(); }).observe(ring); else { seen = true; run(); }
})();
