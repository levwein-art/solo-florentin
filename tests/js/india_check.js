// Макет входного окна и первой страницы indianvisaonline.gov.in: id и значения списков сняты с портала 23.12.2026.
const { chromium } = require('playwright');
const fs = require('fs'), vm = require('vm'), path = require('path');
const ext = process.argv[2];
const box = {}; vm.runInNewContext(fs.readFileSync(path.join(ext, 'demo.js'), 'utf8') + ';this.f=demoFor', Object.assign(box, { URL }));
const D = box.f('https://indianvisaonline.gov.in/evisa/Registration');
const sel = (id, o, st) => `<select id="${id}" ${st || ''}><option value="">Select</option>${o.map(([v, t]) => `<option value="${v}">${t}</option>`).join('')}</select>`;
const html = `<div id=gate><input id=gate_passport maxlength=14>${sel('gate_nationality', [['AUSTRIA', 'AUSTRIA'], ['GERMANY', 'GERMANY']])}<input id=gate_name>
<label><input type=radio name=q1 value=YES>Yes</label><label><input type=radio name=q1 value=NO>No</label></div>
<div id=main style="display:none">${sel('nationality_id', [['AUT', 'AUSTRIA'], ['DEU', 'GERMANY']])}${sel('ppt_type_id', [['1', 'ORDINARY PASSPORT'], ['2', 'OFFICIAL PASSPORT']])}
${sel('missioncode_id', [['I004', 'DELHI AIRPORT'], ['G1', 'GOA AIRPORT(DABOLIM)'], ['G2', 'GOA AIRPORT (MOPA)'], ['M1', 'MUMBAI AIRPORT'], ['M2', 'MUMBAI SEAPORT'], ['B', 'BENGALURU AIRPORT']])}
<input id=dob_id><input id=email_id><input id=email_re_id>${sel('visaPurposeDropdown', [['21', 'e-Tourist Visa 1 year'], ['251', 'e-Tourist Visa 30 days'], ['27', 'e-Business']], 'style="display:none"')}<div class="chosen-container">x</div>
<input id=jouryney_id readonly><input id=captcha><input type=checkbox id=read_instructions_check></div>`;
(async () => {
  const b = await chromium.launch(), pg = await b.newPage();
  await pg.route('https://indianvisaonline.gov.in/**', (r) => r.fulfill({ contentType: 'text/html', body: html }));
  await pg.goto('https://indianvisaonline.gov.in/evisa/Registration');
  await pg.addScriptTag({ content: fs.readFileSync(path.join(ext, 'filler.js'), 'utf8') });
  const run = (extra, key) => pg.evaluate(async (p) => { const r = await window.__vcFill(p);
    return { r, vals: Object.fromEntries([...document.querySelectorAll('input:not([type=radio]):not([type=checkbox]),select')].map((e) => [e.id, e.value])), checks: document.querySelectorAll(':checked:not(option)').length }; },
    { values: Object.assign({}, D.values, extra), fields: D.fields, overwrite: true, caseShort: 'T', serviceKey: key || D.service_key });
  const out = { gate: await run() };
  await pg.evaluate(() => { document.getElementById('gate').remove(); document.getElementById('main').style.display = ''; });
  out.page = await run();
  await pg.evaluate(() => document.querySelectorAll('select').forEach((s) => { s.value = ''; }));
  out.goa = await run({ port_arrival: 'Goa' }, 'in-e-business');
  out.blr = await run({ port_arrival: 'Bangalore International Airport' });
  out.sea = await run({ port_arrival: 'Mumbai Seaport' });
  console.log(JSON.stringify(out)); await b.close();
})().catch((e) => { console.error(e); process.exit(1); });
