// Пустые текстовые поля портал отдаёт с пробелом внутри, это тоже в макете.
// Макет анкеты visa.kdmid.ru: id и списки сняты с живой анкеты 23.12.2026. Страницы меняются без перезагрузки, как на портале.
const { chromium } = require('playwright');
const fs = require('fs'), vm = require('vm'), path = require('path');
const ext = process.argv[2];
const box = {}; vm.runInNewContext(fs.readFileSync(path.join(ext, 'demo.js'), 'utf8') + ';this.D=DEMO_CASE', box);
const months = ['', 'Январь', 'Февраль', 'Март', 'Апрель', 'Май', 'Июнь', 'Июль', 'Август', 'Сентябрь', 'Октябрь', 'Ноябрь', 'Декабрь'];
const P = 'ctl00_phBody_StepViewM';
const inp = (s, id, max, hid) => `<input id="${P}${s}Step_${id}" value=" " maxlength=${max} ${hid ? 'style="display:none"' : ''}>`;
const sel = (s, id, o) => `<select id="${P}${s}Step_${id}"><option value=""></option>${o.map(([v, t]) => `<option value="${v}">${t}</option>`).join('')}</select>`;
const date = (s, id) => inp(s, id + '_Day', 2) + sel(s, id + '_Month', months.slice(1).map((m, i) => [i + 1, m])) + inp(s, id + '_Year', 4);
const yn = [['1', 'да'], ['0', 'нет']];
const pages = [
  () => sel('VisaDetails', 'Nationality_List', [['AUT', 'АВСТРИЯ'], ['D', 'ФРГ'], ['USA', 'США']]) + sel('VisaDetails', 'NationalityLoss_Condition_List', yn) +
    sel('VisaDetails', 'VisaType_GoalSect', [['103', 'ЧАСТНЫЕ ВИЗИТЫ'], ['105', 'ТУРИЗМ']]) + sel('VisaDetails', 'VisaType_Goal', []) + sel('VisaDetails', 'VisaType_VisaKind', []) +
    sel('VisaDetails', 'VisaMulti_List', [['1', 'ОДНОКРАТНАЯ'], ['2', 'ДВУКРАТНАЯ'], ['M', 'МНОГОКРАТНАЯ']]) + date('VisaDetails', 'EntryDate') + date('VisaDetails', 'DepartureDate'),
  () => inp('PersonalDetails', 'SurnameLat_TextBox', 30) + inp('PersonalDetails', 'NamesLat_TextBox', 60) + sel('PersonalDetails', 'Surnames_Condition_List', yn) +
    inp('PersonalDetails', 'Surnames_ExNamesTable_ExName1_TextBox', 60) + sel('PersonalDetails', 'Sex_List', [['M', 'Мужской'], ['F', 'Женский']]) +
    date('PersonalDetails', 'BirthDate') + inp('PersonalDetails', 'BirthPlace_TextBox', 120) + sel('PersonalDetails', 'Emigration_Condition_List', yn),
  () => inp('PassportDetails', 'PassNum_TextBox', 20) + date('PassportDetails', 'PassDateIssue') + date('PassportDetails', 'PassDateExpire'),
  () => sel('VisitDetails', 'WhoInvited_Code_List', [['0', 'Нет'], ['1', 'Туристическая компания']]) + inp('VisitDetails', 'WhoInvited_Name_TextBox', 500) +
    inp('VisitDetails', 'WhoInvited_Address_TextBox', 120) + inp('VisitDetails', 'WhoInvited_ReferenceNumber_TextBox', 10) + inp('VisitDetails', 'WhoInvited_ConfirmNumber_TextBox', 10) +
    `<div id=rows>${inp('VisitDetails', 'Route_CityName1_TextBox', 60)}</div><button type=button id="${P}VisitDetailsStep_Route_AddRowButton">+</button>` +
    sel('VisitDetails', 'Insurance_Condition_List', yn) + inp('VisitDetails', 'Insurance_Textbox_TextBox', 100) + sel('VisitDetails', 'Trips_Condition_List', yn),
  () => sel('Finish', 'HomeAddress_Condition_List', yn) + inp('Finish', 'HomeAddress_Place_TextBox', 120) + inp('Finish', 'HomeAddress_Phone_TextBox', 20) + inp('Finish', 'HomeAddress_Email_TextBox', 60) +
    sel('Finish', 'Occupation_Condition_List', yn) + inp('Finish', 'Occupation_OrgName_TextBox', 100) + inp('Finish', 'Occupation_Position_TextBox', 100) +
    inp('Finish', 'Occupation_Address_TextBox', 120) + inp('Finish', 'Occupation_Phone_TextBox', 20) + sel('Finish', 'Children_Condition_List', yn) + sel('Finish', 'Relatives_Condition_List', yn),
  () => sel('Destination', 'Destinations_Destination1_List', [['31119', 'Визовый центр'], ['BER', 'ПОСОЛЬСТВО']]),
];
(async () => {
  const b = await chromium.launch(), pg = await b.newPage();
  await pg.route('**/*', (r) => r.fulfill({ contentType: 'text/html; charset=utf-8', body: '<main id=m></main>' }));
  await pg.goto('https://visa.kdmid.ru/Authorized/Petition.aspx');
  await pg.evaluate(() => { HTMLElement.prototype.focus = function () {}; }); // окно расширения открыто: страница не в фокусе
  const setPage = (i) => pg.evaluate(([html, P]) => {
    const m = document.getElementById('m'); m.innerHTML = html;
    const q = (x) => document.getElementById(P + 'VisaDetailsStep_VisaType_' + x);
    const later = (e, o) => { e.disabled = true; setTimeout(() => { e.innerHTML = '<option value=""></option>' + o; e.disabled = false; }, 300); };
    if (q('Goal')) {
      q('Goal').disabled = q('VisaKind').disabled = true;
      q('GoalSect').onchange = () => later(q('Goal'), '<option value="127">ТУРИЗМ</option>');
      q('Goal').onchange = () => later(q('VisaKind'), '<option value="6">ТУРИСТИЧЕСКАЯ</option><option value="18">ПО БРОНИ</option>');
    }
    // подсказка в поле, как на портале: focus убирает пробел, blur без focus возвращает его поверх вписанного
    m.querySelectorAll('input').forEach((e) => { let empty = true;
      e.addEventListener('focus', () => { if (empty) { e.value = ''; empty = false; } });
      e.addEventListener('blur', () => { if (empty || !e.value) { e.value = ' '; empty = true; } }); });
    const add = document.getElementById(P + 'VisitDetailsStep_Route_AddRowButton');
    if (add) add.onclick = () => { const r = document.getElementById('rows'), i = document.createElement('input'); i.id = P + 'VisitDetailsStep_Route_CityName' + (r.children.length + 1) + '_TextBox'; r.append(i); };
  }, [pages[i](), P]);
  const read = () => pg.evaluate(() => Object.fromEntries([...document.querySelectorAll('#m input,#m select')].map((e) => [e.id.replace(/.*Step_/, ''), e.value.trim() + (e.dataset.vcFilled === '0' ? ' ?' : '')])));
  const out = [];
  await setPage(0); await pg.addScriptTag({ content: fs.readFileSync(path.join(ext, 'filler.js'), 'utf8') });
  await pg.evaluate((p) => window.__vcFill(p), { values: box.D.values, fields: box.D.fields, overwrite: true, caseShort: 'T' });
  out.push(await read());
  for (let i = 1; i < pages.length; i++) { await setPage(i); await pg.waitForTimeout(2600); out.push(await read()); } // «Далее» нажал человек, дальше само
  console.log(JSON.stringify(out)); await b.close();
})().catch((e) => { console.error(e); process.exit(1); });
