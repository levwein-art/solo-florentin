// Тестовое дело с вымышленными данными: можно проверить заполнение портала без настоящего клиента и без ключа.
const DEMO_CASE = {
 "id": "demo",
 "demo": true,
 "short": "ТЕСТ",
 "service_key": "ru-consular-visa",
 "service": "Тестовое дело: обычная виза в Россию",
 "country": "RU",
 "portal": {
  "name": "visa.kdmid.ru",
  "url": "https://visa.kdmid.ru/"
 },
 "client": {
  "name": "Erika Mustermann",
  "email": "erika.mustermann@example.com"
 },
 "values": {
  "last_name_latin": "MUSTERMANN",
  "first_name_latin": "ERIKA",
  "other_names": "yes",
  "other_names_list": "GABLER",
  "sex": "f",
  "birth_date": "1985-08-12",
  "birth_place": "Berlin",
  "birth_country": "Germany",
  "citizenship": "Germany",
  "other_citizenship": "no",
  "ru_citizenship_ever": "no",
  "passport_number": "C01X00T47",
  "passport_issue_date": "2024-03-01",
  "passport_expiry_date": "2034-02-28",
  "passport_authority": "Stadt Köln",
  "other_passports": "no",
  "phone": "+49 170 0000000",
  "home_address": "Musterstraße 1, 50667 Köln, Germany",
  "marital_status": "married",
  "spouse_name": "Max Mustermann",
  "spouse_nationality": "Germany",
  "spouse_birth_place": "Hamburg, Germany",
  "spouse_birth_date": "1983-04-05",
  "has_children": "no",
  "father_name": "Hans Gabler",
  "father_birth_date": "1955-01-20",
  "mother_name": "Anna Schmidt",
  "mother_birth_date": "1958-06-15",
  "occupation": "employed",
  "job_title": "Accountant",
  "employer_name": "Muster GmbH",
  "employer_address": "Beispielweg 2, 50667 Köln, Germany",
  "employer_phone": "+49 221 0000000",
  "purpose": "tourist",
  "entries": "single",
  "arrival_date": "2027-03-10",
  "departure_date": "2027-03-20",
  "inviter_name": "EXPO-TOUR",
  "inviter_relation": "Tour operator",
  "inviter_address": "Hotel Test, Moscow",
  "invitation_number": "000",
  "places_to_visit": "Moscow, Saint Petersburg",
  "visited_before": "no",
  "ru_relatives": "no",
  "countries_visited": "Italy 2024, Spain 2025",
  "insurance_policy": "ERGO TEST-123",
  "q_convicted": "no",
  "q_deported": "no",
  "email": "erika.mustermann@example.com",
  "voucher_reference": "000000",
  "voucher_number": "000"
 },
 "fields": [
  {
   "key": "last_name_latin",
   "type": "text",
   "label": "Фамилия (латиницей, как в паспорте)",
   "label_en": "Surname (Latin letters, as in passport)",
   "value": "MUSTERMANN",
   "display": "MUSTERMANN"
  },
  {
   "key": "first_name_latin",
   "type": "text",
   "label": "Имя (латиницей, как в паспорте)",
   "label_en": "Given name(s) (Latin letters, as in passport)",
   "value": "ERIKA",
   "display": "ERIKA"
  },
  {
   "key": "other_names",
   "type": "select",
   "label": "Были ли у вас другие фамилии или имена (девичья фамилия, прежнее имя)?",
   "label_en": "Have you had any other names (maiden name, former name)?",
   "value": "yes",
   "display": "Yes"
  },
  {
   "key": "other_names_list",
   "type": "textarea",
   "label": "Другие фамилии и имена",
   "label_en": "Other names",
   "value": "GABLER",
   "display": "GABLER"
  },
  {
   "key": "sex",
   "type": "select",
   "label": "Пол",
   "label_en": "Sex",
   "value": "f",
   "display": "Female"
  },
  {
   "key": "birth_date",
   "type": "date",
   "label": "Дата рождения",
   "label_en": "Date of birth",
   "value": "1985-08-12",
   "display": "1985-08-12"
  },
  {
   "key": "birth_place",
   "type": "text",
   "label": "Город рождения",
   "label_en": "City of birth",
   "value": "Berlin",
   "display": "Berlin"
  },
  {
   "key": "birth_country",
   "type": "text",
   "label": "Страна рождения",
   "label_en": "Country of birth",
   "value": "Germany",
   "display": "Germany"
  },
  {
   "key": "citizenship",
   "type": "text",
   "label": "Гражданство по паспорту",
   "label_en": "Citizenship as in passport",
   "value": "Germany",
   "display": "Germany"
  },
  {
   "key": "other_citizenship",
   "type": "select",
   "label": "Есть или было ли другое гражданство?",
   "label_en": "Do you have or have you had any other citizenship?",
   "value": "no",
   "display": "No"
  },
  {
   "key": "ru_citizenship_ever",
   "type": "select",
   "label": "Было ли у вас когда-либо гражданство России или СССР?",
   "label_en": "Have you ever held Russian or USSR citizenship?",
   "value": "no",
   "display": "No"
  },
  {
   "key": "passport_number",
   "type": "text",
   "label": "Номер паспорта",
   "label_en": "Passport number",
   "value": "C01X00T47",
   "display": "C01X00T47"
  },
  {
   "key": "passport_issue_date",
   "type": "date",
   "label": "Дата выдачи",
   "label_en": "Date of issue",
   "value": "2024-03-01",
   "display": "2024-03-01"
  },
  {
   "key": "passport_expiry_date",
   "type": "date",
   "label": "Действителен до",
   "label_en": "Valid until",
   "value": "2034-02-28",
   "display": "2034-02-28"
  },
  {
   "key": "passport_authority",
   "type": "text",
   "label": "Кем выдан (орган или город выдачи)",
   "label_en": "Issuing authority / place of issue",
   "value": "Stadt Köln",
   "display": "Stadt Köln"
  },
  {
   "key": "other_passports",
   "type": "select",
   "label": "Есть ли другие действующие паспорта или ID-карты других стран?",
   "label_en": "Do you hold other valid passports or ID cards of other countries?",
   "value": "no",
   "display": "No"
  },
  {
   "key": "phone",
   "type": "text",
   "label": "Мобильный телефон с кодом страны",
   "label_en": "Mobile phone with country code",
   "value": "+49 170 0000000",
   "display": "+49 170 0000000"
  },
  {
   "key": "home_address",
   "type": "textarea",
   "label": "Адрес проживания (улица, дом, индекс, город, страна)",
   "label_en": "Home address (street, no., postcode, city, country)",
   "value": "Musterstraße 1, 50667 Köln, Germany",
   "display": "Musterstraße 1, 50667 Köln, Germany"
  },
  {
   "key": "marital_status",
   "type": "select",
   "label": "Семейное положение",
   "label_en": "Marital status",
   "value": "married",
   "display": "Married"
  },
  {
   "key": "spouse_name",
   "type": "text",
   "label": "Супруг(а): имя и фамилия",
   "label_en": "Spouse: first and last name",
   "value": "Max Mustermann",
   "display": "Max Mustermann"
  },
  {
   "key": "spouse_nationality",
   "type": "text",
   "label": "Гражданство супруга(и)",
   "label_en": "Spouse's nationality",
   "value": "Germany",
   "display": "Germany"
  },
  {
   "key": "spouse_birth_place",
   "type": "text",
   "label": "Место рождения супруга(и) (город, страна)",
   "label_en": "Spouse's place of birth (city, country)",
   "value": "Hamburg, Germany",
   "display": "Hamburg, Germany"
  },
  {
   "key": "spouse_birth_date",
   "type": "date",
   "label": "Дата рождения супруга(и)",
   "label_en": "Spouse's date of birth",
   "value": "1983-04-05",
   "display": "1983-04-05"
  },
  {
   "key": "has_children",
   "type": "select",
   "label": "Едут ли с вами дети до 16 лет или родственники, вписанные в ваш паспорт?",
   "label_en": "Are children under 16 or relatives entered in your passport travelling with you?",
   "value": "no",
   "display": "No"
  },
  {
   "key": "father_name",
   "type": "text",
   "label": "Отец: имя и фамилия латиницей",
   "label_en": "Father: first and last name",
   "value": "Hans Gabler",
   "display": "Hans Gabler"
  },
  {
   "key": "father_birth_date",
   "type": "date",
   "label": "Дата рождения отца",
   "label_en": "Father's date of birth",
   "value": "1955-01-20",
   "display": "1955-01-20"
  },
  {
   "key": "mother_name",
   "type": "text",
   "label": "Мать: имя и фамилия латиницей (девичья фамилия)",
   "label_en": "Mother: first and last name (maiden name)",
   "value": "Anna Schmidt",
   "display": "Anna Schmidt"
  },
  {
   "key": "mother_birth_date",
   "type": "date",
   "label": "Дата рождения матери",
   "label_en": "Mother's date of birth",
   "value": "1958-06-15",
   "display": "1958-06-15"
  },
  {
   "key": "occupation",
   "type": "select",
   "label": "Занятость",
   "label_en": "Occupation",
   "value": "employed",
   "display": "Employed"
  },
  {
   "key": "job_title",
   "type": "text",
   "label": "Должность или профессия (для учёбы — специальность)",
   "label_en": "Job title or profession (for studies: subject)",
   "value": "Accountant",
   "display": "Accountant"
  },
  {
   "key": "employer_name",
   "type": "text",
   "label": "Название работодателя, фирмы или учебного заведения",
   "label_en": "Employer, company or school",
   "value": "Muster GmbH",
   "display": "Muster GmbH"
  },
  {
   "key": "employer_address",
   "type": "textarea",
   "label": "Адрес работы или учёбы",
   "label_en": "Address of employer / school",
   "value": "Beispielweg 2, 50667 Köln, Germany",
   "display": "Beispielweg 2, 50667 Köln, Germany"
  },
  {
   "key": "employer_phone",
   "type": "text",
   "label": "Телефон работы или учёбы",
   "label_en": "Phone of employer / school",
   "value": "+49 221 0000000",
   "display": "+49 221 0000000"
  },
  {
   "key": "purpose",
   "type": "select",
   "label": "Цель поездки",
   "label_en": "Purpose of travel",
   "value": "tourist",
   "display": "Tourism"
  },
  {
   "key": "entries",
   "type": "select",
   "label": "Кратность",
   "label_en": "Number of entries",
   "value": "single",
   "display": "Single"
  },
  {
   "key": "arrival_date",
   "type": "date",
   "label": "Дата въезда",
   "label_en": "Entry date",
   "value": "2027-03-10",
   "display": "2027-03-10"
  },
  {
   "key": "departure_date",
   "type": "date",
   "label": "Дата выезда",
   "label_en": "Exit date",
   "value": "2027-03-20",
   "display": "2027-03-20"
  },
  {
   "key": "inviter_name",
   "type": "text",
   "label": "Кто приглашает (ФИО или организация)",
   "label_en": "Inviting person or organisation",
   "value": "EXPO-TOUR",
   "display": "EXPO-TOUR"
  },
  {
   "key": "inviter_relation",
   "type": "text",
   "label": "Кем приходится приглашающий",
   "label_en": "Relationship to the inviting person",
   "value": "Tour operator",
   "display": "Tour operator"
  },
  {
   "key": "inviter_address",
   "type": "textarea",
   "label": "Адрес приглашающего / место пребывания в России",
   "label_en": "Address of the inviting person / place of stay in Russia",
   "value": "Hotel Test, Moscow",
   "display": "Hotel Test, Moscow"
  },
  {
   "key": "invitation_number",
   "type": "text",
   "label": "Номер приглашения или туристического подтверждения (если уже есть)",
   "label_en": "Invitation or tourist confirmation number (if you have it)",
   "value": "000",
   "display": "000"
  },
  {
   "key": "places_to_visit",
   "type": "text",
   "label": "Города, которые посетите",
   "label_en": "Cities you will visit",
   "value": "Moscow, Saint Petersburg",
   "display": "Moscow, Saint Petersburg"
  },
  {
   "key": "visited_before",
   "type": "select",
   "label": "Были ли вы в России раньше?",
   "label_en": "Have you been to Russia before?",
   "value": "no",
   "display": "No"
  },
  {
   "key": "ru_relatives",
   "type": "select",
   "label": "Есть ли у вас близкие родственники в России (супруг, родители, дети, братья, сёстры)?",
   "label_en": "Do you have close relatives in Russia (spouse, parents, children, siblings)?",
   "value": "no",
   "display": "No"
  },
  {
   "key": "countries_visited",
   "type": "textarea",
   "label": "Страны, где вы были за последние 10 лет (с годами)",
   "label_en": "Countries visited in the last 10 years (with years)",
   "value": "Italy 2024, Spain 2025",
   "display": "Italy 2024, Spain 2025"
  },
  {
   "key": "insurance_policy",
   "type": "text",
   "label": "Медицинская страховка на поездку: компания и номер полиса (если уже есть)",
   "label_en": "Travel medical insurance: company and policy number (if you have one)",
   "value": "ERGO TEST-123",
   "display": "ERGO TEST-123"
  },
  {
   "key": "q_convicted",
   "type": "select",
   "label": "Были ли вы когда-либо осуждены за преступление в какой-либо стране?",
   "label_en": "Have you ever been convicted of a criminal offence in any country?",
   "value": "no",
   "display": "No"
  },
  {
   "key": "q_deported",
   "type": "select",
   "label": "Вам когда-либо отказывали во въезде, депортировали или высылали из какой-либо страны?",
   "label_en": "Have you ever been refused entry to, deported or removed from any country?",
   "value": "no",
   "display": "No"
  }
 ],
 "documents": [],
 "admin_url": "/admin"
};

