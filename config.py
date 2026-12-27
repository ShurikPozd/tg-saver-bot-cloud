import os
from dotenv import load_dotenv

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN")
DB_PATH = os.getenv("DB_PATH", os.path.join("data", "saved_items.db"))
SESSION_FILE = os.getenv("SESSION_FILE", os.path.join("data", "saver.session"))
BOT_PROXY = os.getenv("BOT_PROXY", "").strip() or None

GROQ_API_KEY = os.getenv("GROQ_API_KEY", "").strip()
GROQ_BASE_URL = os.getenv("GROQ_BASE_URL", "https://api.groq.com/openai/v1").rstrip("/")


def _normalize_groq_model(name: str) -> str:
    # на аккаунте модели называется qwen/qwen3.8-27b, а в конфиге где-то
    # зашит битый id qwen/qwen3.6-27b (Groq отдаёт 404) — самолечение
    if "qwen3.6" in name:
        return name.replace("qwen3.6", "qwen3.8")
    return name


GROQ_MODEL = _normalize_groq_model(os.getenv("GROQ_MODEL", "qwen/qwen3.8-27b"))
GROQ_VISION_MODEL = _normalize_groq_model(os.getenv("GROQ_VISION_MODEL", GROQ_MODEL))
GROQ_STT_MODEL = os.getenv("GROQ_STT_MODEL", "whisper-large-v3-turbo")
# Модель для текстовой категоризации постов (по умолчанию = GROQ_MODEL) и запасная
# на случай лимита токенов: у Groq лимиты считаются на каждую модель отдельно.
GROQ_CATEGORIZE_MODEL = os.getenv("GROQ_CATEGORIZE_MODEL", "").strip() or GROQ_MODEL
GROQ_FALLBACK_MODEL = os.getenv("GROQ_FALLBACK_MODEL", "openai/gpt-oss-120b").strip() or None
# Запасная модель Groq для расширения (/api/chat), когда у основной кончился запас
# (суточный лимит или минутное окно). Своя, а не GROQ_FALLBACK_MODEL: запас 120b нужен
# постам архива, а у 20b он отдельный и почти не тратится.
EXT_FALLBACK_MODEL = os.getenv("EXT_FALLBACK_MODEL", "openai/gpt-oss-20b").strip() or None
GROQ_PROXY = os.getenv("GROQ_PROXY", "").strip() or None
GROQ_TIMEOUT_SEC = int(os.getenv("GROQ_TIMEOUT_SEC") or 300)

# Cloudflare Workers AI — бесплатный запасной ИИ (10 000 «нейронов» в сутки без карты,
# сброс в 00:00 UTC). Включается, когда у обеих моделей Groq кончился запас.
# Ключи: dash.cloudflare.com → AI → Workers AI → Use REST API.
CF_ACCOUNT_ID = os.getenv("CF_ACCOUNT_ID", "").strip()
CF_API_TOKEN = os.getenv("CF_API_TOKEN", "").strip()
CF_TEXT_MODEL = os.getenv("CF_TEXT_MODEL", "@cf/google/gemma-4-26b-a4b-it").strip()  # qwen3-30b сняли 2026-11-20
# Та же qwen, что и на Groq, — по качеству лучшая из бесплатных на Cloudflare, но дорогая
# (~100–350 нейронов на запрос): берём первой, пока за сутки не ушло CF_QUALITY_NEURONS,
# дальше — дешёвая CF_TEXT_MODEL. Пустая строка — не использовать.
CF_QUALITY_MODEL = os.getenv("CF_QUALITY_MODEL", "@cf/qwen/qwen3.8-27b").strip()
CF_QUALITY_NEURONS = int(os.getenv("CF_QUALITY_NEURONS") or 5000)
# «Точнее» в переводе слова (расширение YouTube, /api/word): той же qwen, но из своей доли —
# слова не съедают запас сводок. Слово стоит 25–40 нейронов, то есть 1000 — это 25–40 слов в сутки.
CF_WORD_NEURONS = int(os.getenv("CF_WORD_NEURONS") or 1000)
CF_VISION_MODEL = os.getenv("CF_VISION_MODEL", "@cf/meta/llama-4-scout-17b-16e-instruct").strip()

