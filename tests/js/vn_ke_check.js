// Макеты evisa.gov.vn (поля Ant Design) и etakenya.go.ke (список стран): id и пункты списков сняты с порталов 23.12.2026.
const { chromium } = require('playwright');
const fs = require('fs'), vm = require('vm'), path = require('path');
const ext = process.argv[2];
const box = { URL }; vm.runInNewContext(fs.readFileSync(path.join(ext, 'demo.js'), 'utf8') + ';this.f=demoFor', box);
const inputs = ['ttcnHo', 'ttcnDemVaTen', 'ttcnEmail', 'ttcnConfirmEmail', 'ttcnTonGiao', 'ttcnNoiSinh', 'hcSo', 'hcNoiCap', 'ttllDcThuongTru', 'ttllDcLienHe', 'ttllSdt', 'ttcdSoNgayTamTru', 'ttcdDcTamTru', 'kpbhGhiCuThe'];
const dates = ['ttcnNgayThangNamSinhStr', 'nddnTtdtTuNgayStr', 'nddnTtdtDenNgayStr', 'ttcdThoiGianNcStr'];
const sels = { ttcnGioiTinh: ['Male', 'Female'], ttcnMaQt: ['Germany', 'France'], ttcdTinhTp: ['HA NOI City', 'HA TINH'], ttcdPhuongXa: ['HOAN KIEM WARD'], ttcdNcCuaKhau: ['Noi Bai Int Airport', 'Noi Bai Seaport'],
  ttcdXcCuaKhau: ['Tan Son Nhat Int Airport (Ho Chi Minh City)'], ttcdMucDich: ['Tourist', 'Business'], kpbhMuaBaoHiem: ['Yes', 'No'] };
const radio = (q, id) => `<div><span>${q}</span><div class="ant-radio-group" id="${id || ''}"><label>No<input type=radio value=0 checked name="${q}"></label><label>Yes<input type=radio value=1 name="${q}"></label></div></div>`;
const vn = inputs.map((i) => `<input id=basic_${i}>`).join('') + dates.map((i) => `<div class="ant-picker"><input class=dt id=basic_${i}></div>`).join('') +
  Object.keys(sels).map((i) => `<div class="ant-select"><div class="ant-select-selector"><input id=basic_${i}></div></div>`).join('') +
  radio('Have you been to Viet Nam in the last 01 year?') + radio('To issue e-Visa for', 'basic_nddnTtDeNghi') + radio('Agency that the applicant plans to contact when enter?') +
  '<label class="ant-checkbox-wrapper"><input type=checkbox checked>Agree to create account by email</label><label class="ant-checkbox-wrapper"><input type=checkbox id=decl>I hereby declare</label><button id=next>Next</button>';
const ke = '<h1>Country of Residence</h1><input type=search name=search>' + ['Italy', 'Germany'].map((c) => `<a href="#" phx-click="select_residence_country"><span>🇩🇪</span><span>${c}</span></a>`).join('') + '<button id=next>Continue</button>';
(async () => {
  const b = await chromium.launch();
  const open = async (url, html) => { const pg = await b.newPage(); await pg.route('**/*', (r) => r.fulfill({ contentType: 'text/html; charset=utf-8', body: '<!doctype html>' + html })); await pg.goto(url); return pg; };
  const run = async (pg, url, extra, key) => { const D = box.f(url); await pg.addScriptTag({ content: fs.readFileSync(path.join(ext, 'filler.js'), 'utf8') });
    return pg.evaluate((p) => window.__vcFill(p), { values: Object.assign({}, D.values, extra), fields: D.fields, overwrite: true, caseShort: 'T', serviceKey: key || D.service_key }); };
  const U = 'https://evisa.gov.vn/e-visa/foreigners', pg = await open(U, vn);
  await pg.evaluate((sels) => {
    window.nexts = 0; document.getElementById('next').onclick = () => window.nexts++;
    document.querySelectorAll('.dt').forEach((e) => { let ok = ''; e.addEventListener('keydown', (k) => { if (k.key === 'Enter') ok = e.value; }); e.addEventListener('blur', () => { e.value = ok; }); });
    Object.entries(sels).forEach(([id, opts]) => { const e = document.getElementById('basic_' + id), s = e.closest('.ant-select'); let dd;
      const draw = () => { dd.querySelectorAll('.ant-select-item-option').forEach((x) => x.remove()); opts.filter((o) => o.toLowerCase().includes(e.value.toLowerCase())).forEach((o) => { const d = document.createElement('div'); d.className = 'ant-select-item-option'; d.textContent = o;
        d.onclick = () => { let i = s.querySelector('.ant-select-selection-item'); if (!i) { i = document.createElement('span'); i.className = 'ant-select-selection-item'; s.append(i); } i.textContent = o; e.value = ''; }; dd.append(d); }); };
      s.firstChild.addEventListener('mousedown', () => { if (!dd) { dd = document.createElement('div'); dd.className = 'ant-select-dropdown'; dd.innerHTML = `<div id="basic_${id}_list"></div>`; document.body.append(dd); } draw(); });
      e.addEventListener('input', () => dd && draw()); });
  }, sels);
  const read = () => pg.evaluate(() => Object.fromEntries([...document.querySelectorAll('input[id^=basic_]')].map((e) => { const s = e.closest('.ant-select'), m = s || e.closest('.ant-picker') || e;
    return [e.id.slice(6), ((s && s.querySelector('.ant-select-selection-item') || {}).textContent || e.value) + (m.dataset.vcFilled === '0' ? ' ?' : '')]; }).concat([
      ['radios', [...document.querySelectorAll('.ant-radio-group')].map((g) => g.querySelector(':checked').value + (g.dataset.vcFilled || '-')).join()], ['decl', document.getElementById('decl').checked], ['nexts', window.nexts],
      ['account', document.querySelector('.ant-checkbox-wrapper').dataset.vcFilled]])));
  await run(pg, U); const single = await read();
  await run(pg, U, { vn_visited_last_year: 'yes' }, 'vn-evisa-multi'); const multi = await read();
  const K = 'https://etakenya.go.ke/form/apply/residence-country', kp = await open(K, ke);
  await kp.evaluate(() => { window.hits = []; document.querySelectorAll('a,button').forEach((a) => a.addEventListener('click', () => window.hits.push(a.textContent))); });
  const kr = await run(kp, K);
  console.log(JSON.stringify({ single, multi, ke: { r: kr, hits: await kp.evaluate(() => window.hits) } })); await b.close();
})().catch((e) => { console.error(e); process.exit(1); });
