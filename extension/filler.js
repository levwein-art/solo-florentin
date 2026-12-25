// Заполнение формы портала данными дела. Работает в открытой вкладке сотрудника.
// Ничего не отправляет: не нажимает «Далее», «Оплатить», «Отправить» и не трогает капчу.
// Поле распознаётся по подписи (label, aria-label, placeholder, текст рядом) и разделу страницы.
(function () {
  "use strict";
  if (window.__vcFill) return;

  // ---------- значения дела, приведённые к виду порталов ----------
  const COUNTRIES = {
    GERMANY: ["germany", "deutschland", "германия", "фрг", "deu", "de", "german", "deutsch", "deutsche", "немецкое", "германии"],
    AUSTRIA: ["austria", "österreich", "австрия", "aut", "at"],
    SWITZERLAND: ["switzerland", "schweiz", "швейцария", "che", "ch"],
    RUSSIA: ["russia", "russian federation", "russland", "россия", "рф", "rus", "ru", "российское"],
    UKRAINE: ["ukraine", "украина", "ukr", "ua"],
    BELARUS: ["belarus", "weißrussland", "беларусь", "blr", "by"],
    KAZAKHSTAN: ["kazakhstan", "kasachstan", "казахстан", "kaz", "kz"],
    POLAND: ["poland", "polen", "польша", "pol", "pl"],
    NETHERLANDS: ["netherlands", "niederlande", "нидерланды", "nld", "nl"],
    FRANCE: ["france", "frankreich", "франция", "fra", "fr"],
    ITALY: ["italy", "italien", "италия", "ita", "it"],
    SPAIN: ["spain", "spanien", "испания", "esp", "es"],
    "UNITED KINGDOM": ["united kingdom", "uk", "großbritannien", "великобритания", "gbr", "gb"],
    "UNITED STATES": ["united states", "usa", "сша", "usa", "us"],
    ISRAEL: ["israel", "израиль", "isr", "il"],
    TURKEY: ["turkey", "türkei", "турция", "tur", "tr", "turkiye"],
    LATVIA: ["latvia", "lettland", "латвия", "lva", "lv"],
    LITHUANIA: ["lithuania", "litauen", "литва", "ltu", "lt"],
    ESTONIA: ["estonia", "estland", "эстония", "est", "ee"],
    MOLDOVA: ["moldova", "moldau", "молдова", "mda", "md"],
    GEORGIA: ["georgia", "georgien", "грузия", "geo"],
    ARMENIA: ["armenia", "armenien", "армения", "arm", "am"],
    AZERBAIJAN: ["azerbaijan", "aserbaidschan", "азербайджан", "aze", "az"],
    UZBEKISTAN: ["uzbekistan", "usbekistan", "узбекистан", "uzb", "uz"],
    INDIA: ["india", "indien", "индия", "ind", "in"],
    CHINA: ["china", "китай", "chn", "cn"],
    VIETNAM: ["vietnam", "viet nam", "вьетнам", "vnm", "vn"],
    THAILAND: ["thailand", "таиланд", "tha", "th"],
  };
  const MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"];

  const MONTHS_RU = ["янв", "фев", "мар", "апр", "ма", "июн", "июл", "авг", "сен", "окт", "ноя", "дек"];
  const MONTHS_DE = ["jan", "feb", "mär", "apr", "mai", "jun", "jul", "aug", "sep", "okt", "nov", "dez"];
  function monthIs(text, i) { return [MONTHS, MONTHS_RU, MONTHS_DE].some((l) => text.startsWith(l[i])) && !(i === 4 && text.startsWith("мар")); }

  function norm(s) { return String(s || "").toLowerCase().replace(/[\s ]+/g, " ").replace(/[*:()]/g, "").trim(); }
  function countryKey(v) {
    const n = norm(v).replace(/\./g, "");
    for (const [en, list] of Object.entries(COUNTRIES)) if (n === en.toLowerCase() || list.includes(n)) return en;
    return "";
  }
  // русское название любой страны по английскому, немецкому или русскому (порталы МИД РФ принимают только русское)
  let regionIndex = null;
  function countryRu(v) {
    if (!regionIndex) {
      regionIndex = new Map();
      const names = ["en", "de", "ru"].map((l) => new Intl.DisplayNames([l], { type: "region", fallback: "none" }));
      const A = "ABCDEFGHIJKLMNOPQRSTUVWXYZ";
      for (const a of A) for (const b of A) {
        const ru = names[2].of(a + b); if (!ru) continue;
        names.forEach((n) => { const x = n.of(a + b); if (x && !regionIndex.has(norm(x))) regionIndex.set(norm(x), ru); });
      }
    }
    return regionIndex.get(norm(v)) || "";
  }
  function splitName(full) {
    const parts = String(full || "").trim().split(/\s+/);
    if (parts.length < 2) return { first: parts[0] || "", last: parts[0] || "" };
    return { first: parts.slice(0, -1).join(" "), last: parts[parts.length - 1] };
  }
  function splitPhone(p) {
    const s = String(p || "").trim();
    const m = s.match(/^(?:\+|00)(\d{1,3})[\s\-/()]*(.*)$/);
    if (m) return { cc: m[1], num: m[2].replace(/\D/g, "") };
    return { cc: "49", num: s.replace(/\D/g, "").replace(/^0/, "") };
  }

  function derive(values) {
    const v = Object.assign({}, values);
    const f = splitName(v.father_name), m = splitName(v.mother_name), e = splitName(v.emergency_name), s = splitName(v.spouse_name);
    Object.assign(v, { father_first: f.first, father_last: f.last, mother_first: m.first, mother_last: m.last,
      emergency_first: e.first, emergency_last: e.last, spouse_first: s.first, spouse_last: s.last });
    const ph = splitPhone(v.phone), eph = splitPhone(v.emergency_phone), wph = splitPhone(v.employer_phone);
    Object.assign(v, { phone_cc: ph.cc, phone_num: ph.num, emergency_phone_cc: eph.cc, emergency_phone_num: eph.num,
      employer_phone_cc: wph.cc, employer_phone_num: wph.num });
    v.has_employer = ["employed", "self_employed", "student"].includes(v.occupation) ? "yes" : (v.occupation ? "no" : "");
    v.sex_word = v.sex === "m" ? "male" : v.sex === "f" ? "female" : "";
    v.passport_country = v.citizenship;
    v.home_line1 = String(v.home_address || "").split(/\n|,/)[0].trim();
    v.never = "no";
    // одно и то же на разных порталах лежит в разных ключах анкеты
    v.itinerary = v.itinerary || v.places_to_visit || "";
    v.refused_before = v.refused_before || v.q_refused || "";
    v.education_word = String(v.education || "").replace(/_/g, " ");
    v.relatives_text = v.ru_relatives_details || "";
    v.visited_before = v.visited_before || v.cn_visited_before || "";
    v.q_military = v.q_military || v.military_service || "";
    v.inviter = v.inviter || v.inviter_name || "";
    v.inviter_name = v.inviter_name || v.inviter || "";
    v.phone_type = "mobile";
    return v;
  }

  // ---------- правила: подпись поля → ключ значения ----------
  // ctx — раздел страницы (заголовок над полем); seq — если подписи повторяются (родители: сначала отец, потом мать)
  const R = (key, re, extra) => Object.assign({ key, re }, extra || {});
  const RULES = [
    // --- проверено по порталам 18.12.2026: visa.kdmid.ru / electronic-visa.kdmid.ru (EN и RU), indianvisaonline, COVA (Китай) ---
    R("nationality_by", /acquire.*nationality|nationality.*(by birth|naturali[sz]ation)/),
    R("previous_nationality", /previous nationality|prior nationality|прежнее гражданство/),
    R("ru_citizenship_details", /(when|reason).*(los[te]|renounc|terminat|give up|gave up)|(утрат|прекращ).*гражданств|причин.*гражданств/),
    R("emigration_details", /emigrat|эмигр/),
    R("inviter_name", /(institution|organi[sz]ation|company).*(to visit|you are going|host|inviting)|принимающ|приглашающ/),
    R("invitation_number", /(reference|confirmation|invitation) (no|number)|номер (приглашения|подтверждения|референс)/),
    R("insurance_policy", /insurance (company|policy)|policy (no|number)|страхов/),
    R("relatives_text", /relatives? (in|currently in) russia|родственник.*(росси|рф)/),
    R("children_details", /children under (16|sixteen)|дети (до|младше) 16/),
    R("entries", /number of entries|кратность|количество въездов/),
    R("inviter", /inviter|inviting (person|party|organi[sz]ation)|invited by/),
    R("who_pays", /who will pay|expenses (will be )?(covered|paid|borne)|кто оплачивает/),
    R("education_word", /educational qualification|highest (degree|education)|education|образовани/),
    R("itinerary", /itinerary|places? (likely )?to (be )?visit|places of visit|cities to visit|маршрут|пункты посещения/),
    R("emergency_first", /emergency.*(first|given)|notfall.*vorname/),
    R("emergency_last", /emergency.*(family|last|surname)|notfall.*nachname/),
    R("emergency_phone_cc", /emergency.*country code/),
    R("emergency_phone_num", /emergency.*(phone|telephone)/),
    R("emergency_email", /emergency.*e-?mail/),
    R("emergency_name", /emergency.*name|contact.*emergency/),
    R("us_contact", /point of contact|u\.?s\.? contact/),
    R("employer_name", /место работы|employer name|name of (the )?employer|company name|organi[sz]ation name|employer\/business/),
    R("employer_address", /адрес (места )?работы|employer address|address of (the )?employer|company address|office address/),
    R("employer_phone_num", /employer (tele)?phone|office phone/),
    R("job_title", /должность|job title|designation|position|occupation details|profession$/),
    R("father_last", /family name|surname|last name/, { ctx: /parent|father/, seq: ["father_last", "mother_last"] }),
    R("father_first", /first|given/, { ctx: /parent|father/, seq: ["father_first", "mother_first"] }),
    R("father_name", /father'?s? (full )?name|name of father|father name/),
    R("mother_name", /mother'?s? (full )?name|name of mother|mother name/),
    R("father_nationality", /father'?s? nationality/),
    R("mother_nationality", /mother'?s? nationality/),
    R("father_birth_place", /father'?s? place of birth/),
    R("mother_birth_place", /mother'?s? place of birth/),
    R("spouse_name", /spouse'?s? (full )?name|name of spouse/),
    R("spouse_nationality", /spouse'?s? nationality/),
    R("spouse_birth_place", /spouse'?s? place of birth/),
    R("father_birth_date", /father'?s? (date of birth|birth ?date)|дата рождения отца/),
    R("mother_birth_date", /mother'?s? (date of birth|birth ?date)|дата рождения матери/),
    R("spouse_birth_date", /spouse'?s? (date of birth|birth ?date)|дата рождения супруг/),
    R("last_name_latin", /^фамилия|^(family name|surname|last name|nachname)\b|^surname|applicant.*(family|surname)/),
    R("first_name_latin", /^имя|^(first \(?given\)? name|given name|first name|vorname)|given name/),
    R("birth_date", /дата рождения|date of birth|birth ?date|dob\b|geburtsdatum/),
    R("birth_place", /место рождения|(city|town|place) of birth|birth (city|place)|geburtsort/),
    R("birth_country", /country of birth|birth country|geburtsland/),
    R("passport_country", /issuing country|country of issue|issuing state/),
    R("citizenship", /гражданство|citizenship|nationality|staatsangeh/),
    R("voucher_number", /tourist voucher (number|no)|voucher number|nummer des vouchers|номер туристического ваучера/),
    R("passport_number", /номер паспорта|passport (no|number)|document number|reisepassnummer|passnummer/),
    R("passport_issue_date", /дата выдачи|(date of )?issu(e|ance)( date)?|ausstellungsdatum/),
    R("passport_expiry_date", /действителен до|срок действия|expir|valid until|date of expiry|gültig bis/),
    R("passport_authority", /issuing authority|place of issue|ausstellende/),
    R("national_id", /national id|personal id|identification number|identity card number/),
    R("email", /e-?mail/),
    R("phone_type", /telephone type|phone type/),
    R("phone_cc", /country code/),
    R("phone_num", /телефон|(tele)?phone|mobile|handy/),
    R("home_line1", /address line 1|street/),
    R("home_address", /^(home |residential |permanent |present )?address|^адрес (постоянного )?(проживания|места жительства)/),
    R("sex_word", /^sex$|gender|geschlecht/),
    R("religion", /religion/),
    R("visible_marks", /visible (identification )?mark|identification mark/),
    R("port_arrival", /port of arrival|arrival (port|airport)/),
    R("port_exit", /port of exit|exit (port|airport)/),
    R("entry_checkpoint", /entry (through )?(checkpoint|port|gate)|port of entry/),
    R("exit_checkpoint", /exit (through )?(checkpoint|port|gate)/),
    R("arrival_date", /дата въезда|(expected |intended )?(date of )?(arrival|entry)( date)?/),
    R("departure_date", /дата выезда|(date of )?(departure|exit)( date)?/),
    R("accommodation", /hotel|accommodation|address (in|while in)|stay address/),
    R("flight_number", /flight (no|number)/),
    R("ref_india", /reference.*india/),
    R("ref_home", /reference.*(home|country of residence)/),
    R("countries_visited", /countries visited/),
  ];
  // вопросы «Да/Нет» (радио или выпадающий список): текст вопроса → ключ ответа
  const QUESTIONS = [
    [/(russian|ussr|soviet).*citizen|гражданств.*(росси|ссср)/, "ru_citizenship_ever"],
    [/ever been a chinese citizen|chinese (citizen|nationality)/, "cn_former_citizen"],
    [/relatives? (in|currently in) russia|родственник/, "ru_relatives"],
    [/children under (16|sixteen)|дети/, "has_children"],
    [/visited (india|russia|china)|been to (india|russia|china)|previous(ly)? visit|были ли вы (в|раньше)|chinese visa before/, "visited_before"],
    [/overst|illegal(ly)? (stay|enter)|нарушал/, "q_overstay"],
    [/military|армии/, "q_military"],
    [/other names|aliases/, "other_names"],
    [/citizen or national of any other country|other citizenship|other nationalit/, "other_citizenship"],
    [/passport or national identity card for travel by any other country|other (valid )?passport/, "other_passports"],
    [/global entry|nexus|sentri/, "never"],
    [/current or previous employer/, "has_employer"],
    [/in transit/, "transit"],
    [/physical or mental disorder/, "q_health"],
    [/arrested or convicted for a crime|serious damage to property/, "q_crime"],
    [/illegal drugs/, "q_drugs"],
    [/terrorist activities|espionage|sabotage|genocide/, "q_terror"],
    [/fraud or misrepresented/, "q_fraud"],
    [/seeking employment|employed in the united states/, "q_work"],
    [/denied a u\.?s\.? visa|refused admission/, "q_refused"],
    [/longer than the admission period/, "q_overstay"],
    [/(cuba, )?iran, iraq, libya|north korea, somalia/, "q_countries"],
    [/refused|denied/, "refused_before"],
    [/saarc/, "saarc_visited"],
    [/arrested|prosecuted|convicted/, "q_arrested"],
    [/deported|refused entry/, "q_deported"],
    [/asylum/, "q_asylum"],
  ];

  // ---------- чтение страницы ----------
  function ownText(node) {
    let out = "";
    node.childNodes.forEach((n) => {
      if (n.nodeType === 3) out += n.nodeValue + " ";
      else if (n.nodeType === 1 && !/^(SELECT|OPTION|SCRIPT|STYLE|INPUT|TEXTAREA|BUTTON)$/.test(n.tagName)) out += ownText(n) + " ";
    });
    return out;
  }
  function labelOf(el) {
    const parts = [];
    if (el.getAttribute("aria-label")) parts.push(el.getAttribute("aria-label"));
    const lb = el.getAttribute("aria-labelledby");
    if (lb) lb.split(/\s+/).forEach((id) => { const x = document.getElementById(id); if (x) parts.push(x.textContent); });
    if (el.id) document.querySelectorAll('label[for="' + CSS.escape(el.id) + '"]').forEach((l) => parts.push(ownText(l)));
    const wrap = el.closest("label"); if (wrap) parts.push(ownText(wrap));
    if (el.placeholder) parts.push(el.placeholder);
    return norm(parts.join(" "));
  }
  function groupText(el) {
    let p = el.parentElement;
    for (let i = 0; i < 4 && p; i++, p = p.parentElement) {
      const t = norm(ownText(p));
      if (t.length > 2 && t.length < 260) return t;
    }
    return "";
  }
  function sectionOf(el) {
    // ближайший заголовок/legend выше поля
    const fs = el.closest("fieldset"); if (fs && fs.querySelector("legend")) return norm(fs.querySelector("legend").textContent);
    const all = Array.from(document.querySelectorAll("h1,h2,h3,h4,h5,legend,.section-title,.panel-title,.card-header"));
    let best = "";
    for (const h of all) if (h.compareDocumentPosition(el) & Node.DOCUMENT_POSITION_FOLLOWING) best = h.textContent; else break;
    return norm(best);
  }
  function visible(el) { return !!(el.offsetWidth || el.offsetHeight || el.getClientRects().length) && !el.disabled && !el.readOnly; }

  // ---------- запись значения так, чтобы увидели Angular/React ----------
  function setNative(el, value) {
    const proto = el.tagName === "TEXTAREA" ? HTMLTextAreaElement.prototype : el.tagName === "SELECT" ? HTMLSelectElement.prototype : HTMLInputElement.prototype;
    const setter = Object.getOwnPropertyDescriptor(proto, "value").set;
    el.focus();
    // пока открыто окно расширения, страница не в фокусе и настоящего события focus нет, а порталы с подсказкой
    // внутри поля (visa.kdmid.ru) без него считают поле пустым и на blur стирают вписанное
    el.dispatchEvent(new FocusEvent("focus")); el.dispatchEvent(new FocusEvent("focusin", { bubbles: true }));
    setter.call(el, value);
    ["input", "change", "blur"].forEach((t) => el.dispatchEvent(new Event(t, { bubbles: true })));
  }
  function mark(el, ok) { el.style.outline = ok ? "2px solid #22a06b" : "2px solid #f5b300"; el.style.outlineOffset = "1px"; el.dataset.vcFilled = ok ? "1" : "0"; }

  function fmtDate(iso, el) {
    const m = String(iso).match(/^(\d{4})-(\d{2})-(\d{2})$/); if (!m) return iso;
    const ph = norm(el.placeholder || (el.getAttribute && el.getAttribute("data-format")) || "");
    if (el.type === "date") return iso;
    if (/mm\/dd/.test(ph)) return m[2] + "/" + m[3] + "/" + m[1];
    if (/dd\.mm/.test(ph)) return m[3] + "." + m[2] + "." + m[1];
    if (/yyyy-mm/.test(ph)) return iso;
    if (/mon|mmm/.test(ph)) return m[3] + "-" + MONTHS[+m[2] - 1].toUpperCase() + "-" + m[1];
    return m[3] + "/" + m[2] + "/" + m[1];
  }
  function selectKind(sel) {
    const opts = Array.from(sel.options).map((o) => norm(o.text)).filter(Boolean);
    if (opts.filter((t) => /^(19|20)\d\d$/.test(t)).length > 10) return "year";
    if (opts.filter((t) => MONTHS.some((m, i) => monthIs(t, i))).length >= 12) return "month";
    const nums = opts.filter((t) => /^\d{1,2}$/.test(t)).map(Number);
    if (nums.length >= 28 && Math.max(...nums) >= 28) return "day";
    if (nums.length >= 12 && Math.max(...nums) === 12) return "month";
    return "";
  }
  function pickOption(sel, wanted) {
    const w = norm(wanted); if (!w) return false;
    const opts = Array.from(sel.options).filter((o) => o.value !== "" && !o.disabled);
    const cands = [w];
    const ck = countryKey(wanted); if (ck) cands.unshift(ck.toLowerCase(), ...COUNTRIES[ck]);
    const ru = countryRu(wanted); if (ru) cands.push(norm(ru));
    for (const c of cands) {
      const o = opts.find((o) => norm(o.text) === c || norm(o.value) === c);
      if (o) { setNative(sel, o.value); return true; }
    }
    const o = opts.find((o) => norm(o.text).startsWith(cands[0]) || (cands[0].length > 3 && norm(o.text).includes(cands[0])));
    if (o) { setNative(sel, o.value); return true; }
    return false;
  }
  function yesNo(v) { return v === "yes" ? /^(yes|ja|да|y|true)$/ : v === "no" ? /^(no|nein|нет|n|false)$/ : null; }

  // ---------- заполнение ----------
  // ---------- indianvisaonline.gov.in, e-виза: окно на входе и первая страница (сверено 23.12.2026) ----------
  // Следующие страницы портала пока заполняет общее распознавание по подписям.
  const IN_PORTS = { bangalore: "bengaluru", bombay: "mumbai", calcutta: "kolkata", madras: "chennai", kochi: "cochin", kozhikode: "calicut",
    thiruvananthapuram: "trivandrum", vizag: "visakhapatnam", visakhapatnam: "vishakhapatnam", mangaluru: "mangalore", "new delhi": "delhi" };
  const IN_PURPOSE = { "in-e-tourist-30": "251", "in-e-tourist-1y": "21" }; // деловых целей больше десяти: выбирает сотрудник
  const inEl = (id) => document.getElementById(id);
  function inPort(sel, wanted) {
    let w = norm(wanted).replace(/\b(international|intl|airport|flughafen|seaport|landport|port of)\b/g, " ").replace(/[^a-z ]/g, " ").replace(/\s+/g, " ").trim();
    if (!w) return null;
    Object.entries(IN_PORTS).forEach(([from, to]) => { if (w === from) w = to; });
    const type = /seaport|(^|[^g])hafen/.test(norm(wanted)) ? "seaport" : /landport/.test(norm(wanted)) ? "landport" : "airport";
    const hits = Array.from(sel.options).filter((o) => o.value && norm(o.text).startsWith(w + " " + type));
    return hits.length === 1 ? hits[0].value : null; // Goa: два аэропорта, решает человек
  }
  async function inFill(payload) {
    const v = derive(payload.values || {}), over = !!payload.overwrite;
    let filled = 0, unknown = 0;
    const done = (el, ok) => { mark(el, ok); ok ? filled++ : unknown++; };
    const put = (id, value) => {
      const el = inEl(id); if (!el || !el.offsetWidth || (el.value.trim() && !over)) return;
      if (value) setNative(el, value);
      done(el, !!value && !!el.value.trim());
    };
    const pick = (id, fn) => { const el = inEl(id); if (!el || !el.offsetWidth || (el.value && !over)) return; done(el, !!fn(el)); };
    const gate = inEl("gate_passport");
    if (gate && gate.offsetWidth) {
      // вопросы о здоровье и поездках в этом окне отвечает человек
      pick("gate_nationality", (el) => pickOption(el, v.citizenship));
      put("gate_name", [v.first_name_latin, v.last_name_latin].filter(Boolean).join(" "));
      put("gate_passport", String(v.passport_number || "").replace(/\s/g, ""));
    } else {
      pick("nationality_id", (el) => pickOption(el, v.citizenship));
      pick("ppt_type_id", (el) => { setNative(el, "1"); return el.value === "1"; });
      pick("missioncode_id", (el) => { const p = inPort(el, v.port_arrival); if (p) setNative(el, p); return p; });
      put("dob_id", v.birth_date && fmtDate(v.birth_date, { type: "text" }));
      put("email_id", v.email); put("email_re_id", v.email);
      // список целей появляется после выбора гражданства; сам select скрыт, видно оформление Chosen
      const purpose = inEl("visaPurposeDropdown"), want = IN_PURPOSE[payload.serviceKey];
      if (purpose) {
        for (let i = 0; i < 20 && purpose.options.length < 2; i++) await sleep(200);
        const box = purpose.nextElementSibling && /chosen/.test(purpose.nextElementSibling.className) ? purpose.nextElementSibling : purpose;
        if (!purpose.value || over) {
          if (want && Array.from(purpose.options).some((o) => o.value === want)) {
            setNative(purpose, want); purpose.dispatchEvent(new Event("chosen:updated", { bubbles: true }));
          }
          const ok = !!want && purpose.value === want;
          box.style.outline = ok ? "2px solid #22a06b" : "2px solid #f5b300"; ok ? filled++ : unknown++;
        }
      }
      put("jouryney_id", v.arrival_date && fmtDate(v.arrival_date, { type: "text" })); // поле только для чтения, дату ставит календарь
    }
    panel(payload, v, filled, unknown);
    return { filled, unknown, captcha: !!inEl("captcha") && !!inEl("captcha").offsetWidth };
  }

  // ---------- evisa.gov.vn, e-виза Вьетнама: вся анкета на одной странице, поля Ant Design (сверено 23.12.2026) ----------
  const plain = (s) => norm(String(s || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/đ/gi, "d"));
  function countryEn(v) {
    const en = new Intl.DisplayNames(["en"], { type: "region", fallback: "none" }), A = "ABCDEFGHIJKLMNOPQRSTUVWXYZ", n = norm(v);
    const langs = ["en", "de", "ru"].map((l) => new Intl.DisplayNames([l], { type: "region", fallback: "none" }));
    for (const a of A) for (const b of A) if (langs.some((l) => norm(l.of(a + b)) === n)) return en.of(a + b);
    const k = countryKey(v); return k ? k.toLowerCase() : String(v || "");
  }
  const antBox = (el) => el.closest(".ant-select") || el.closest(".ant-picker") || el;
  function antText(el, value) {
    const set = Object.getOwnPropertyDescriptor(el.tagName === "TEXTAREA" ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype, "value").set;
    set.call(el, value); ["input", "change"].forEach((t) => el.dispatchEvent(new Event(t, { bubbles: true })));
  }
  // список Ant: открыть, набрать часть названия, выбрать единственный подходящий пункт
  async function antPick(el, query, test) {
    const shown = () => { const x = antBox(el).querySelector(".ant-select-selection-item"); return x ? x.textContent.trim() : ""; };
    const down = () => antBox(el).querySelector(".ant-select-selector").dispatchEvent(new MouseEvent("mousedown", { bubbles: true }));
    down(); await sleep(200); if (query && !el.readOnly) antText(el, query);
    let hit = null;
    for (let i = 0; i < 25 && !hit; i++) {
      await sleep(200);
      const list = document.getElementById(el.id + "_list"), dd = list && list.closest(".ant-select-dropdown");
      const hits = dd ? Array.from(dd.querySelectorAll(".ant-select-item-option")).filter((o) => test(plain(o.textContent))) : [];
      if (hits.length === 1 || (hits.length && i > 6)) hit = hits.length === 1 ? hits[0] : "many";
    }
    if (!hit || hit === "many") { if (query && !el.readOnly) antText(el, ""); el.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", keyCode: 27, which: 27, bubbles: true })); el.blur(); return false; }
    hit.click(); await sleep(250); return test(plain(shown()));
  }
  async function antDate(el, iso) {
    const m = String(iso || "").match(/^(\d{4})-(\d{2})-(\d{2})$/); if (!m) return false;
    const want = m[3] + "/" + m[2] + "/" + m[1];
    el.dispatchEvent(new MouseEvent("mousedown", { bubbles: true })); el.focus(); el.dispatchEvent(new FocusEvent("focusin", { bubbles: true }));
    antText(el, want); await sleep(120);
    el.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", keyCode: 13, which: 13, bubbles: true })); await sleep(120);
    el.dispatchEvent(new FocusEvent("focusout", { bubbles: true })); el.blur(); await sleep(200);
    return el.value === want;
  }
  const VN_GATES = { hanoi: "noi bai", "ha noi": "noi bai", saigon: "tan son nhat", "sai gon": "tan son nhat", "ho chi minh": "tan son nhat", "ho chi minh city": "tan son nhat",
    hcmc: "tan son nhat", "nha trang": "cam ranh", hue: "phu bai", "da lat": "lien khuong", dalat: "lien khuong", danang: "da nang", "hai phong": "cat bi", haiphong: "cat bi" };
  const VN_QUESTIONS = [
    [/used any other passports to enter/, "vn_other_passports_used"], [/multiple nationalities/, "other_citizenship"], [/violation of the vietnamese/, "vn_law_violation"],
    [/any other valid passports/, "other_passports"], [/plans to contact/, ""], [/been to viet ?nam in the last/, "vn_visited_last_year"], [/relatives who currently reside/, "vn_relatives"],
  ];
  async function vnFill(payload) {
    const v = derive(payload.values || {}), over = !!payload.overwrite;
    let filled = 0, unknown = 0;
    const el = (id) => document.getElementById("basic_" + id);
    const done = (e, ok) => { mark(antBox(e), ok); ok ? filled++ : unknown++; };
    const has = (e) => !!(e.value.trim() || antBox(e).querySelector(".ant-select-selection-item"));
    const text = (id, value, check) => { const e = el(id); if (!e || e.disabled || (has(e) && !over)) return; if (value) { e.focus(); antText(e, translit(value)); e.dispatchEvent(new FocusEvent("focusout", { bubbles: true })); e.blur(); } done(e, !!value && !!e.value.trim() && !check); };
    const pick = async (id, query, test) => { const e = el(id); if (!e || e.disabled || (has(e) && !over)) return; done(e, test ? await antPick(e, query, test) : false); };
    const date = async (id, iso, check) => { const e = el(id); if (!e || e.disabled || (has(e) && !over)) return; done(e, await antDate(e, iso) && !check); };
    const is = (x) => (t) => t === x;

    text("ttcnHo", v.last_name_latin); text("ttcnDemVaTen", v.first_name_latin);
    await date("ttcnNgayThangNamSinhStr", v.birth_date);
    await pick("ttcnGioiTinh", "", v.sex_word && is(v.sex_word));
    const nat = countryEn(v.citizenship); await pick("ttcnMaQt", nat, nat && is(plain(nat)));
    if (v.national_id) text("ttcnCccd", v.national_id);
    text("ttcnEmail", v.email); text("ttcnConfirmEmail", v.email); text("ttcnTonGiao", v.religion); text("ttcnNoiSinh", [v.birth_place, v.birth_country && countryEn(v.birth_country)].filter(Boolean).join(", "));

    // вопросы «Да/Нет»: портал заранее ставит «No», поэтому ответ берём только из дела
    const groups = Array.from(document.querySelectorAll(".ant-radio-group"));
    for (const g of groups) {
      let p = g; while (p.parentElement && plain(ownText(p)).length < plain(ownText(g)).length + 8) p = p.parentElement;
      const q = plain(ownText(p)), hit = VN_QUESTIONS.find(([re]) => re.test(q));
      if (g.id === "basic_nddnTtDeNghi") {
        const want = payload.serviceKey === "vn-evisa-multi" ? "1" : payload.serviceKey === "vn-evisa-single" ? "0" : "", r = Array.from(g.querySelectorAll("input")).find((x) => x.value === want);
        if (r && !r.checked) r.click(); mark(g, !!r); r ? filled++ : unknown++; continue;
      }
      if (!hit) continue; // «дата рождения полностью» остаётся как есть
      const a = v[hit[1]], r = a && Array.from(g.querySelectorAll("input")).find((x) => x.value === (a === "yes" ? "1" : "0"));
      if (r && !r.checked) { r.click(); await sleep(300); }
      mark(g, !!r); r ? filled++ : unknown++;
    }
    await date("nddnTtdtTuNgayStr", v.arrival_date); await date("nddnTtdtDenNgayStr", v.departure_date, payload.serviceKey === "vn-evisa-multi");

    text("hcSo", String(v.passport_number || "").replace(/\s/g, "")); text("hcNoiCap", v.passport_authority); await pick("hcLoai", "", (t) => t.startsWith("ordinary"));
    await date("hcNgayCapStr", v.passport_issue_date); await date("hcGiaTriDenStr", v.passport_expiry_date);
    text("ttllDcThuongTru", v.home_address); text("ttllDcLienHe", v.home_address); text("ttllSdt", v.phone);
    text("ttllLlHoTen", v.emergency_name); text("ttllLlNoiOHienTai", v.emergency_address); text("ttllLlSdt", v.emergency_phone); text("ttllLlQuanHe", v.emergency_relation);
    const job = { employed: "employee", self_employed: "businessman", student: "student", retired: "retired", homemaker: "others", unemployed: "unemployed" }[v.occupation];
    await pick("nnNgheNghiep", "", job && is(job));
    if (v.has_employer === "yes") { text("nnNgheNghiepHienTai", v.job_title); text("nnTenCtyCq", v.employer_name); text("nnChucVu", v.job_title); text("nnDiaChi", v.employer_address); text("nnSdt", v.employer_phone); }

    const purpose = { tourism: "tourist", visiting_relatives: "visiting relatives", business: "business", other: "other" }[v.vn_purpose];
    await pick("ttcdMucDich", "", purpose && is(purpose)); await date("ttcdThoiGianNcStr", v.arrival_date);
    const days = (Date.parse(v.departure_date) - Date.parse(v.arrival_date)) / 864e5 + 1;
    text("ttcdSoNgayTamTru", days > 0 ? String(days) : ""); text("ttcdDcTamTru", v.accommodation);
    // провинция: только если она прямо названа в адресе; район всегда выбирает сотрудник
    const words = String(v.accommodation || "").split(/[,;\n]+/).map(plain).filter(Boolean).reverse();
    const prov = words.map((w) => w.replace(/\b(city|province|tp)\b/g, "").trim()).map((w) => ({ hanoi: "ha noi", saigon: "ho chi minh", danang: "da nang" }[w] || w)).find((w) => w && !/^(viet ?nam|\d+)$/.test(w));
    await pick("ttcdTinhTp", prov, prov && ((t) => t.replace(/\b(city|province)\b/g, "").trim() === prov));
    await pick("ttcdPhuongXa", "", null);
    for (const [id, val] of [["ttcdNcCuaKhau", v.entry_checkpoint], ["ttcdXcCuaKhau", v.exit_checkpoint]]) {
      const sea = /seaport|\bport\b|hafen$/.test(norm(val)) && !/airport|flughafen/.test(norm(val));
      let q = plain(val).replace(/\b(international|int|airport|flughafen|seaport|port|landport)\b/g, " ").replace(/\s+/g, " ").trim(); q = VN_GATES[q] || q;
      await pick(id, q, q && ((t) => t.includes(q) && (sea ? /port/.test(t) && !/airport/.test(t) : /airport/.test(t))));
    }
    if (v.trip_budget_usd) text("kpbhDuTinh", v.trip_budget_usd);
    await pick("kpbhMuaBaoHiem", "", v.has_insurance && is(v.has_insurance)); await pick("kpbhNguoiDamBao", "", v.expenses_by && is(v.expenses_by === "self" ? "personal" : "company"));

    await sleep(200);
    if (el("kpbhGhiCuThe") && v.has_insurance === "yes") text("kpbhGhiCuThe", v.insurance_policy);
    if (el("kpbhHinhThuc")) await pick("kpbhHinhThuc", "", null); // способ оплаты поездки в деле не спрашиваем
    // портал сам ставит «Agree to create account by email»: решает сотрудник, галочку не трогаем
    document.querySelectorAll(".ant-checkbox-wrapper").forEach((c) => { if (/create account/.test(plain(c.textContent))) { mark(c, false); unknown++; } });
    // таблицы, открытые ответом «Да»: в деле это свободный текст, строки вписывает сотрудник
    document.querySelectorAll('input[id^="basic_"]').forEach((e) => { if (/^basic_[A-Za-z]+_\d+_/.test(e.id) && !has(e)) done(e, false); });
    panel(payload, v, filled, unknown);
    return { filled, unknown, captcha: hasCaptcha() };
  }

  // ---------- etakenya.go.ke: страна проживания выбирается из списка ссылок (сверено 23.12.2026) ----------
  // Дальше портал требует скан паспорта, следующие страницы пока заполняет общее распознавание.
  async function keFill(payload) {
    const v = derive(payload.values || {}), last = String(v.home_address || "").split(/[,\n]/).pop().trim();
    const country = countryRu(last) ? countryEn(last) : "";
    const links = Array.from(document.querySelectorAll('a[phx-click="select_residence_country"]'));
    const a = country && links.find((x) => plain(x.textContent.replace(/[^\p{L}\s]/gu, "")) === plain(country));
    if (a) { a.click(); await sleep(800); }
    const box = document.querySelector('input[type=search][name=search]'); if (box) mark(box, !!a);
    panel(payload, v, a ? 1 : 0, a ? 0 : 1);
    return { filled: a ? 1 : 0, unknown: a ? 0 : 1, captcha: hasCaptcha() };
  }

  // Порталы, где страницы сменяются без перезагрузки: после «Далее», которое нажал человек, следующая заполняется сама.
  let stepTimer = null;
  function follow(stepOf, fill, payload) {
    const own = document.documentElement.dataset.vcOwner = String(Date.now());
    let last = "", busy = false;
    const run = async (p) => { busy = true; last = stepOf(); try { return await fill(p); } finally { busy = false; } };
    clearInterval(stepTimer);
    stepTimer = setInterval(() => {
      if (document.documentElement.dataset.vcOwner !== own) { clearInterval(stepTimer); return; }
      const s = stepOf(); if (!busy && s && s !== last) run(Object.assign({}, payload, { overwrite: false }));
    }, 700);
    return run(payload);
  }

  // ---------- e-visa.gov.uz, e-виза Узбекистана (сверено 25.12.2026) ----------
  const uzStep = () => inEl("infoCitizenship") ? "country" : inEl("applicantSurname") ? "person" : document.querySelectorAll("ngb-datepicker").length === 2 ? "dates" : "";
  // календарь портала: ввод даты с клавиатуры он не принимает
  async function uzCal(dp, iso) {
    const m = String(iso || "").match(/^(\d{4})-(\d{2})-(\d{2})$/); if (!m || !dp) return false;
    const y = +m[1], mo = +m[2], sel = dp.querySelectorAll("select");
    if (sel.length === 2) {
      for (const [s, val] of [[sel[1], y], [sel[0], mo]]) {
        if (!Array.from(s.options).some((o) => o.value === String(val))) return false;
        s.value = String(val); s.dispatchEvent(new Event("change", { bubbles: true })); await sleep(150);
      }
    } else {
      for (let i = 0; ; i++) {
        const h = norm((dp.querySelector(".ngb-dp-month-name") || {}).textContent), hy = +(h.match(/\d{4}/) || [0])[0];
        const hm = MONTHS.findIndex((_, k) => monthIs(h, k)) + 1;
        if (!hy || !hm || i > 24) return false;
        const diff = (y - hy) * 12 + mo - hm; if (!diff) break;
        const b = dp.querySelectorAll(".ngb-dp-arrow-btn")[diff > 0 ? 1 : 0]; if (!b || b.disabled) return false;
        b.click(); await sleep(150);
      }
    }
    const day = Array.from(dp.querySelectorAll(".ngb-dp-day:not(.disabled):not(.hidden)")).find((d) => d.textContent.trim() === String(+m[3]));
    if (!day) return false;
    day.click(); await sleep(250); return true;
  }
  async function uzFill(payload) {
    const v = derive(payload.values || {}), over = !!payload.overwrite, step = uzStep();
    let filled = 0, unknown = 0;
    const done = (el, ok) => { mark(el, ok); ok ? filled++ : unknown++; };
    const text = (id, value) => { const e = inEl(id); if (!e || (e.value.trim() && !over)) return; if (value) setNative(e, translit(value)); done(e, !!value && !!e.value.trim()); };
    const pick = async (id, fn) => {
      const e = inEl(id); if (!e || (e.selectedIndex > 0 && !over)) return;
      for (let i = 0; i < 20 && e.options.length < 2; i++) await sleep(200); // списки подгружаются по очереди
      done(e, !!fn(e));
    };
    const value = (x) => (e) => { if (!x || !Array.from(e.options).some((o) => o.value === x)) return false; setNative(e, x); return e.value === x; };
    const country = (x) => (e) => { const n = plain(countryEn(x)); const o = x && (Array.from(e.options).find((o) => plain(o.text) === n)); if (o) { setNative(e, o.value); return true; } return !!x && pickOption(e, x); };
    if (step === "country") {
      await pick("infoCitizenship", country(v.citizenship)); await sleep(500);
      await pick("applicantDocType", value("1")); await sleep(500);
      await pick("visaType", value({ single: "1", double: "2", multiple: "3" }[v.entries])); await sleep(500);
      const p = plain(v.visa_purpose || v.purpose);
      const t = inEl("visaType");
      if (t && t.selectedIndex > 0) await pick("applicantPurposeVisit", value(/tour|турист|отдых|urlaub/.test(p) ? "1" : /business|geschaft|делов/.test(p) ? "2" : ""));
    } else if (step === "dates") {
      const dps = document.querySelectorAll("ngb-datepicker");
      done(dps[0], await uzCal(dps[0], v.arrival_date)); done(dps[1], await uzCal(dps[1], v.departure_date));
    } else if (step === "person") {
      text("applicantSurname", v.last_name_latin); text("applicantName", v.first_name_latin);
      // прежние фамилии в деле одним текстом: что из них фамилия, а что имя, решает сотрудник
      const prev = inEl("applicantSurnameChanged"); if (prev && v.other_names === "yes") done(prev.closest("label") || prev.parentElement, false);
      const cit = inEl("applicantCitizenshipChanged"); if (cit && v.other_citizenship === "yes") done(cit.closest("label") || cit.parentElement, false);
      const sex = inEl(v.sex === "m" ? "applicantMale" : "applicantFemale"); if (sex && v.sex) { if (!sex.checked) sex.click(); done(sex.parentElement, sex.checked); }
      text("applicantBirthday", v.birth_date && v.birth_date.split("-").reverse().join(".")); text("applicantBirthPlace", [v.birth_place, v.birth_country && countryEn(v.birth_country)].filter(Boolean).join(", "));
      text("applicantDocSeriesNumber", String(v.passport_number || "").replace(/\s/g, ""));
      for (const [name, iso] of [["dpIssueDate", v.passport_issue_date], ["dpExpiredDate", v.passport_expiry_date]]) {
        const e = document.querySelector('[name="' + name + '"]'); if (!e || (e.value && !over)) continue;
        const b = e.parentElement.querySelector("button"); if (!document.querySelector("ngb-datepicker") && b) { b.click(); await sleep(300); }
        await uzCal(document.querySelector("ngb-datepicker"), iso);
        done(e, !!e.value && !!iso && e.value.replace(/\D/g, "") === iso.split("-").reverse().join(""));
        if (document.querySelector("ngb-datepicker") && b) { b.click(); await sleep(200); }
      }
      text("applicantPermanentResidence", v.home_address); text("applicantWorkPosition", [v.employer_name, v.job_title].filter(Boolean).join(", "));
      text("applicantPhoneNumber", v.phone); text("applicantPreliminaryPlaceResidence", v.accommodation);
    }
    panel(payload, v, filled, unknown);
    return { filled, unknown, captcha: hasCaptcha() };
  }

  // ---------- nzeta.immigration.govt.nz, NZeTA (сверено 25.12.2026): паспорт и данные человека, дальше фото и декларация ----------
  const nzLabel = (el) => { let p = el; for (let i = 0; i < 7 && p; i++) { p = p.parentElement; const l = p && p.querySelector("label,.label,legend"); if (l && l.textContent.trim()) return plain(l.textContent); } return ""; };
  async function nzPick(el, names) {
    const want = names.map(plain).filter(Boolean); if (!want.length) return false;
    (el.querySelector(".mat-mdc-select-trigger") || el).click();
    let hit = null;
    for (let i = 0; i < 15 && !hit; i++) { await sleep(150); const os = Array.from(document.querySelectorAll("mat-option")); hit = want.map((w) => os.find((o) => plain(o.textContent) === w)).find(Boolean); if (os.length > 1 && i > 3) break; }
    if (hit) hit.click(); else { const back = document.querySelector(".cdk-overlay-backdrop"); if (back) back.click(); }
    await sleep(400); return !!hit;
  }
  async function nzFill(payload) {
    const v = derive(payload.values || {}), over = !!payload.overwrite;
    let filled = 0, unknown = 0;
    const done = (el, ok) => { mark(el, ok); ok ? filled++ : unknown++; };
    const find = (tag, re) => Array.from(document.querySelectorAll(tag)).find((e) => e.offsetWidth && re.test(nzLabel(e)));
    const names = (c) => { const k = countryKey(c); return c ? [countryEn(c), k].concat(k ? COUNTRIES[k].filter((x) => x.length > 3) : []) : []; };
    const chosen = (e) => !!e.querySelector(".mat-mdc-select-value-text");
    const text = (re, value, check) => { const e = Array.from(document.querySelectorAll("input")).find((x) => /^(text|email)$/.test(x.type) && x.offsetWidth && re.test(nzLabel(x))); if (!e || (e.value.trim() && !over)) return; if (value) setNative(e, translit(value)); done(e, !!value && !!e.value.trim() && !check); };
    const country = async (re, c) => { const e = find("mat-select", re); if (!e || (chosen(e) && !over)) return; done(e, await nzPick(e, names(c))); };
    const date = async (re, iso) => {
      const m = String(iso || "").match(/^(\d{4})-(\d{2})-(\d{2})$/), box = Array.from(document.querySelectorAll("inz-date-picker")).find((b) => b.offsetWidth && re.test(plain(b.textContent)));
      const all = box ? Array.from(box.querySelectorAll("mat-select")) : [];
      if (all.length < 3 || (all.every(chosen) && !over)) return;
      const full = m && new Date(iso + "T00:00:00Z").toLocaleString("en", { month: "long", timeZone: "UTC" });
      const parts = m ? [m[3], full, m[1]] : ["", "", ""];
      for (let i = 0; i < 3; i++) done(all[i], await nzPick(all[i], [parts[i]]));
    };
    const radio = (re, word) => {
      const g = find("mat-radio-group", re); if (!g || (g.querySelector("input:checked") && !over)) return;
      const b = word && Array.from(g.querySelectorAll("mat-radio-button")).find((x) => plain(x.textContent) === word), r = b && b.querySelector("input");
      if (r && !r.checked) r.click(); done(g, !!r && r.checked);
    };
    await country(/^nationality/, v.citizenship); await sleep(1200); // страну выдачи паспорта портал ставит сам
    text(/enter your passport number/, String(v.passport_number || "").replace(/\s/g, "").toUpperCase());
    await date(/expiry date/, v.passport_expiry_date); await sleep(1200);
    text(/^enter your family/, v.last_name_latin); text(/^enter your given/, v.first_name_latin);
    radio(/known by a different name/, v.other_names); await sleep(400);
    // прежние имена в деле одним текстом: на фамилию и имя делит сотрудник
    if (v.other_names === "yes") { text(/^other family/, ""); text(/^other given/, ""); }
    radio(/gender/, v.sex_word); await date(/date of birth/, v.birth_date);
    text(/^enter your place of birth/, v.birth_place); await country(/country or territory of birth/, v.birth_country);
    if (v.national_id) text(/national identity/, v.national_id);
    text(/^enter a valid email/, v.email); text(/^confirm email/, v.email);
    panel(payload, v, filled, unknown);
    return { filled, unknown, captcha: hasCaptcha() };
  }

  window.__vcFill = function (payload) {
    if (location.hostname === "e-visa.gov.uz" && uzStep()) return follow(uzStep, uzFill, payload);
    if (location.hostname === "nzeta.immigration.govt.nz" && document.querySelector("mat-select")) return nzFill(payload);
    if (/(^|\.)etakenya\.go\.ke$/.test(location.hostname) && document.querySelector('a[phx-click="select_residence_country"]')) return keFill(payload);
    if (location.hostname === "evisa.gov.vn" && document.getElementById("basic_ttcnHo")) return vnFill(payload);
    if (location.hostname === "visa.kdmid.ru" && kdStep()) return kdStart(payload);
    if (/(^|\.)indianvisaonline\.gov\.in$/.test(location.hostname) && inEl("nationality_id") && inEl("missioncode_id")) return inFill(payload);
    const v = derive(payload.values || {});
    const over = !!payload.overwrite;
    const seqUsed = {};
    let filled = 0, unknown = 0;
    const usedKeys = new Set();

    // 1) вопросы Да/Нет на радио-кнопках
    const groups = {};
    document.querySelectorAll('input[type=radio]').forEach((r) => { if (r.name && visible(r)) (groups[r.name] = groups[r.name] || []).push(r); });
    Object.values(groups).forEach((radios) => {
      const box = radios[0].closest("fieldset") || radios[0].parentElement.parentElement.parentElement;
      const q = norm(ownText(box) + " " + (box.querySelector("legend") ? box.querySelector("legend").textContent : ""));
      const hit = QUESTIONS.find(([re]) => re.test(q));
      const sexGroup = /sex|gender/.test(q);
      const key = hit ? hit[1] : sexGroup ? "sex_word" : null;
      if (!key || v[key] === undefined || v[key] === "") return;
      if (!over && radios.some((r) => r.checked)) return;
      const re = key === "sex_word" ? new RegExp("^" + v.sex_word) : yesNo(v[key]);
      const target = re && radios.find((r) => re.test(norm(labelOf(r) || r.value)));
      if (target) { target.click(); mark(target, true); filled++; usedKeys.add(key); }
    });

    // 2) поля ввода и списки
    const controls = Array.from(document.querySelectorAll("input, select, textarea")).filter((el) =>
      visible(el) && !/^(hidden|submit|button|reset|image|file|radio|checkbox|password)$/.test(el.type) && !el.dataset.vcSkip);
    for (const el of controls) {
      if (!over && el.value.trim() && el.tagName !== "SELECT") continue;
      if (!over && el.tagName === "SELECT" && el.selectedIndex > 0) continue;
      if (/captcha/i.test((el.name || "") + (el.id || ""))) continue;
      const own = labelOf(el), grp = groupText(el), ctx = sectionOf(el);
      let rule = null;
      for (const text of [own, grp]) {
        if (!text) continue;
        rule = RULES.find((r) => r.re.test(text) && (!r.ctx || r.ctx.test(ctx) || r.ctx.test(text)));
        if (rule) break;
      }
      // вопрос Да/Нет в выпадающем списке
      if (!rule && el.tagName === "SELECT") {
        const q = QUESTIONS.find(([re]) => re.test(own + " " + grp));
        if (q && v[q[1]]) { const ok = (v[q[1]] === "yes" ? ["yes", "ja", "да"] : ["no", "nein", "нет"]).some((w) => pickOption(el, w)); mark(el, ok); ok ? filled++ : unknown++; continue; }
      }
      if (!rule) { if (el.required || el.getAttribute("aria-required") === "true") { mark(el, false); unknown++; } continue; }
      let key = rule.key;
      if (rule.seq) { const n = seqUsed[rule.re] || 0; key = rule.seq[Math.min(n, rule.seq.length - 1)]; seqUsed[rule.re] = n + 1; }
      const value = v[key];
      if (value === undefined || value === "") continue;
      let ok = false;
      if (/^\d{4}-\d{2}-\d{2}$/.test(value)) {
        if (el.tagName === "SELECT") {
          const kind = selectKind(el), [y, m, d] = value.split("-");
          const want = kind === "year" ? y : kind === "month" ? null : kind === "day" ? String(+d) : value;
          if (kind === "month") {
            const o = Array.from(el.options).find((o) => monthIs(norm(o.text), +m - 1)) || Array.from(el.options).find((o) => +o.value === +m || norm(o.text) === String(+m) || norm(o.text) === m);
            if (o) { setNative(el, o.value); ok = true; }
          } else ok = pickOption(el, want) || pickOption(el, d);
        } else if (el.maxLength === 2 || el.maxLength === 4) {
          // дата разбита на отдельные поля: день / месяц / год
          const [y, m, d] = value.split("-"), id = norm(el.id + " " + el.name + " " + (el.placeholder || ""));
          setNative(el, el.maxLength === 4 ? y : /month|monat|mm/.test(id) ? m : d); ok = true;
        } else { setNative(el, fmtDate(value, el)); ok = true; }
      } else if (el.tagName === "SELECT") {
        ok = pickOption(el, value) || pickOption(el, (payload.fields || []).find((f) => f.key === key)?.display || "");
      } else {
        const max = el.maxLength > 0 ? el.maxLength : 10000;
        setNative(el, String(value).replace(/\s*\n\s*/g, el.tagName === "TEXTAREA" ? "\n" : ", ").slice(0, max)); ok = true;
      }
      mark(el, ok); if (ok) { filled++; usedKeys.add(key); } else unknown++;
    }
    panel(payload, v, filled, unknown);
    return { filled, unknown, captcha: hasCaptcha() };
  };

  // ---------- visa.kdmid.ru: анкета на обычную визу РФ, 6 страниц ----------
  // Поля проверены на живой анкете 23.12.2026, привязка по id. Правила портала: города маршрута только кириллицей,
  // адреса без умлаутов, дата в трёх полях, цель поездки подгружается по частям.
  // Когда сотрудник сам нажал «Далее», следующая страница заполняется автоматически.
  const KD_CITIES = { moscow: "МОСКВА", moskau: "МОСКВА", "saint petersburg": "САНКТ-ПЕТЕРБУРГ", "st petersburg": "САНКТ-ПЕТЕРБУРГ",
    "st. petersburg": "САНКТ-ПЕТЕРБУРГ", "sankt petersburg": "САНКТ-ПЕТЕРБУРГ", "sankt-petersburg": "САНКТ-ПЕТЕРБУРГ", petersburg: "САНКТ-ПЕТЕРБУРГ",
    kazan: "КАЗАНЬ", kasan: "КАЗАНЬ", sochi: "СОЧИ", sotschi: "СОЧИ", kaliningrad: "КАЛИНИНГРАД", yekaterinburg: "ЕКАТЕРИНБУРГ",
    ekaterinburg: "ЕКАТЕРИНБУРГ", jekaterinburg: "ЕКАТЕРИНБУРГ", novosibirsk: "НОВОСИБИРСК", nowosibirsk: "НОВОСИБИРСК", omsk: "ОМСК",
    samara: "САМАРА", saratov: "САРАТОВ", saratow: "САРАТОВ", volgograd: "ВОЛГОГРАД", wolgograd: "ВОЛГОГРАД", krasnodar: "КРАСНОДАР",
    "rostov-on-don": "РОСТОВ-НА-ДОНУ", rostov: "РОСТОВ-НА-ДОНУ", "nizhny novgorod": "НИЖНИЙ НОВГОРОД", "nischni nowgorod": "НИЖНИЙ НОВГОРОД",
    vladivostok: "ВЛАДИВОСТОК", wladiwostok: "ВЛАДИВОСТОК", irkutsk: "ИРКУТСК", chelyabinsk: "ЧЕЛЯБИНСК", tscheljabinsk: "ЧЕЛЯБИНСК",
    perm: "ПЕРМЬ", ufa: "УФА", orenburg: "ОРЕНБУРГ", barnaul: "БАРНАУЛ", krasnoyarsk: "КРАСНОЯРСК", krasnojarsk: "КРАСНОЯРСК", tomsk: "ТОМСК",
    tyumen: "ТЮМЕНЬ", tjumen: "ТЮМЕНЬ", murmansk: "МУРМАНСК", tula: "ТУЛА", vladimir: "ВЛАДИМИР", wladimir: "ВЛАДИМИР", suzdal: "СУЗДАЛЬ", susdal: "СУЗДАЛЬ",
    yaroslavl: "ЯРОСЛАВЛЬ", jaroslawl: "ЯРОСЛАВЛЬ", voronezh: "ВОРОНЕЖ", woronesch: "ВОРОНЕЖ" };
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  function translit(s) {
    return String(s || "").replace(/ß/g, "ss").replace(/ẞ/g, "SS").replace(/Ä/g, "AE").replace(/Ö/g, "OE").replace(/Ü/g, "UE")
      .replace(/ä/g, "ae").replace(/ö/g, "oe").replace(/ü/g, "ue").replace(/[ØøŁłĐđ]/g, (c) => ({ "Ø": "O", "ø": "o", "Ł": "L", "ł": "l", "Đ": "D", "đ": "d" }[c]))
      .replace(/[A-Za-zÀ-ɏ]/g, (c) => c.normalize("NFD").replace(/[̀-ͯ]/g, "")).replace(/\s*\n\s*/g, ", ").trim();
  }
  function kdEl(suffix) { return Array.from(document.querySelectorAll("input,select,textarea,button")).find((e) => e.id.endsWith("_" + suffix)) || null; }
  function kdStep() { const e = document.querySelector('[id*="_StepViewM"]'); const m = e && e.id.match(/_StepViewM([A-Za-z]+?)Step_/); return m ? m[1] : ""; }

  async function kdFill(payload) {
    const v = derive(payload.values || {}), over = !!payload.overwrite, step = kdStep();
    let filled = 0, unknown = 0;
    const done = (el, ok) => { mark(el, ok); ok ? filled++ : unknown++; };
    // текстовое поле; check=true — значение вписано, но его должен проверить сотрудник
    const text = (suffix, value, check) => {
      const el = kdEl(suffix); if (!el || !visible(el)) return;
      if (el.value.trim() && !over) return; // портал сам ставит в пустые поля пробел
      const s = translit(value), max = el.maxLength > 0 ? el.maxLength : 10000;
      if (!s) { done(el, false); return; }
      setNative(el, s.slice(0, max)); done(el, !!el.value.trim() && !check && s.length <= max);
    };
    const optional = (suffix, value) => { if (value) text(suffix, value); };
    const sel = (suffix, test, preset) => {
      const el = kdEl(suffix); if (!el || !visible(el)) return false;
      if (el.value && !over && !preset) return true;
      const o = test && Array.from(el.options).find((o) => o.value !== "" && test(o));
      if (!o) { if (!el.value) done(el, false); return false; }
      if (el.value !== o.value) setNative(el, o.value);
      done(el, true); return true;
    };
    const byVal = (x) => (o) => o.value === x;
    const cond = (suffix, val, preset) => sel(suffix + "_Condition_List", val === "yes" ? byVal("1") : val === "no" ? byVal("0") : null, preset);
    const date = (prefix, iso) => {
      const m = String(iso || "").match(/^(\d{4})-(\d{2})-(\d{2})$/), parts = ["Day", "Month", "Year"].map((x) => kdEl(prefix + "_" + x));
      if (parts.some((e) => !e || !visible(e)) || (!over && parts.every((e) => e.value.trim()))) return;
      if (!m) { parts.forEach((e) => mark(e, false)); unknown++; return; }
      setNative(parts[0], String(+m[3])); setNative(parts[1], String(+m[2])); setNative(parts[2], m[1]);
      const ok = parts.every((e) => e.value.trim());
      parts.forEach((e) => mark(e, ok)); ok ? filled++ : unknown++;
    };
    const waitOptions = async (suffix) => { for (let i = 0; i < 40; i++) { const e = kdEl(suffix); if (e && !e.disabled && e.options.length > 1) return true; await sleep(200); } return false; };
    const rows = async (suffix, addSuffix, list) => {
      for (let i = 0; i < list.length; i++) {
        const id = suffix.replace("#", i + 1);
        if (!kdEl(id)) { const add = kdEl(addSuffix); if (!add) return; add.click(); for (let k = 0; k < 20 && !kdEl(id); k++) await sleep(150); }
        text(id, list[i].v, list[i].check);
      }
    };
    const list = (s) => String(s || "").split(/[,;\n]+/).map((x) => x.trim()).filter(Boolean);

    if (step === "VisaDetails") {
      const country = kdEl("Nationality_List");
      if (country && (over || !country.value)) done(country, pickOption(country, v.citizenship));
      if (cond("NationalityLoss", v.ru_citizenship_ever) && v.ru_citizenship_ever === "yes") {
        await sleep(200); text("NationalityLoss_LossReason_TextBox", v.ru_citizenship_details, true); date("NationalityLoss_LossDate", "");
      }
      const goal = { tourist: ["105", "127", "6"], private: ["103", "118", "4"], business: ["104", "119", "5"] }[v.purpose];
      if (!goal) sel("VisaType_GoalSect", null);
      else if (over || !(kdEl("VisaType_VisaKind") || {}).value) {
        sel("VisaType_GoalSect", byVal(goal[0]), true); await sleep(300);
        if (await waitOptions("VisaType_Goal")) {
          const g = kdEl("VisaType_Goal"); if (g.value !== goal[1]) setNative(g, goal[1]); mark(g, g.value === goal[1]);
          await sleep(300);
          if (await waitOptions("VisaType_VisaKind")) sel("VisaType_VisaKind", byVal(goal[2]), true);
        } else unknown++;
      }
      sel("VisaMulti_List", { single: byVal("1"), double: byVal("2"), multiple: byVal("M") }[v.entries]);
      date("EntryDate", v.arrival_date); date("DepartureDate", v.departure_date);
    } else if (step === "PersonalDetails") {
      text("SurnameLat_TextBox", v.last_name_latin); text("NamesLat_TextBox", v.first_name_latin);
      if (cond("Surnames", v.other_names) && v.other_names === "yes") {
        await sleep(200);
        const names = list(v.other_names_list); await rows("ExName#_TextBox", "ExNamesTable_AddRowButton", (names.length ? names : [""]).slice(0, 8).map((x) => ({ v: x })));
      }
      sel("Sex_List", { m: byVal("M"), f: byVal("F") }[v.sex]);
      date("BirthDate", v.birth_date); text("BirthPlace_TextBox", v.birth_place);
      const bc = countryKey(v.birth_country), ussr = /ussr|udssr|ссср|soviet|sowjet/.test(norm(v.birth_country));
      const inRu = bc === "RUSSIA" ? "yes" : v.birth_country && !ussr ? "no" : "";
      if (cond("Emigration", inRu) && inRu === "yes") { await sleep(200); date("EmigrationDate", ""); sel("EmigrationCountry_List", null); }
    } else if (step === "PassportDetails") {
      text("PassNum_TextBox", String(v.passport_number || "").replace(/\s/g, "")); date("PassDateIssue", v.passport_issue_date); date("PassDateExpire", v.passport_expiry_date);
    } else if (step === "VisitDetails") {
      const kind = { tourist: /туристическ/, private: /физическ/, business: /организац/ }[v.purpose];
      sel("WhoInvited_Code_List", kind ? (o) => kind.test(norm(o.text)) : null, true); await sleep(400);
      const partner = v.voucher_partner && translit((v.voucher_partner.match(/\(([A-Za-z][^)]*)\)/) || [])[1] || v.voucher_partner);
      text("WhoInvited_Name_TextBox", partner || v.inviter_name); text("WhoInvited_Address_TextBox", v.inviter_address, !!partner);
      date("WhoInvited_BirthDate", ""); text("WhoInvited_Inn_TextBox", "");
      const digits = (s) => String(s || "").replace(/\D/g, ""); // портал принимает здесь только цифры
      const conf = String(v.voucher_number || v.invitation_number || "");
      text("WhoInvited_ReferenceNumber_TextBox", digits(v.voucher_reference));
      text("WhoInvited_ConfirmNumber_TextBox", digits(conf), !v.voucher_number || digits(conf) !== conf.trim());
      if (/^\d[A-Za-z]\d{1,7}$/.test(v.invitation_number || "")) optional("WhoInvited_InvNumber_TextBox", v.invitation_number);
      const cities = list(v.places_to_visit).map((c) => { const ru = /[а-яё]/i.test(c) ? c.toUpperCase() : KD_CITIES[norm(c)]; return { v: ru || c, check: !ru }; });
      await rows("Route_CityName#_TextBox", "Route_AddRowButton", cities.length ? cities : [{ v: "" }]);
      if (cond("Insurance", v.insurance_policy ? "yes" : "") && v.insurance_policy) { await sleep(200); text("Insurance_Textbox_TextBox", v.insurance_policy); }
      if (cond("Trips", v.visited_before) && v.visited_before === "yes") {
        await sleep(200); text("Trips_TripsAmount_TextBox", ""); date("Trips_TripsDateLastFrom", ""); date("Trips_TripsDateLastTo", "");
      }
    } else if (step === "Finish") {
      cond("HomeAddress", v.home_address ? "yes" : "", true); await sleep(200);
      text("HomeAddress_Place_TextBox", v.home_address); optional("HomeAddress_Phone_TextBox", v.phone); optional("HomeAddress_Email_TextBox", v.email);
      const works = v.has_employer === "yes" || v.previous_occupation ? "yes" : ""; // «работали ранее?»: без данных «нет» не ставим
      cond("Occupation", works, true); await sleep(200);
      if (!works) done(kdEl("Occupation_Condition_List"), false);
      if (works === "yes") {
        const before = v.has_employer !== "yes";
        text("Occupation_OrgName_TextBox", before ? v.previous_occupation : v.employer_name, before); text("Occupation_Position_TextBox", before ? "" : v.job_title);
        text("Occupation_Address_TextBox", before ? "" : v.employer_address); text("Occupation_Phone_TextBox", before ? "" : v.employer_phone);
      }
      // дети и родственники записаны в деле свободным текстом: строки таблицы вписывает сотрудник из панели
      cond("Children", v.has_children); cond("Relatives", v.ru_relatives); await sleep(200);
      [["Children", "ChildrenTable"], ["Relatives", "RelativesTable"]].forEach(([, t]) => document.querySelectorAll('[id*="_' + t + '_"]').forEach((e) => {
        if (/^(INPUT|SELECT)$/.test(e.tagName) && e.type !== "button" && visible(e) && !e.value.trim()) { mark(e, false); unknown++; }
      }));
    } else if (step === "Destination") {
      // куда подаётся анкета, решает сотрудник: после «Далее» портал готовит анкету к отправке
      const d = kdEl("Destination1_List"); if (d && visible(d) && !d.value) done(d, false);
    }
    panel(payload, v, filled, unknown);
    return { filled, unknown, captcha: hasCaptcha() };
  }

  let kdPayload = null, kdLast = "", kdTimer = null, kdBusy = false;
  async function kdRun() {
    kdBusy = true;
    try { kdLast = kdStep(); return await kdFill(kdPayload); } finally { kdBusy = false; }
  }
  function kdStart(payload) {
    kdPayload = payload;
    // после обновления расширения на странице может остаться таймер прежней версии: работает только последний запущенный
    const own = document.documentElement.dataset.vcOwner = String(Date.now());
    clearInterval(kdTimer);
    kdTimer = setInterval(() => {
      if (document.documentElement.dataset.vcOwner !== own) { clearInterval(kdTimer); return; }
      const s = kdStep();
      if (!kdBusy && s && s !== kdLast) { kdPayload = Object.assign({}, kdPayload, { overwrite: false }); kdRun(); }
    }, 700);
    return kdRun();
  }

  // ---------- капча на странице: её проходит только человек ----------
  function hasCaptcha() {
    if (document.querySelector('iframe[src*="recaptcha"], iframe[src*="hcaptcha"], iframe[src*="turnstile"], .g-recaptcha, .h-captcha, .cf-turnstile')) return true;
    const nodes = Array.from(document.querySelectorAll("input, img"));
    return nodes.some((el) => visible(el) && /captcha|капч|картинк/i.test([el.name, el.id, el.alt, el.src, labelOf(el)].join(" ")));
  }
  window.__vcHasCaptcha = hasCaptcha;

  // ---------- файлы: фото и скан в поле загрузки ----------
  window.__vcAttach = function (p) {
    const inputs = Array.from(document.querySelectorAll("input[type=file]"));
    if (!inputs.length) return { ok: false };
    const want = p.kind === "photo" ? /photo|picture|image|selfie|face|foto/ : /passport|bio|document|scan|pass/;
    const exact = document.getElementById({ photo: "basic_anhMat", passport_scan: "basic_anhHoChieu" }[p.kind] || "-"); // evisa.gov.vn
    const target = exact || inputs.find((i) => want.test(norm(labelOf(i) + " " + groupText(i) + " " + (i.name || "") + " " + (i.id || ""))) && !i.files.length)
      || inputs.find((i) => !i.files.length) || inputs[0];
    const bin = atob(p.b64), arr = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) arr[i] = bin.charCodeAt(i);
    const dt = new DataTransfer(); dt.items.add(new File([arr], p.name, { type: p.type || "application/octet-stream" }));
    target.files = dt.files;
    ["input", "change"].forEach((t) => target.dispatchEvent(new Event(t, { bubbles: true })));
    return { ok: true };
  };

  // ---------- панель с данными дела (для ручного копирования того, что не распознано) ----------
  function panel(payload, v, filled, unknown) {
    let box = document.getElementById("vc-panel");
    if (box) box.remove();
    box = document.createElement("div"); box.id = "vc-panel";
    box.style.cssText = "position:fixed;right:12px;bottom:12px;z-index:2147483647;width:330px;max-height:60vh;overflow:auto;background:#fff;" +
      "border:1px solid #c8d0dc;border-radius:10px;box-shadow:0 8px 28px rgba(0,0,0,.18);font:12px/1.35 system-ui,sans-serif;color:#1b2433";
    const head = document.createElement("div");
    head.style.cssText = "position:sticky;top:0;background:#0b3d91;color:#fff;padding:8px 10px;display:flex;justify-content:space-between;align-items:center";
    head.textContent = "Solo Florentin · дело " + (payload.caseShort || "") + " · заполнено " + filled + (unknown ? ", проверить " + unknown : "");
    const x = document.createElement("button"); x.textContent = "×"; x.style.cssText = "background:none;border:0;color:#fff;font-size:16px;cursor:pointer";
    x.onclick = () => box.remove(); head.appendChild(x); box.appendChild(head);
    const note = document.createElement("div"); note.style.cssText = "padding:6px 10px;color:#6b7686";
    note.textContent = "Зелёные поля заполнены, жёлтые проверьте. Нажмите на значение, чтобы скопировать. Капчу, оплату и отправку делаете вы.";
    box.appendChild(note);
    (payload.fields || []).forEach((f) => {
      if (!f.value) return;
      const row = document.createElement("div"); row.style.cssText = "padding:4px 10px;border-top:1px solid #eef1f5;cursor:pointer";
      const l = document.createElement("div"); l.style.color = "#6b7686"; l.textContent = f.label;
      const val = document.createElement("div"); val.style.fontWeight = "600"; val.textContent = f.type === "select" ? f.display : f.value;
      row.append(l, val);
      row.onclick = () => { navigator.clipboard.writeText(val.textContent); val.style.color = "#22a06b"; };
      box.appendChild(row);
    });
    document.body.appendChild(box);
  }
})();