API_ID = int(os.getenv("API_ID") or 0)
API_HASH = os.getenv("API_HASH", "")

# --- Транспорт Telegram (Telethon). Приоритет: SOCKS > MTProxy > прямое соединение.
# TG_TRANSPORT: "socks" — через SOCKS5 TG_SOCKS_HOST:TG_SOCKS_PORT (xray, как у ботов hh/demo);
#               "mtproxy" — через MTProxy MT_PROXY_SECRET (резерв на случай смерти SOCKS-контура);
#               пусто/"direct" — напрямую (Render/зарубежный хост).
TG_TRANSPORT = (os.getenv("TG_TRANSPORT", "").strip() or "socks").lower()
TG_SOCKS_HOST = os.getenv("TG_SOCKS_HOST", "").strip() or None
TG_SOCKS_PORT = int(os.getenv("TG_SOCKS_PORT") or 10808)

# MTProxy-контур: используется только при TG_TRANSPORT=mtproxy. На локальной машине
# это 127.0.0.1:1080 (TgWsProxy.exe), на зарубежном хосте (Render) — пусто.
MT_PROXY_HOST = os.getenv("MT_PROXY_HOST", "").strip()
MT_PROXY_PORT = int(os.getenv("MT_PROXY_PORT") or 1080)
MT_PROXY_SECRET = os.getenv("MT_PROXY_SECRET", "").strip() or None

# HTTP-порт для health-чека (Render прокидывает PORT). 0 — сервер не поднимается.
HTTP_PORT = int(os.getenv("PORT") or os.getenv("HTTP_PORT") or 0)

# Владелец бота (числовой user_id) — запасной для бэкапов на эфемерном диске.
OWNER_ID = os.getenv("OWNER_ID", "").strip()

# Seed-файл экспорта БД (JSON) для первого запуска, когда БД пуста.
SEED_FILE = os.getenv("SEED_FILE", "tg_saver_seed.json")

# Приватный канал-хранилище снимков экспорта: сюда бот кладёт копии.
# ВНИМАНИЕ: читать историю канала бот НЕ может (GetHistoryRequest запрещён для ботов),
# поэтому канал работает только как «копилка», а восстановление идёт через GitHub-синк.
BACKUP_CHANNEL_ID = int(os.getenv("BACKUP_CHANNEL_ID", "0") or 0) or None

# GitHub-синхронизация: при каждом бэкапе бот пушит свежий экспорт в репозиторий,
# а при потере БД сам скачивает его обратно. Это единственный автоматический способ
# пережить полное обнуление диска (без чтения истории, которое ботам запрещено).
GITHUB_TOKEN = os.getenv("GITHUB_TOKEN", "").strip() or None
GITHUB_REPO = os.getenv("GITHUB_REPO", "ShurikPozd/tg-saver-backups").strip()
GITHUB_BRANCH = os.getenv("GITHUB_BRANCH", "main").strip()
GITHUB_PATH = os.getenv("GITHUB_PATH", "backups").strip().strip("/")

# Прокси-эндпоинт /api/chat для расширений/внешних клиентов (например «Сводка комментариев YouTube»).
# Секрет проверяется через hmac.compare_digest по заголовку X-Sec-Token. Если пусто — 403.
EXT_SECRET = os.getenv("EXT_SECRET", "").strip()
# Разрешённые модели для /api/chat (через запятую). По умолчанию — основная модель бота.
EXT_MODELS_ALLOW = [
    m.strip()
    for m in (os.getenv("EXT_MODELS_ALLOW") or GROQ_MODEL).split(",")
    if m.strip()
]

# Потолок размера скачиваемого видео через /api/download (байты). Больше — 413/отказ.
# Render free: RAM/диск ограничены, поэтому тяжёлые видео не наш вариант.
EXT_DL_MAX_BYTES = int(os.getenv("EXT_DL_MAX_BYTES") or 300 * 1024 * 1024)
# Разрешённые качества для /api/download.
EXT_DL_QUALITIES = {
    q.strip()
    for q in (os.getenv("EXT_DL_QUALITIES") or "best,1080,720,480,360").split(",")
    if q.strip()
}