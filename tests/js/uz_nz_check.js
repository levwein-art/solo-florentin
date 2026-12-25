// Макеты e-visa.gov.uz (списки, календари ngb) и nzeta.immigration.govt.nz (Material): id и подписи сняты с порталов 25.12.2026.
const { chromium } = require('playwright');
const fs = require('fs'), vm = require('vm'), path = require('path');
const ext = process.argv[2];
const box = { URL }; vm.runInNewContext(fs.readFileSync(path.join(ext, 'demo.js'), 'utf8') + ';this.f=demoFor', box);
const sel = (id, o) => `<select id=${id}><option value=""></option>${o.map(([v, t]) => `<option value=${v}>${t}</option>`).join('')}</select>`;
const uz = '<div id=app></div><button id=next>Next</button>';
const nz = `<div><label>Nationality as shown on the passport</label><mat-select id=nat></mat-select></div>
<div><label>Enter your passport number exactly as it appears</label><input id=pno></div>
<inz-date-picker><p>Select the expiry date as shown on your passport</p><mat-select id=ed></mat-select><mat-select id=em></mat-select><mat-select id=ey></mat-select></inz-date-picker>
<div><label>Enter your family/last name as shown</label><input id=ln></div><div><label>Enter your given name(s)</label><input id=fn></div>
<div><label>Have you ever been known by a different name?</label><mat-radio-group id=oth><mat-radio-button>No<input type=radio name=o></mat-radio-button><mat-radio-button>Yes<input type=radio name=o></mat-radio-button></mat-radio-group></div>
<div><label>Other family/last name</label><input id=oln></div>
<div><label>Select your gender</label><mat-radio-group id=sex><mat-radio-button>Female<input type=radio name=s></mat-radio-button><mat-radio-button>Male<input type=radio name=s></mat-radio-button></mat-radio-group></div>
<inz-date-picker><p>Select your date of birth</p><mat-select id=bd></mat-select><mat-select id=bm></mat-select><mat-select id=by></mat-select></inz-date-picker>
<div><label>Enter your place of birth</label><input id=bp></div><div><label>Select your country or territory of birth</label><mat-select id=bc></mat-select></div>
<div><label>Enter a valid email address</label><input id=e1></div><div><label>Confirm email address</label><input id=e2></div><button id=next>PROVIDE YOUR PHOTO</button>`;
(async () => {
  const b = await chromium.launch();
  const open = async (url, html) => { const pg = await b.newPage(); await pg.route('**/*', (r) => r.fulfill({ contentType: 'text/html; charset=utf-8', body: '<!doctype html><style>mat-select,mat-radio-group{display:block;height:20px;width:200px}</style>' + html })); await pg.goto(url);
    await pg.evaluate(() => { window.nexts = 0; document.getElementById('next').addEventListener('click', () => window.nexts++); }); return pg; };
  const run = async (pg, url, extra) => { const D = box.f(url); await pg.addScriptTag({ content: fs.readFileSync(path.join(ext, 'filler.js'), 'utf8') });
    return pg.evaluate((p) => window.__vcFill(p), { values: Object.assign({}, D.values, extra), fields: D.fields, overwrite: true, caseShort: 'T', serviceKey: D.service_key }); };
  const read = (pg) => pg.evaluate(() => Object.fromEntries([...document.querySelectorAll('input[id],select[id],mat-select')].map((e) => [e.id, (e.type === 'radio' || e.type === 'checkbox' ? String(e.checked) : e.tagName === 'MAT-SELECT' ? e.textContent : e.value) + (e.dataset.vcFilled === '0' ? ' ?' : '')]).concat([['nexts', window.nexts]])));

  const U = 'https://e-visa.gov.uz/application', pg = await open(U, uz);
  await pg.evaluate((steps) => {
    const app = document.getElementById('app'); let n = 0;
    // календарь: дата из поля не принимается, только щелчок по дню; прошлые дни закрыты
    window.cal = (host, y, m, selects, onpick, min) => { const M = 'Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split(' ');
      const dp = document.createElement('ngb-datepicker'); host.append(dp);
      const draw = () => { dp.innerHTML = (selects ? `<select>${M.map((x, i) => `<option value=${i + 1}>${x}</option>`).join('')}</select><select>${Array.from({ length: 201 }, (_, i) => `<option value=${1900 + i}>${1900 + i}</option>`).join('')}</select>`
        : '<button class=ngb-dp-arrow-btn>&lt;</button><button class=ngb-dp-arrow-btn>&gt;</button>') + `<div class=ngb-dp-month-name> ${M[m - 1]} ${y} </div>` +
        Array.from({ length: new Date(y, m, 0).getDate() }, (_, i) => `<div class="ngb-dp-day${min && new Date(y, m - 1, i + 1) < min ? ' disabled' : ''}"> ${i + 1} </div>`).join('');
        if (selects) { const s = dp.querySelectorAll('select'); s[0].value = m; s[1].value = y; s[0].onchange = () => { m = +s[0].value; draw(); }; s[1].onchange = () => { y = +s[1].value; draw(); }; }
        else dp.querySelectorAll('button').forEach((x, i) => { x.onclick = () => { m += i ? 1 : -1; if (m > 12) { m = 1; y++; } if (m < 1) { m = 12; y--; } draw(); }; });
        dp.querySelectorAll('.ngb-dp-day').forEach((d) => { d.onclick = () => onpick([d.textContent.trim().padStart(2, '0'), String(m).padStart(2, '0'), y].join('.')); }); };
      draw(); return dp; };
    window.show = () => { app.innerHTML = steps[n]; window.picked = window.picked || [];
      if (n === 0) { const v = document.getElementById('visaType'); v.addEventListener('change', () => setTimeout(() => { document.getElementById('applicantPurposeVisit').innerHTML = '<option value=""></option><option value=1>TOURISM</option><option value=2>BUSINESS</option>'; }, 300)); }
      if (n === 1) [0, 1].forEach((i) => cal(app, 2026, 12, false, (d) => { window.picked[i] = d; }, new Date(2026, 11, 25)));
      if (n === 2) app.querySelectorAll('.d').forEach((w) => { let dp; const inp = w.querySelector('input'); w.querySelector('button').onclick = () => { if (dp) { dp.remove(); dp = null; } else dp = cal(app, 2026, 12, true, (d) => { inp.value = d; dp.remove(); dp = null; }); }; }); };
    document.getElementById('next').addEventListener('click', () => { n++; show(); }); show();
  }, [sel('infoCitizenship', [[1, 'INDIA'], [27, 'GERMANY'], [3, 'INDONESIA']]) + sel('applicantDocType', [[1, 'ORDINARY PASSPORT']]) + sel('visaType', [[1, 'SINGLE'], [2, 'DOUBLE'], [3, 'MULTIPLY']]) + '<select id=applicantPurposeVisit></select>', '',
    ['applicantSurname', 'applicantName', 'applicantBirthday', 'applicantBirthPlace', 'applicantDocSeriesNumber', 'applicantPermanentResidence', 'applicantWorkPosition', 'applicantPhoneNumber', 'applicantPreliminaryPlaceResidence'].map((i) => `<input id=${i}>`).join('') +
    '<label><input type=checkbox id=applicantSurnameChanged></label><label><input type=radio name=x id=applicantMale></label><label><input type=radio name=x id=applicantFemale></label>' +
    ['dpIssueDate', 'dpExpiredDate'].map((i) => `<div class=d><input name=${i} id=${i} readonly><button>c</button></div>`).join('')]);
  const r1 = await run(pg, U); const s1 = await read(pg);
  await pg.click('#next'); await pg.waitForFunction(() => window.picked.length === 2 && window.picked[1]); const picked = await pg.evaluate(() => window.picked);
  await pg.waitForTimeout(1500); await pg.click('#next'); await pg.waitForFunction(() => { const e = document.getElementById('applicantPreliminaryPlaceResidence'); return e && e.value; }); await pg.waitForTimeout(300); const s3 = await read(pg);

  const U0 = await open(U, `<div>${sel('infoCitizenship', [[1, 'INDIA']]) + sel('applicantDocType', [[1, 'ORDINARY PASSPORT']]) + sel('visaType', [[1, 'SINGLE']])}</div><button id=next>Next</button>`);
  const noEntries = await run(U0, U, { entries: '' }); const s0 = await read(U0);

  const N = 'https://nzeta.immigration.govt.nz/', np = await open(N, nz);
  await np.evaluate(() => { const days = Array.from({ length: 31 }, (_, i) => String(i + 1).padStart(2, '0')), months = 'January February March April May June July August September October November December'.split(' '), years = Array.from({ length: 140 }, (_, i) => String(1910 + i));
    const lists = { nat: ['Germany', 'Niger', 'Nigeria'], bc: ['Germany', 'Niger'], ed: days, bd: days, em: months, bm: months, ey: years, by: years };
    document.querySelectorAll('mat-select').forEach((s) => { s.onclick = () => { const p = document.createElement('div'); p.className = 'pane'; ['search', ...lists[s.id]].forEach((t) => { const o = document.createElement('mat-option'); o.textContent = ' ' + t + ' '; o.onclick = () => { s.innerHTML = `<span class=mat-mdc-select-value-text>${t}</span>`; p.remove(); }; p.append(o); }); document.body.append(p); }; }); });
  const nr = await run(np, N); const ns = await read(np);
  ns.radios = await np.evaluate(() => [...document.querySelectorAll('mat-radio-group')].map((g) => g.querySelector('input:checked')?.parentElement.textContent).join());
  console.log(JSON.stringify({ r1, s1, picked, s3, noEntries, s0, nr, ns })); await b.close();
})().catch((e) => { console.error(e); process.exit(1); });
