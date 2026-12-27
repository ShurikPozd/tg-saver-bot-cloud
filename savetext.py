"""Выделенный текст со страницы («Сборщик вкладок» → POST /api/save-text) → пост архива.
Чистая логика без Telegram: разбор запроса, подпись «откуда», деление длинного текста.

Как хранится: один пост архива с полным текстом, в конце — подпись со страницей. В чате длинный
текст — несколько сообщений подряд (номер части — в подписи, а не в начале: начало сообщения
сверяется с постом, см. bot._origin_matches), совсем длинный — файлом .txt."""

import re

import savelinks
from savelinks import SOURCE_MARK, split_source
from ytvideo import BadRequest

MAX_BODY = 1536 * 1024
TEXT_MAX = 200_000             # длиннее — не берём (это уже книга, а не отрывок)
ANCHOR_MAX = 4000              # ссылка сразу на место в тексте (#:~:text=…)
MAX_PARTS = 4                  # не больше стольких сообщений подряд, иначе — файлом
AI_TEXT = 1800                 # сколько текста видит ИИ, когда выбирает папку

_CTRL = re.compile(r"[\u0000-\u0008\u000b-\u001f\u007f-\u009f\u200b\u200e\u200f\u2028-\u202e\u2060-\u2069\ufeff]")


class TooLong(BadRequest):
    pass


def u16(s: str) -> int:
    """Длина так, как её считает Telegram: эмодзи — за два знака."""
    return len(s) + sum(1 for c in s if ord(c) > 0xFFFF)


