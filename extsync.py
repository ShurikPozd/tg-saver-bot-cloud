"""Общее состояние «Сводки комментариев YouTube» для нескольких компьютеров: очередь
«посмотреть потом», где остановились, и заметки с таймкодами.

Бот ничего не сливает: он хранит одно сжатое состояние и его отпечаток (rev). Сливает
расширение (pcsync-core.js), а бот следит, чтобы никто не затёр чужое изменение: записать
можно, только назвав отпечаток, который у бота сейчас (base). Не совпал — ответ 409 вместе
со свежим состоянием, расширение сольёт его со своим и повторит.

Настройка `ext_sync` попадает в копию архива вместе с остальными. Откатилась или пропала —
не беда: полное состояние есть у каждого компьютера, он пришлёт своё.
"""

from __future__ import annotations

import base64
import gzip
import hashlib
import io
import json
import time

import database as db

SETTING = "ext_sync"
MAX_BODY = 2 * 1024 * 1024            # сжатое состояние
MAX_UNPACKED = 30 * 1024 * 1024
GZIP_MAGIC = b"\x1f\x8b"


def check_body(raw: bytes) -> str | None:
    """Причина отказа или None: внутри gzip должен быть JSON-объект версии 1."""
    if not raw.startswith(GZIP_MAGIC):
        return "ожидается gzip"
    try:
        data = gzip.GzipFile(fileobj=io.BytesIO(raw)).read(MAX_UNPACKED + 1)
        if len(data) > MAX_UNPACKED:
            return "слишком большое состояние"
        d = json.loads(data.decode("utf-8"))
    except Exception:
        return "состояние не читается"
    if not isinstance(d, dict) or d.get("v") != 1 or not isinstance(d.get("q"), dict):
        return "неизвестный вид состояния"
    return None


def load() -> dict:
    """{rev, at, data} — data в base64; пусто — {rev: ""}."""
    try:
        d = json.loads(db.get_setting(SETTING, "") or "null")
    except Exception:
        d = None
    if isinstance(d, dict) and d.get("rev") and isinstance(d.get("data"), str):
        return d
    return {"rev": "", "at": 0, "data": ""}


def pull(have: str) -> dict:
    """Ответ «что нового»: состояние — только если у компьютера не оно."""
    cur = load()
    out = {"ok": True, "rev": cur["rev"]}
    if cur["rev"] and cur["rev"] != have:
        out["state"] = cur["data"]
    return out


def push(base: str, raw: bytes, now: float | None = None) -> tuple[dict, int]:
    """Записать новое состояние поверх base. → (ответ, код); 409 — у бота уже другое."""
    cur = load()
    if cur["rev"] != base:
        out = {"error": "Состояние уже изменилось", "code": "conflict", "rev": cur["rev"]}
        if cur["rev"]:
            out["state"] = cur["data"]
        return out, 409
    rev = hashlib.sha256(raw).hexdigest()[:24]
    db.set_setting(SETTING, json.dumps({
        "rev": rev, "at": int(now or time.time()), "data": base64.b64encode(raw).decode("ascii"),
    }, separators=(",", ":")))
    return {"ok": True, "rev": rev}, 200
