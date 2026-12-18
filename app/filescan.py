"""Проверка загруженных клиентами файлов до сохранения.

Сервер файлы не открывает и не запускает: они лежат зашифрованными и отдаются только как скачивание.
Риск — у сотрудника, который откроет файл на офисном компьютере (вредоносный PDF в Acrobat).
Поэтому:
1. PDF с активным содержимым (JavaScript, запуск программ, вложенные файлы, XFA, Flash) не принимаем.
   Сканы паспортов, справки и выписки такого не содержат.
2. Если задан CLAMAV_HOST, файл проверяет антивирус ClamAV (clamd). Недоступный антивирус = отказ
   в загрузке (fail closed), чтобы непроверенный файл не попал к сотруднику.
"""
import io
import logging
import re
import socket
import struct

from . import config

log = logging.getLogger("visumcenter.filescan")

# Имена PDF, которые означают выполнение кода, запуск программ или спрятанные файлы
_DANGER_NAMES = {"/JavaScript", "/JS", "/Launch", "/EmbeddedFile", "/EmbeddedFiles", "/RichMedia", "/XFA",
                 "/ImportData"}
_DANGER_ACTIONS = {"/JavaScript", "/Launch", "/ImportData", "/RichMediaExecute", "/GoToE"}
_RAW = re.compile(rb"/(JavaScript|JS|Launch|EmbeddedFiles?|RichMedia|XFA|ImportData)(?![A-Za-z0-9])")
_HEX_NAME = re.compile(rb"#([0-9A-Fa-f]{2})")
MAX_OBJECTS = 50000


class ScanError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def _raw_check(data: bytes) -> bool:
    # имена в PDF можно записать как /J#61vaScript — раскрываем такие экранирования
    normalized = _HEX_NAME.sub(lambda m: bytes([int(m.group(1), 16)]), data)
    return _RAW.search(normalized) is None


def _deep_check(data: bytes) -> bool:
    """Разобрать PDF (в том числе сжатые объектные потоки, где имена не видны в сырых байтах)."""
    from pypdf import PdfReader
    from pypdf.generic import DictionaryObject, IndirectObject

    reader = PdfReader(io.BytesIO(data), strict=False)
    if reader.is_encrypted and not reader.decrypt(""):
        return False  # под паролем — проверить нельзя
    ids = set()
    for gen, table in reader.xref.items():
        ids.update((num, gen) for num in table)
    ids.update((num, 0) for num in getattr(reader, "xref_objStm", {}))
    for n, (num, gen) in enumerate(ids):
        if n > MAX_OBJECTS:
            return False
        try:
            obj = reader.get_object(IndirectObject(num, gen, reader))
        except Exception:  # битый объект — пропускаем, сырые байты уже проверены
            continue
        if isinstance(obj, DictionaryObject):
            if _DANGER_NAMES & set(obj.keys()):
                return False
            if str(obj.get("/S", "")) in _DANGER_ACTIONS or str(obj.get("/Type", "")) == "/EmbeddedFile":
                return False
    return True


def pdf_is_safe(data: bytes) -> bool:
    if not _raw_check(data):
        return False
    try:
        return _deep_check(data)
    except Exception as exc:
        # Сканеры и телефоны часто пишут слегка битые PDF; сырые байты уже проверены выше
        log.info("PDF не удалось разобрать, остаётся проверка байтов: %s", exc)
        return True


def clamav_scan(data: bytes) -> None:
    """Проверка через clamd (команда INSTREAM). Ничего не делает, если CLAMAV_HOST не задан."""
    if not config.CLAMAV_HOST:
        return
    try:
        with socket.create_connection((config.CLAMAV_HOST, config.CLAMAV_PORT), timeout=30) as s:
            s.sendall(b"zINSTREAM\0")
            for i in range(0, len(data), 64 * 1024):
                chunk = data[i:i + 64 * 1024]
                s.sendall(struct.pack(">I", len(chunk)) + chunk)
            s.sendall(struct.pack(">I", 0))
            reply = b""
            while not reply.endswith(b"\0"):
                part = s.recv(4096)
                if not part:
                    break
                reply += part
    except OSError as exc:
        log.error("ClamAV недоступен: %s", exc)
        raise ScanError("scan_unavailable")
    text = reply.rstrip(b"\0").decode(errors="replace")
    if text.endswith("FOUND"):
        log.warning("ClamAV нашёл угрозу: %s", text)
        raise ScanError("infected")
    if not text.endswith("OK"):
        log.error("ClamAV ответил ошибкой: %s", text)
        raise ScanError("scan_unavailable")


def check_upload(ext: str, data: bytes, strict_pdf: bool = True) -> None:
    if ext == "pdf" and strict_pdf and not pdf_is_safe(data):
        raise ScanError("unsafe")
    clamav_scan(data)
