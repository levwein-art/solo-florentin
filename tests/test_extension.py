"""Расширение Chrome: ключи сотрудника, API дел для заполнения порталов, скачивание."""
import io
import re
import uuid
import zipfile

from .test_admin import _admin
from .test_submission import _case


def _token(admin):
    html = admin.post_form("/admin/extension/token", {"label": "Office"}, token_from="/admin/extension").text
    return re.search(r'data-copy="(vcx_[^"]+)"', html).group(1)


def test_token_and_case_api(make_session):
    client, cid = _case(make_session)
    admin = _admin(make_session)
    tok = _token(admin)
    h = {"Authorization": f"Bearer {tok}"}
    c = make_session().c  # без cookies: только ключ
    assert c.get("/api/ext/me", headers=h).json()["email"]
    found = c.get("/api/ext/cases", params={"q": cid[:8]}, headers=h).json()["cases"]
    assert [x["id"] for x in found] == [cid]
    data = c.get(f"/api/ext/cases/{cid}", headers=h).json()
    assert data["values"]["last_name_latin"] == "MUSTER" and data["portal"]["url"].startswith("https://esta")
    assert data["values"]["email"].endswith("@example.com")
    doc = data["documents"][0]
    assert c.get(f"/api/ext/cases/{cid}/documents/{doc['id']}", headers=h).content.startswith(b"\x89PNG")
    # без ключа, с чужим ключом и с ключом клиента-сессии — нельзя
    assert c.get("/api/ext/cases", headers={"Authorization": "Bearer vcx_wrong"}).status_code == 401
    assert client.c.get("/api/ext/cases").status_code == 401
    # отзыв
    page = admin.c.get("/admin/extension").text
    tid = re.search(r'/admin/extension/token/([0-9a-f]+)/revoke', page).group(1)
    admin.post_form(f"/admin/extension/token/{tid}/revoke", token_from="/admin/extension")
    assert c.get("/api/ext/me", headers=h).status_code == 401
    assert tok not in admin.c.get("/admin/extension").text  # ключ виден только один раз


def test_extension_zip_and_access(make_session):
    admin = _admin(make_session)
    z = zipfile.ZipFile(io.BytesIO(admin.c.get("/admin/extension.zip").content))
    names = z.namelist()
    assert "solo-florentin-extension/manifest.json" in names and "solo-florentin-extension/filler.js" in names
    s = make_session()
    s.register(f"e-{uuid.uuid4().hex[:8]}@example.com")
    assert s.c.get("/admin/extension").status_code == 404
    assert s.c.get("/admin/extension.zip").status_code == 404


def test_filler_matches_portal_labels():
    """Подписи полей как на visa.kdmid.ru, indianvisaonline и COVA (сверено 18.12.2026)."""
    import json
    import shutil
    import subprocess
    from pathlib import Path
    import pytest
    node = shutil.which("node")
    if not node:
        pytest.skip("node не установлен")
    root = Path(__file__).resolve().parent.parent
    r = subprocess.run([node, str(root / "tests/js/filler_check.js"), str(root / "extension/filler.js")],
                       capture_output=True, text=True, timeout=120)
    if "Cannot find module 'playwright'" in r.stderr:
        pytest.skip("playwright для node не установлен")
    out = json.loads(r.stdout)
    assert out["r"]["unknown"] == 0
    assert out["vals"] == {"a": "MUSTER", "b": "03.02.1980", "c": "By Birth", "d": "POST GRADUATE",
                           "e": "1995, emigration", "f": "EXPO-TOUR", "g": "017627", "h": "ERGO 123",
                           "i": "Moscow, Kazan", "j": "Double", "k": "ACME GmbH", "q": "no"}


def test_kdmid_all_pages():
    """visa.kdmid.ru (обычная виза РФ): тестовое дело заполняет все страницы, спорное остаётся жёлтым, учреждение не выбирается."""
    import json
    import shutil
    import subprocess
    from pathlib import Path
    import pytest
    node = shutil.which("node")
    if not node:
        pytest.skip("node не установлен")
    root = Path(__file__).resolve().parent.parent
    r = subprocess.run([node, str(root / "tests/js/kdmid_check.js"), str(root / "extension")],
                       capture_output=True, text=True, timeout=120)
    if "Cannot find module 'playwright'" in r.stderr:
        pytest.skip("playwright для node не установлен")
    visa, person, passport, visit, finish, dest = json.loads(r.stdout)
    assert visa["Nationality_List"] == "D" and visa["VisaType_VisaKind"] == "6"
    assert [visa[f"EntryDate_{x}"] for x in ("Day", "Month", "Year")] == ["10", "3", "2027"]
    assert person["Surnames_ExNamesTable_ExName1_TextBox"] == "GABLER" and person["Sex_List"] == "F"
    assert passport["PassNum_TextBox"] == "C01X00T47" and passport["PassDateExpire_Year"] == "2034"
    assert visit["Route_CityName2_TextBox"] == "САНКТ-ПЕТЕРБУРГ" and visit["WhoInvited_ReferenceNumber_TextBox"] == "000000"
    assert visit["WhoInvited_ConfirmNumber_TextBox"] == "000"
    assert finish["HomeAddress_Place_TextBox"] == "Musterstrasse 1, 50667 Koeln, Germany"
    assert dest["Destinations_Destination1_List"] == " ?"