// Проба по порталам: общие вымышленные данные плюс то, что спрашивает конкретная страна.
const DEMO_EXTRA = {
  "etakenya.go.ke": {
    service_key: "ke-eta-tourist", service: "Тестовое дело: eTA в Кению", country: "KE", portal: { name: "Kenya eTA", url: "https://etakenya.go.ke/" },
    values: { accommodation: "Hotel Test, Nairobi", ke_purpose: "Holiday", ke_visited_before: "no" },
  },
  // гражданам Германии эта виза не нужна, портал их дальше не пускает: для пробы другое гражданство
  "e-visa.gov.uz": {
    service_key: "uz-visa", service: "Тестовое дело: e-виза в Узбекистан", country: "UZ", portal: { name: "Uzbekistan e-Visa", url: "https://e-visa.gov.uz/" },
    values: { citizenship: "India", birth_country: "India", birth_place: "Mumbai", visa_purpose: "Tourism", accommodation: "Hotel Test, Tashkent" },
  },
  "nzeta.immigration.govt.nz": {
    service_key: "nz-eta", service: "Тестовое дело: NZeTA", country: "NZ", portal: { name: "NZeTA", url: "https://nzeta.immigration.govt.nz/" },
    values: { nz_transit: "no", q_nz_prison: "no" },
  },
  "evisa.gov.vn": {
    service_key: "vn-evisa-single", service: "Тестовое дело: e-виза во Вьетнам, один въезд", country: "VN",
    portal: { name: "Vietnam National e-Visa", url: "https://evisa.gov.vn/" },
    values: { religion: "none", vn_other_passports_used: "no", vn_law_violation: "no", emergency_name: "Max Mustermann", emergency_relation: "Husband",
      emergency_phone: "+49 170 0000001", emergency_address: "Musterstrasse 1, 50667 Koeln, Germany", vn_purpose: "tourism", entry_checkpoint: "Hanoi",
      exit_checkpoint: "Tan Son Nhat", accommodation: "Hotel Test, 1 Test Street, Hanoi", vn_visited_last_year: "no", vn_relatives: "no",
      trip_budget_usd: "1500", has_insurance: "yes", expenses_by: "self" },
  },
  "indianvisaonline.gov.in": {
    service_key: "in-e-tourist-1y", service: "Тестовое дело: туристическая e-виза в Индию на 1 год", country: "IN",
    portal: { name: "Indian Visa Online", url: "https://indianvisaonline.gov.in/evisa/" },
    values: { port_arrival: "Delhi", port_exit: "Delhi", religion: "none", visible_marks: "none", education: "graduate", nationality_by: "birth",
      lived_two_years: "yes", pakistan_heritage: "no", military_service: "no", places_to_visit: "Delhi, Agra", visited_before: "no",
      refused_before: "no", countries_visited: "Italy, Spain", saarc_visited: "no", ref_india: "Hotel Test, Test Road 1, New Delhi, +91 11 00000000",
      ref_home: "Max Beispiel, Beispielweg 3, 50667 Koeln, +49 221 0000001", q_arrested: "no", q_deported: "no", q_trafficking: "no",
      q_terror: "no", q_views: "no", q_asylum: "no" },
  },
};
function demoFor(url) {
  let host = ""; try { host = new URL(url).hostname; } catch (e) { /* вкладка без адреса */ }
  const key = Object.keys(DEMO_EXTRA).find((h) => host === h || host.endsWith("." + h));
  if (!key) return DEMO_CASE;
  const x = DEMO_EXTRA[key], common = DEMO_CASE.fields.filter((f) => !(f.key in x.values));
  const extra = Object.entries(x.values).map(([k, value]) => ({ key: k, type: "text", label: k, label_en: k, value, display: value }));
  return Object.assign({}, DEMO_CASE, x, { values: Object.assign({}, DEMO_CASE.values, x.values), fields: common.concat(extra) });
}
