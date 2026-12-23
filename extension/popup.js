// Окно расширения: настройки, поиск дела, заполнение текущей вкладки, загрузка файлов дела в поле страницы.
"use strict";
const $ = (id) => document.getElementById(id);
let cfg = { site: "", token: "" };
let current = null;

function show(id, on) { $(id).hidden = !on; }
function err(msg) { $("err").textContent = msg || ""; }

async function api(path, raw) {
  const r = await fetch(cfg.site.replace(/\/$/, "") + path, { headers: { Authorization: "Bearer " + cfg.token }, credentials: "omit" });
  if (r.status === 401) throw new Error("Ключ не подходит или отозван. Откройте ⚙ и вставьте новый.");
  if (!r.ok) throw new Error("Сайт ответил " + r.status);
  return raw ? r : r.json();
}

async function loadSettings() {
  cfg = Object.assign({ site: "https://soloflorentin.de", token: "" }, await chrome.storage.local.get(["site", "token"]));
  $("site").value = cfg.site; $("token").value = cfg.token;
  if (!cfg.token) { show("settings", true); await tokenFromPage(); return; }
  show("main", true); search("");
}

// Сотрудник только что создал ключ на странице «Расширение» нашего сайта: подставляем его в поле, сохраняет сотрудник.
async function tokenFromPage() {
  try {
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    const url = new URL(tab.url);
    if (url.origin !== new URL(cfg.site).origin || !url.pathname.startsWith("/admin/extension")) return;
    const [res] = await chrome.scripting.executeScript({
      target: { tabId: tab.id },
      func: () => document.querySelector('.ext-token-new [data-copy^="vcx_"]')?.dataset.copy || "",
    });
    if (res.result) { $("token").value = res.result; $("who").textContent = "Ключ взят со страницы. Нажмите «Сохранить и проверить»."; }
  } catch (e) { /* нет доступа к вкладке: ключ вставят вручную */ }
}

$("gear").onclick = () => show("settings", $("settings").hidden);
$("save").onclick = async () => {
  err(""); cfg.site = $("site").value.trim(); cfg.token = $("token").value.trim();
  await chrome.storage.local.set(cfg);
  try { const me = await api("/api/ext/me"); $("who").textContent = "Вы вошли как " + me.email; show("settings", false); show("main", true); search(""); }
  catch (e) { err(e.message); }
};

let timer;
$("q").oninput = () => { clearTimeout(timer); timer = setTimeout(() => search($("q").value), 300); };

async function search(q) {
  err(""); show("case", false); $("cases").hidden = false;
  try {
    const data = await api("/api/ext/cases?q=" + encodeURIComponent(q));
    const ul = $("cases"); ul.textContent = "";
    if (!data.cases.length) { const li = document.createElement("li"); li.textContent = "Дел не найдено"; ul.appendChild(li); }
    data.cases.forEach((c) => {
      const li = document.createElement("li");
      li.textContent = c.client + " · " + c.service + " (" + c.short + ")";
      li.onclick = () => openCase(c.id);
      ul.appendChild(li);
    });
  } catch (e) { err(e.message); }
}

async function openCase(id) {
  err("");
  try { current = await api("/api/ext/cases/" + id); } catch (e) { err(e.message); return; }
  showCase();
}

function showCase() {
  $("cases").hidden = true; show("case", true);
  $("c-title").textContent = (current.values.first_name_latin || "") + " " + (current.values.last_name_latin || current.client.name || "");
  $("c-service").textContent = current.service + " · " + current.short;
  $("c-portal").href = current.portal.url || "#"; $("c-portal").hidden = !current.portal.url;
  $("c-admin").href = cfg.site.replace(/\/$/, "") + current.admin_url;
  $("result").textContent = "";
  const ul = $("docs"); ul.textContent = "";
  current.documents.forEach((d) => {
    const li = document.createElement("li");
    const span = document.createElement("span"); span.textContent = d.label + ": " + d.name;
    const b = document.createElement("button"); b.textContent = "В поле страницы";
    b.onclick = () => attach(d, b);
    li.append(span, b); ul.appendChild(li);
  });
}
$("back").onclick = () => { show("case", false); $("cases").hidden = false; };
$("demo").onclick = async () => {
  err("");
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  current = demoFor(tab && tab.url); show("settings", false); show("main", true); showCase();
};

async function tabId() {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (!tab || !/^https?:/.test(tab.url || "")) throw new Error("Откройте страницу портала в этой вкладке.");
  if (tab.url.startsWith(cfg.site)) throw new Error("Это наш сайт. Откройте вкладку с официальным порталом.");
  return tab.id;
}

async function inject(id) { await chrome.scripting.executeScript({ target: { tabId: id }, files: ["filler.js"] }); }

$("fill").onclick = async () => {
  err(""); $("result").textContent = "Заполняю…";
  try {
    const id = await tabId(); await inject(id);
    const [res] = await chrome.scripting.executeScript({
      target: { tabId: id },
      func: (payload) => window.__vcFill(payload),
      args: [{ serviceKey: current.service_key, values: current.values, fields: current.fields, overwrite: $("overwrite").checked, caseShort: current.short }],
    });
    const r = res.result || {};
    $("result").textContent = "Заполнено полей: " + (r.filled || 0) + ". Не распознано на странице: " + (r.unknown || 0) +
      ". Проверьте подсвеченные поля и данные в панели справа внизу.";
    if (r.captcha) {
      await task("captcha", "");
      $("result").textContent += current.demo ? " На странице капча: её проходит человек." : " На странице капча: задача «Пройдите капчу» отправлена сотрудникам.";
    }
  } catch (e) { err(e.message); $("result").textContent = ""; }
};

async function task(kind, note) {
  if (current.demo) return null; // тестовое дело: сотрудников не тревожим
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  const r = await fetch(cfg.site.replace(/\/$/, "") + "/api/ext/cases/" + current.id + "/tasks", {
    method: "POST", credentials: "omit",
    headers: { Authorization: "Bearer " + cfg.token, "Content-Type": "application/json" },
    body: JSON.stringify({ kind, note, url: tab && /^https:/.test(tab.url || "") ? tab.url : "" }),
  });
  if (!r.ok) throw new Error("Сайт ответил " + r.status);
  return r.json();
}

$("ready").onclick = async () => {
  err("");
  try { await task("ready", ""); $("result").textContent = current.demo ? "Тестовое дело: задача сотрудникам не отправлена." : "Сотрудники получили задачу «Проверьте и нажмите Отправить»."; }
  catch (e) { err(e.message); }
};

async function attach(doc, btn) {
  err(""); btn.disabled = true; btn.textContent = "…";
  try {
    const id = await tabId(); await inject(id);
    const r = await api("/api/ext/cases/" + current.id + "/documents/" + doc.id, true);
    const buf = new Uint8Array(await r.arrayBuffer());
    let bin = ""; for (let i = 0; i < buf.length; i += 0x8000) bin += String.fromCharCode.apply(null, buf.subarray(i, i + 0x8000));
    const [res] = await chrome.scripting.executeScript({
      target: { tabId: id },
      func: (p) => window.__vcAttach(p),
      args: [{ b64: btoa(bin), name: doc.name, type: doc.content_type, kind: doc.kind }],
    });
    btn.textContent = res.result && res.result.ok ? "✓ Загружено" : "Нет поля для файла";
  } catch (e) { err(e.message); btn.textContent = "В поле страницы"; }
  btn.disabled = false;
}

loadSettings();
