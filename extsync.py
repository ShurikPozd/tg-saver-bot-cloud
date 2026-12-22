"""Общее состояние расширений для нескольких компьютеров. У каждого — своя настройка и свой rev:
«Сводка комментариев YouTube» (без app) — очередь «посмотреть потом», где остановились, заметки;
«Сборщик вкладок» (?app=tab-collector) — его список ссылок.

Бот ничего не сливает: он хранит одно сжатое состояние и его отпечаток (rev). Сливает
расширение (у YouTube — pcsync-core.js), а бот следит, чтобы никто не затёр чужое изменение: записать
можно, только назвав отпечаток, который у бота сейчас (base). Не совпал — ответ 409 вместе
со свежим состоянием, расширение сольёт его со своим и повторит.

Настройки `ext_sync…` попадают в копию архива вместе с остальными. Откатилась или пропала —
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

SETTING = "ext_sync"                  # «Сводка комментариев YouTube»
TAB_COLLECTOR = "tab-collector"
# приложение → (настройка в базе, обязательный объект внутри состояния)
APPS = {
    "": (SETTING, "q"),
    TAB_COLLECTOR: ("ext_sync_tab_collector", "items"),
}
MAX_BODY = 2 * 1024 * 1024            # сжатое состояние
MAX_UNPACKED = 30 * 1024 * 1024
GZIP_MAGIC = b"\x1f\x8b"


def app_of(query) -> str | None:
    """Чьё состояние: "" — YouTube (параметра app нет), "tab-collector" или None — такого не знаем.
    Незнакомое имя — отказ, а не «считаем YouTube»: иначе чужой список лёг бы в чужую настройку."""
    if "app" not in query:
        return ""
    app = str(query.get("app") or "").strip().lower()
    return app if app and app in APPS else None


def check_body(raw: bytes, app: str = "") -> str | None:
    """Причина отказа или None: внутри gzip — JSON-объект версии 1 с полем этого приложения."""
    if not raw.startswith(GZIP_MAGIC):
        return "ожидается gzip"
    try:
        data = gzip.GzipFile(fileobj=io.BytesIO(raw)).read(MAX_UNPACKED + 1)
        if len(data) > MAX_UNPACKED:
            return "слишком большое состояние"
        d = json.loads(data.decode("utf-8"))
    except Exception:
        return "состояние не читается"
    if not isinstance(d, dict) or d.get("v") != 1 or not isinstance(d.get(APPS[app][1]), dict):
        return "неизвестный вид состояния"
    return None


def load(app: str = "") -> dict:
    """{rev, at, data} — data в base64; пусто — {rev: ""}."""
    try:
        d = json.loads(db.get_setting(APPS[app][0], "") or "null")
    except Exception:
        d = None
    if isinstance(d, dict) and d.get("rev") and isinstance(d.get("data"), str):
        return d
    return {"rev": "", "at": 0, "data": ""}


def pull(have: str, app: str = "") -> dict:
    """Ответ «что нового»: состояние — только если у компьютера не оно."""
    cur = load(app)
    out = {"ok": True, "rev": cur["rev"]}
    if cur["rev"] and cur["rev"] != have:
        out["state"] = cur["data"]
    return out


def push(base: str, raw: bytes, now: float | None = None, app: str = "") -> tuple[dict, int]:
    """Записать новое состояние поверх base. → (ответ, код); 409 — у бота уже другое."""
    cur = load(app)
    if cur["rev"] != base:
        out = {"error": "Состояние уже изменилось", "code": "conflict", "rev": cur["rev"]}
        if cur["rev"]:
            out["state"] = cur["data"]
        return out, 409
    rev = hashlib.sha256(raw).hexdigest()[:24]
    db.set_setting(APPS[app][0], json.dumps({
        "rev": rev, "at": int(now or time.time()), "data": base64.b64encode(raw).decode("ascii"),
    }, separators=(",", ":")))
    return {"ok": True, "rev": rev}, 200
