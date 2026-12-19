const { chromium } = require('playwright');
const fs = require('fs');
(async () => {
  const b = await chromium.launch(); const pg = await b.newPage();
  await pg.setContent(`
  <h2>Personal</h2>
  <label for=a>Фамилия</label><input id=a>
  <label for=b>Дата рождения</label><input id=b placeholder="dd.mm.yyyy">
  <label for=c>Did you acquire Nationality by birth or by naturalization?</label><select id=c><option value=""></option><option value="B">By Birth</option><option value="N">Naturalization</option></select>
  <label for=d>Educational Qualification</label><select id=d><option value=""></option><option>GRADUATE</option><option>POST GRADUATE</option></select>
  <label for=e>When and why did you lose Russian citizenship</label><input id=e>
  <label for=f>Name of the institution you are going to visit</label><input id=f>
  <label for=g>Invitation number</label><input id=g>
  <label for=h>Insurance company and policy number</label><input id=h>
  <label for=i>Itinerary</label><textarea id=i></textarea>
  <label for=j>Number of entries</label><select id=j><option value=""></option><option>Single</option><option>Double</option></select>
  <label for=k>Name of employer</label><input id=k>
  <fieldset><legend>Have you ever been a Chinese citizen?</legend><label><input type=radio name=q value=yes>Yes</label><label><input type=radio name=q value=no>No</label></fieldset>
  `);
  await pg.addScriptTag({ content: fs.readFileSync(process.argv[2], 'utf8') });
  const r = await pg.evaluate(() => window.__vcFill({ values: {
    last_name_latin: 'MUSTER', birth_date: '1980-02-03', nationality_by: 'birth', education: 'post_graduate',
    ru_citizenship_details: '1995, emigration', inviter_name: 'EXPO-TOUR', invitation_number: '017627',
    insurance_policy: 'ERGO 123', places_to_visit: 'Moscow, Kazan', entries: 'double', employer_name: 'ACME GmbH',
    cn_former_citizen: 'no' }, fields: [] }));
  const vals = await pg.evaluate(() => Object.fromEntries(Array.from(document.querySelectorAll('input:not([type=radio]),select,textarea')).map(e => [e.id, e.tagName === 'SELECT' ? e.options[e.selectedIndex].text : e.value]).concat([['q', (document.querySelector('input[name=q]:checked')||{}).value]])));
  console.log(JSON.stringify({ r, vals }));
  await b.close();
})();