def _head(s: str, room: int) -> str:
    """Самое длинное начало строки, которое Telegram посчитает не длиннее room."""
    if u16(s) <= room:
        return s
    n = min(len(s), room)
    while u16(s[:n]) > room:
        n -= max(1, (u16(s[:n]) - room) // 2)
    return s[:n]


def clean_text(v) -> str:
    """Текст с абзацами и отступами (в отрывке может быть код), без мусора и лишних пустых строк."""
    s = savelinks._str(v).replace("\r\n", "\n").replace("\r", "\n").replace("\u2028", "\n").replace("\u2029", "\n\n")
    s = _CTRL.sub("", s).replace("\u00a0", " ")
    s = s.replace("〔", "[").replace("〕", "]")   # этими скобками бот отделяет распознанное (postctx.AUX_TAG)
    s = "\n".join(line.rstrip() for line in s.split("\n"))
    return re.sub(r"\n{3,}", "\n\n", s).strip()


def parse_request(body) -> dict:
    """{text, url, title, site, anchor}; anchor — та же страница сразу на этом месте или ''."""
    if not isinstance(body, dict):
        raise BadRequest("json object expected")
    if not isinstance(body.get("text"), str):
        raise BadRequest("text required")
    text = clean_text(body["text"])
    if not text.strip():
        raise BadRequest("text required")
    if len(text) > TEXT_MAX:
        raise TooLong(f"text too long (max {TEXT_MAX})")
    it = savelinks.parse_item(body)
    if not it:
        raise BadRequest("invalid url")
    anchor = savelinks._str(body.get("anchor")).strip()
    # только та же страница: подпись не должна вести не туда, куда написано
    if (len(anchor) > ANCHOR_MAX or re.search(r"\s", anchor) or ":~:text=" not in anchor
            or anchor.split("#", 1)[0] != it["url"].split("#", 1)[0]):
        anchor = ""
    title = it["title"] if it["title"] != it["url"][:savelinks.TITLE_MAX] else it["site"]
    return {"text": text, "url": it["url"], "site": it["site"], "anchor": anchor.replace("(", "%28").replace(")", "%29"),
            # квадратные скобки ломают разметку ссылки, когда бот сверяет сообщение с постом
            "title": title.replace("[", "(").replace("]", ")")}


def footer(title: str, url: str, part: str = "") -> str:
    return f"{SOURCE_MARK}{title}{f' · {part}' if part else ''}\n{url}"


def stored_text(q: dict) -> str:
    """Что лежит в архиве: весь текст и подпись."""
    return f"{q['text']}\n\n{footer(q['title'], q['url'])}"


def _cut_at(s: str, room: int) -> int:
    """Где разрезать: по абзацу, строке, предложению, слову — что найдётся во второй половине."""
    head = _head(s, room)
    if len(head) == len(s):
        return len(s)
    low = len(head) // 2
    for rx in (r"\n\n", r"\n", r"[.!?…][»\")]*\s", r"\s"):
        last = None
        for m in re.finditer(rx, head[low:]):
            last = m
        if last:
            return low + last.end()
    return max(1, len(head))


def split_text(text: str, room: int) -> list[str]:
    out, rest = [], text
    while rest:
        n = _cut_at(rest, room)
        piece = rest[:n].strip()
        if piece:
            out.append(piece)
        rest = rest[n:].lstrip("\n")
    return out


def messages(text: str, title: str, url: str) -> list[str]:
    """Сообщения для чата: одно или несколько с «1/3» в подписи. Больше MAX_PARTS — нужен файл."""
    whole = f"{text}\n\n{footer(title, url)}"
    if u16(whole) <= savelinks.MSG_MAX:
        return [whole]
    room = savelinks.MSG_MAX - u16(footer(title, url, "999/999")) - 2
    pieces = split_text(text, room)
    n = len(pieces)
    return [f"{p}\n\n{footer(title, url, f'{k}/{n}' if n > 1 else '')}" for k, p in enumerate(pieces, 1)]


def title_span(message: str, title: str) -> tuple[int, int] | None:
    """Место названия страницы в подписи (в знаках Telegram) — чтобы сделать его ссылкой."""
    at = message.rfind(SOURCE_MARK)
    if at < 0 or not title:
        return None
    return u16(message[: at + len(SOURCE_MARK)]), u16(title)


def file_caption(q: dict) -> str:
    """Подпись к файлу: начало текста и откуда он (до 1024 знаков)."""
    foot = footer(q["title"], q["url"])
    if u16(foot) > savelinks.CAPTION_MAX - 80:      # очень длинный адрес — он есть в самом файле
        foot = f"{SOURCE_MARK}{q['title']}"
    room = min(600, savelinks.CAPTION_MAX - u16(foot) - 3)
    return f"{split_text(q['text'], room)[0]}…\n\n{foot}"


def file_name(title: str) -> str:
    name = re.sub(r'[\\/:*?"<>|\s]+', " ", title).strip(" .")[:60].strip(" .")
    return f"{name or 'Текст'}.txt"


def file_bytes(q: dict) -> bytes:
    return stored_text(q).encode("utf-8-sig")       # с меткой — чтобы кириллицу верно открыл любой просмотрщик


def llm_text(q: dict) -> str:
    """Подсказка ИИ для выбора папки: главное — сам текст."""
    text = q["text"] if len(q["text"]) <= AI_TEXT else q["text"][:AI_TEXT].rstrip() + "…"
    return f"Отрывок текста со страницы «{q['title']}» ({q['site']}).\n\n{text}\n\n{q['url']}"


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip().lower()


def find_saved(q: dict, candidates_fn) -> dict | None:
    """Этот же отрывок с этой же страницы (заголовок мог смениться: счётчик «(12)» и т.п.)."""
    key, want = savelinks.url_key(q["url"]), _norm(q["text"])
    # сам адрес — на случай порта в нём (localhost:3000): в общих кусках его нет
    for row in candidates_fn([*savelinks.search_fragments(q["url"]), q["url"].split("#", 1)[0]]):
        body, src = split_source(row.get("original_text") or "")
        if src and _norm(body) == want and savelinks.url_key(src.rpartition("\n")[2]) == key:
            return row
    return None


def resend_parts(stored: str) -> list[str]:
    """Пост-отрывок, который в чате занял несколько сообщений: все они заново. Иначе — []."""
    body, src = split_source(stored)
    if not src:
        return []
    title, _, url = src[len(SOURCE_MARK):].rpartition("\n")
    parts = messages(body, title, url)
    return parts if len(parts) > 1 else []


def shorten(stored: str, limit: int) -> str:
    """Обрезать для показа; у отрывка подпись «откуда» остаётся."""
    body, src = split_source(stored)
    if len(stored) <= limit or not src or len(src) > limit // 2:
        return stored[:limit]
    return f"{body[:limit - len(src) - 3].rstrip()}…\n\n{src}"
