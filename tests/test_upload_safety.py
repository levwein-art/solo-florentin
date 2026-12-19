"""Загрузки клиентов: опасные PDF, антивирус, имена файлов."""
import socket
import threading

import pytest

from app import config, files, filescan

PLAIN = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n2 0 obj\n<< /Type /Pages /Kids [] /Count 0 >>\nendobj\ntrailer\n<< /Root 1 0 R >>\n%%EOF"


def _pdf(extra: bytes) -> bytes:
    return (b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog /Pages 2 0 R " + extra + b" >>\nendobj\n"
            b"2 0 obj\n<< /Type /Pages /Kids [] /Count 0 >>\nendobj\ntrailer\n<< /Root 1 0 R >>\n%%EOF")


@pytest.mark.parametrize("extra", [
    b"/OpenAction << /S /JavaScript /JS (app.alert(1)) >>",
    b"/OpenAction << /S /Launch /F (cmd.exe) >>",
    b"/Names << /EmbeddedFiles << >> >>",
    b"/AcroForm << /XFA [] >>",
    b"/OpenAction << /S /J#61vaScript /J#53 (x) >>",  # имена с экранированием
])
def test_active_pdf_rejected(extra):
    assert not filescan.pdf_is_safe(_pdf(extra))
    with pytest.raises(files.UploadError) as e:
        files.save_encrypted("scan-test", "passport.pdf", _pdf(extra))
    assert e.value.code == "unsafe"


def test_plain_pdf_and_staff_upload_accepted():
    assert filescan.pdf_is_safe(PLAIN)
    files.save_encrypted("scan-test", "passport.pdf", PLAIN)
    # готовая виза от сотрудника может быть PDF-формой — её не блокируем (антивирус всё равно смотрит)
    files.save_encrypted("scan-test", "visa.pdf", _pdf(b"/AcroForm << /XFA [] >>"), from_staff=True)


def test_hidden_js_in_compressed_object_stream_rejected():
    from io import BytesIO
    from pypdf import PdfWriter
    from pypdf.generic import DictionaryObject, NameObject, TextStringObject
    w = PdfWriter()
    w.add_blank_page(100, 100)
    w._root_object[NameObject("/OpenAction")] = w._add_object(DictionaryObject({
        NameObject("/S"): NameObject("/JavaScript"), NameObject("/JS"): TextStringObject("app.alert(1)")}))
    w.compress_identical_objects()
    buf = BytesIO()
    w.write(buf)
    assert not filescan.pdf_is_safe(buf.getvalue())


def test_clean_name_strips_bidi_and_control():
    assert files.clean_name("evil\u202egnp.exe") == "evil_gnp.exe"
    assert files.clean_name("a/b\\c\x00.pdf") == "a_b_c_.pdf"
    assert files.clean_name("") == "document"


def _fake_clamd(reply: bytes):
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)

    def run():
        conn, _ = srv.accept()
        buf = b""
        while not buf.endswith(b"\0\0\0\0"):
            part = conn.recv(65536)
            if not part:
                break
            buf += part
        conn.sendall(reply)
        conn.close()
        srv.close()
    threading.Thread(target=run, daemon=True).start()
    return srv.getsockname()[1]


def test_clamav_found_and_unavailable(monkeypatch):
    monkeypatch.setattr(config, "CLAMAV_HOST", "127.0.0.1")
    monkeypatch.setattr(config, "CLAMAV_PORT", _fake_clamd(b"stream: Eicar-Signature FOUND\0"))
    with pytest.raises(filescan.ScanError) as e:
        filescan.clamav_scan(b"X5O!P%@AP")
    assert e.value.code == "infected"
    monkeypatch.setattr(config, "CLAMAV_PORT", _fake_clamd(b"stream: OK\0"))
    filescan.clamav_scan(b"fine")
    s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
    monkeypatch.setattr(config, "CLAMAV_PORT", port)  # никто не слушает
    with pytest.raises(filescan.ScanError) as e:
        filescan.clamav_scan(b"fine")
    assert e.value.code == "scan_unavailable"
