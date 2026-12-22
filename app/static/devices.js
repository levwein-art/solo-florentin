// Офисные устройства в панели сотрудников: сканер паспортов на COM-порте (Web Serial) и ручной сканер штрихкодов.
(function () {
  "use strict";
  var csrf = document.querySelector('meta[name="csrf-token"]').content;

  // ---------- сканер штрихкодов: печатает как клавиатура, быстро и с Enter в конце ----------
  // Берём физические клавиши (code), поэтому раскладка и Caps Lock не мешают.
  var digits = "", last = 0;
  document.addEventListener("keydown", function (e) {
    var now = Date.now(), m = /^(?:Digit|Numpad)(\d)$/.exec(e.code);
    if (now - last > 80) digits = "";
    last = now;
    if (m) { digits += m[1]; return; }
    if (/^(Enter|NumpadEnter|Tab)$/.test(e.code) && /^99\d{11}$/.test(digits)) {
      e.preventDefault();
      e.stopPropagation();
      var test = document.querySelector("[data-scan-test]"), code = digits;
      digits = "";
      if (test && test.dataset.scanTest === code) { test.textContent = "✓ Сканер штрихкодов работает."; return; }
      location.href = "/admin/scan/" + code;
      return;
    }
    if (!/^Shift/.test(e.code)) digits = "";
  }, true);

  // ---------- паспорт ----------
  var box = document.querySelector("[data-passport]");
  if (!box) return;
  var $ = function (s) { return box.querySelector(s); };
  var state = $("[data-pp-state]"), result = $("[data-pp-result]"), connect = $("[data-pp-connect]");
  var forget = $("[data-pp-forget]"), mode = $("[data-pp-mode]"), rawBox = $("[data-pp-raw]");
  var url = box.dataset.passport, port = null, reader = null, stopping = false, KEY = "sf-passport-port";

  function say(text) { state.textContent = text; }
  function el(tag, text, cls) {
    var n = document.createElement(tag);
    if (text != null) n.textContent = text;
    if (cls) n.className = cls;
    return n;
  }
  function post(body) {
    return fetch(url, { method: "POST", headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf }, body: JSON.stringify(body) })
      .then(function (r) {
        return r.json().catch(function () { return {}; }).then(function (d) {
          if (!r.ok) throw new Error(d.error || "http");
          return d;
        });
      });
  }
  function fail(e) {
    say(e.message === "unreadable" ? "Строка не прочиталась. Проведите паспорт ещё раз, ровно и без остановки."
      : e.message === "locked" ? "Дело закрыто, анкету менять нельзя." : "Не получилось. Обновите страницу и попробуйте ещё раз.");
  }
  function human(v) { return /^\d{4}-\d\d-\d\d$/.test(v) ? v.slice(8) + "." + v.slice(5, 7) + "." + v.slice(0, 4) : v === "m" ? "муж." : v === "f" ? "жен." : v; }

  function send(raw) {
    result.replaceChildren();
    say("Разбираю…");
    post({ raw: raw }).then(function (d) { d.rows ? showCase(raw, d) : showLookup(d); }).catch(fail);
  }
  function table(rows) {
    var dl = el("dl", null, "kv");
    rows.forEach(function (r) { dl.append(el("dt", r[0])); var dd = el("dd"); dd.append(r[1]); dl.append(dd); });
    return dl;
  }
  function showCase(raw, d) {
    say("Паспорт прочитан. Проверьте данные.");
    var diffs = [];
    result.append(table(d.rows.map(function (r) {
      if (r.state !== "diff") return [r.label, document.createTextNode(human(r.new) + (r.state === "same" ? " · совпадает" : ""))];
      var l = el("label", null, "check"), c = document.createElement("input");
      c.type = "checkbox"; c.value = r.key; diffs.push(c);
      l.append(c, " заменить «" + human(r.old) + "» на «" + human(r.new) + "»");
      return [r.label, l];
    })));
    if (d.bad.length) result.append(el("p", "Прочитано ненадёжно, введите сами: " + d.bad.join(", ") + ".", "flash flash-warn"));
    if (d.locked) { result.append(el("p", "Дело закрыто, анкету менять нельзя.", "muted")); return; }
    var b = el("button", "Записать в анкету", "btn");
    b.type = "button";
    b.addEventListener("click", function () {
      b.disabled = true;
      post({ raw: raw, apply: true, replace: diffs.filter(function (c) { return c.checked; }).map(function (c) { return c.value; }) })
        .then(function () { location.reload(); }).catch(function (e) { b.disabled = false; fail(e); });
    });
    result.append(b);
  }
  var NAMES = { surname: "Фамилия", given_names: "Имя", birth_date: "Дата рождения", sex: "Пол", nationality: "Гражданство", passport_number: "Номер паспорта", expiry_date: "Действует до" };
  function showLookup(d) {
    say(d.cases.length ? "Паспорт прочитан. Дела этого человека:" : "Паспорт прочитан. Открытых дел с ним нет.");
    d.cases.forEach(function (c) { var p = el("p"), a = el("a", c.id + " · " + c.title); a.href = c.url; p.append(a); result.append(p); });
    result.append(table(Object.keys(NAMES).filter(function (k) { return d.data[k]; }).map(function (k) { return [NAMES[k], document.createTextNode(human(d.data[k]))]; })));
    if (d.bad.length) result.append(el("p", "Прочитано ненадёжно: " + d.bad.map(function (k) { return NAMES[k]; }).join(", ") + ".", "flash flash-warn"));
  }
  $("[data-pp-send]").addEventListener("click", function () { send($("[data-pp-manual]").value); });

  if (!("serial" in navigator)) { say("Сканер работает в Chrome или Edge на компьютере. Здесь можно ввести строки вручную."); return; }

  function options() {
    var v = "9600-7-even";
    try { v = localStorage.getItem(KEY) || v; } catch (e) { /* хранилище закрыто */ }
    if (mode) mode.value = v;
    var p = v.split("-");
    return { baudRate: +p[0], dataBits: +p[1], parity: p[2], stopBits: 1 };
  }
  function visible(s) { return s.replace(/[\x00-\x1f]/g, function (c) { return "<" + c.charCodeAt(0).toString(16).padStart(2, "0") + ">"; }); }

  async function listen(p) {
    port = p;
    stopping = false;
    try { await port.open(options()); } catch (e) {
      port = null;
      say("Порт занят другой программой или другой вкладкой. Закройте её и нажмите «Подключить сканер».");
      connect.hidden = false;
      return;
    }
    connect.hidden = true;
    if (forget) forget.hidden = false;
    say("Сканер подключён. Проведите паспорт.");
    var buf = "", timer = null;
    function flush() {
      var s = buf;
      buf = "";
      if (rawBox) rawBox.textContent = visible(s);
      if (s.replace(/[\x00-\x1f]/g, "").length > 20) send(s);
    }
    while (port && port.readable && !stopping) {
      reader = port.readable.getReader();
      try {
        for (;;) {
          var r = await reader.read();
          if (r.done) break;
          r.value.forEach(function (b) { buf = (buf + String.fromCharCode(b & 127)).slice(-1500); });
          clearTimeout(timer);
          timer = setTimeout(flush, 400);  // сканер шлёт документ одним куском, пауза = конец
        }
      } catch (e) {
        say("Сбой связи со сканером. Проверьте кабель и режим порта.");
      } finally { reader.releaseLock(); reader = null; }
    }
  }
  async function close() {
    stopping = true;
    if (reader) { try { await reader.cancel(); } catch (e) { /* порт уже закрыт */ } }
    if (port) { try { await port.close(); } catch (e) { /* порт уже закрыт */ } }
    port = null;
  }
  connect.addEventListener("click", function () {
    navigator.serial.requestPort().then(listen).catch(function () { say("Порт не выбран."); });
  });
  if (forget) forget.addEventListener("click", async function () {
    var p = port;
    await close();
    if (p && p.forget) await p.forget();
    location.reload();
  });
  if (mode) mode.addEventListener("change", async function () {
    try { localStorage.setItem(KEY, mode.value); } catch (e) { /* хранилище закрыто */ }
    var p = port;
    if (p) { await close(); listen(p); }
  });
  navigator.serial.addEventListener("disconnect", function () { port = null; connect.hidden = false; say("Сканер отключён."); });
  window.addEventListener("pagehide", close);
  options();
  navigator.serial.getPorts().then(function (ports) {
    if (ports.length) listen(ports[0]);
    else { connect.hidden = false; say("Сканер ещё не подключён к этой странице."); }
  });
})();