def test_india_first_page():
    """indianvisaonline: окно на входе и первая страница; капча, согласие, вопросы о здоровье и спорный порт остаются человеку."""
    import json
    import shutil
    import subprocess
    from pathlib import Path
    import pytest
    node = shutil.which("node")
    if not node:
        pytest.skip("node не установлен")
    root = Path(__file__).resolve().parent.parent
    r = subprocess.run([node, str(root / "tests/js/india_check.js"), str(root / "extension")],
                       capture_output=True, text=True, timeout=120)
    if "Cannot find module 'playwright'" in r.stderr:
        pytest.skip("playwright для node не установлен")
    out = json.loads(r.stdout)
    assert out["gate"]["vals"]["gate_nationality"] == "GERMANY" and out["gate"]["vals"]["gate_name"] == "ERIKA MUSTERMANN"
    v = out["page"]["vals"]
    assert (v["nationality_id"], v["ppt_type_id"], v["missioncode_id"], v["visaPurposeDropdown"]) == ("DEU", "1", "I004", "21")
    assert v["dob_id"] == "12/08/1985" and v["jouryney_id"] == "10/03/2027" and v["email_re_id"] == v["email_id"]
    assert v["captcha"] == "" and out["page"]["r"]["captcha"] and out["page"]["r"]["unknown"] == 0
    assert all(out[k]["checks"] == 0 for k in out)
    assert out["goa"]["vals"]["missioncode_id"] == "" and out["goa"]["vals"]["visaPurposeDropdown"] == ""
    assert out["goa"]["r"]["unknown"] == 2
    assert out["blr"]["vals"]["missioncode_id"] == "B" and out["sea"]["vals"]["missioncode_id"] == "M2"


def test_vietnam_and_kenya():
    """evisa.gov.vn и etakenya.go.ke: списки и даты приняты порталом; согласие, район и создание аккаунта остаются человеку."""
    import json
    import shutil
    import subprocess
    from pathlib import Path
    import pytest
    node = shutil.which("node")
    if not node:
        pytest.skip("node не установлен")
    root = Path(__file__).resolve().parent.parent
    r = subprocess.run([node, str(root / "tests/js/vn_ke_check.js"), str(root / "extension")],
                       capture_output=True, text=True, timeout=120)
    if "Cannot find module 'playwright'" in r.stderr:
        pytest.skip("playwright для node не установлен")
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    s = out["single"]
    assert (s["ttcnMaQt"], s["ttcnGioiTinh"], s["ttcdTinhTp"]) == ("Germany", "Female", "HA NOI City")
    assert s["ttcdNcCuaKhau"] == "Noi Bai Int Airport" and s["ttcdXcCuaKhau"].startswith("Tan Son Nhat")
    assert s["ttcnNgayThangNamSinhStr"] == "12/08/1985" and s["nddnTtdtDenNgayStr"] == "20/03/2027" and s["ttcdSoNgayTamTru"] == "11"
    assert s["ttllDcThuongTru"] == "Musterstrasse 1, 50667 Koeln, Germany"  # портал принимает только латиницу
    assert s["ttcdPhuongXa"] == " ?" and s["account"] == "0" and s["decl"] is False and s["nexts"] == 0
    assert s["radios"] == "01,01,00"
    assert out["multi"]["radios"] == "11,11,00" and out["multi"]["nddnTtdtDenNgayStr"] == "20/03/2027 ?"
    assert out["ke"]["hits"] == ["🇩🇪Germany"] and out["ke"]["r"]["filled"] == 1


def test_uzbekistan_and_new_zealand():
    """e-visa.gov.uz и NZeTA: даты через календари портала, следующий шаг заполняется сам; прежние имена и цена визы остаются человеку."""
    import json
    import shutil
    import subprocess
    from pathlib import Path
    import pytest
    node = shutil.which("node")
    if not node:
        pytest.skip("node не установлен")
    root = Path(__file__).resolve().parent.parent
    r = subprocess.run([node, str(root / "tests/js/uz_nz_check.js"), str(root / "extension")],
                       capture_output=True, text=True, timeout=120)
    if "Cannot find module 'playwright'" in r.stderr:
        pytest.skip("playwright для node не установлен")
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    assert (out["s1"]["infoCitizenship"], out["s1"]["visaType"], out["s1"]["applicantPurposeVisit"]) == ("1", "1", "1")
    assert out["picked"] == ["10.03.2027", "20.03.2027"]
    s = out["s3"]
    assert s["dpIssueDate"] == "01.03.2024" and s["dpExpiredDate"] == "28.02.2034" and s["applicantBirthday"] == "12.08.1985"
    assert s["applicantFemale"] == "true" and s["applicantSurnameChanged"] == "false" and s["nexts"] == 2  # оба «Далее» нажал тест
    assert out["s0"]["visaType"] == " ?"
    n = out["ns"]
    assert (n["ed"], n["em"], n["ey"], n["bd"], n["bm"], n["by"]) == ("28", "February", "2034", "12", "August", "1985")
    assert n["nat"] == n["bc"] == "Germany" and n["radios"] == "Yes,Female" and n["oln"] == " ?" and n["nexts"] == 0
