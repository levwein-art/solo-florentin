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

// Главная: пример заказа проходит этапы один раз — анкета, документы, проверка «сейчас».
// Без JS и при «меньше движения» сразу виден конечный кадр.
(function () {
  "use strict";
  var demo = document.querySelector("[data-demo]");
  if (!demo || !window.matchMedia || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  var steps = demo.querySelectorAll(".demo-steps li");
  var bar = demo.querySelector(".meter i");
  var pct = demo.querySelector("[data-demo-pct]");
  var badge = demo.querySelector(".demo-head .badge");
  var finals = Array.prototype.map.call(steps, function (li) { return li.className; });
  var target = +bar.dataset.percent || 0;
  steps.forEach(function (li) { li.className = ""; });
  if (badge) badge.style.visibility = "hidden";
  bar.removeAttribute("data-percent");
  bar.style.width = "0%";
  pct.textContent = "0%";
  var done = 0, total = finals.filter(function (c) { return c; }).length;
  function show(v) { bar.style.width = v + "%"; pct.textContent = v + "%"; }
  var i = 0;
  function next() {
    if (i >= finals.length || !finals[i]) { if (badge) badge.style.visibility = ""; return; }
    steps[i].className = finals[i];
    done++;
    show(Math.round(target * done / total));
    i++;
    setTimeout(next, 520);
  }
  // пример ниже первого экрана: начинаем, когда его видно
  if (!("IntersectionObserver" in window)) { next(); return; }
  var io = new IntersectionObserver(function (entries) {
    if (!entries[0].isIntersecting) return;
    io.disconnect();
    setTimeout(next, 350);
  }, { threshold: .4 });
  io.observe(demo);
})();
