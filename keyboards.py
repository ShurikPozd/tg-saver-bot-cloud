import hashlib

from telethon import Button

from categorizer import strip_markdown
import pending

# Telegram даёт кнопке всего 64 байта данных, а «fold|Технологии/программирование и ИИ»
# русскими буквами длиннее — папка просто не открывалась («Что-то пошло не так»).
# Длинные данные заменяем коротким ключом, полный текст помним здесь (до перезапуска;
# после — бот попросит открыть папку заново).
LONG_DATA: dict[str, str] = {}
_orig_inline = Button.inline


def _safe_inline(text, data=None, *args, **kwargs):
    raw = data.encode("utf-8") if isinstance(data, str) else data
    if raw and len(raw) > 64:
        key = "h:" + hashlib.sha1(raw).hexdigest()[:24]
        if len(LONG_DATA) > 5000:
            LONG_DATA.clear()
        LONG_DATA[key] = raw.decode("utf-8", "ignore")
        data = key
    return _orig_inline(text, data, *args, **kwargs)   # style/icon из Telethon 1.46 — как есть


Button.inline = staticmethod(_safe_inline)

DEFAULT_TAG_CIRCLES = ["🔴", "🟠", "🟡", "🟢", "🔵", "🟣", "⚪", "⚫"]

REPLY_BUTTONS = {
    "categories": "📂 Папки",
    "stats": "📊 Статистика",
    "search": "🔍 Поиск",
    "help": "❓ Помощь",
    "settings": "⚙️ Настройки",
    "export": "💾 Экспорт",
    "recent": "🕘 Последние",
    "assistant": "🤖 Помощник",
}


def maybe_pending_label() -> str:
    n = pending.total()
    return f"📬 Ждут ответа: {n}" if n else "📭 Вопросов нет"


def main_keyboard():
    """Кнопки у поля ввода — только то, чем пользуются каждый день. «Ждут ответа» появляется, когда бот
    и правда о чём-то спросил; дубли и выгрузка архива — в «🛠 Сервис»."""
    rows = [
        [Button.text(REPLY_BUTTONS["categories"]), Button.text(REPLY_BUTTONS["search"])],
        [Button.text(REPLY_BUTTONS["recent"]), Button.text(REPLY_BUTTONS["assistant"])],
        [Button.text(REPLY_BUTTONS["settings"]), Button.text(REPLY_BUTTONS["help"])],
    ]
    if pending.total():
        rows.insert(0, [Button.text(maybe_pending_label())])
    return rows


# Основной экран — то, что реально переключают; остальное — в «Дополнительно».
SETTINGS_MAIN = [
    ("photo_vision", "🖼️ Распознавать фото и видео"),
    ("audio_vision", "🎙️ Распознавать речь"),
    ("link_enrich", "🔗 Распознавать ссылки"),
    ("quick_actions", "⚡️ Кнопки под новым постом"),
    ("dedup_check", "🔁 Дубли и похожие картинки"),
    ("auto_apply", "⚡ Сортировать без вопросов"),
    ("night_recat", "🌙 Ночью доразбирать непонятное"),
    ("cleanup_monthly", "🧹 Уборка архива раз в месяц"),
    ("auto_lock", "🔒 Не трогать то, что я поправил"),
]
SETTINGS_MORE = [
    ("weekly_cleanup", "🤖 Порядок в папках раз в неделю"),
    ("article_text", "📄 Сохранять текст статей"),
    ("link_check", "🪦 Проверять, живы ли ссылки"),
    ("cleanup_empty", "🧹 Чистить пустые папки"),
    ("subfolders_enabled", "🧩 Подпапки"),
    ("subfolders_in_auto", "🧩 Подпапки в авто-порядке"),
    ("lock_move", "🔒 Замок при перемещении"),
    ("lock_rename", "🔒 Замок при переименовании"),
    ("lock_create", "🔒 Замок при создании"),
    ("backup_tg_daily", "🗄 Ежедневная копия"),
    ("weekly_file", "💾 Файл архива по воскресеньям"),
    ("media_copy", "📦 Копия фото и видео в канал"),
    ("auto_recover_posts", "🔄 Авто-восстановление"),
    ("auto_heal_broken", "🗑 Авто-лечение битых"),
]
SETTINGS_MORE_KEYS = {k for k, _ in SETTINGS_MORE} | {"auto_order_posts", "subfolders_min", "backup_every_posts"}


def settings_keyboard(state: dict, page: str = "main"):
    def toggle(key: str, label: str):
        val = "Вкл" if state.get(key) == "1" else "Выкл"
        return [Button.inline(f"{label}: {val}", data=f"settoggle|{key}")]

    def cycle(key: str, label: str):
        return [
            Button.inline("◀️", data=f"setcycle|{key}|down"),
            Button.inline(label, data="noop"),
            Button.inline("▶️", data=f"setcycle|{key}|up"),
        ]

    rows = []
    if page == "more":
        for key, label in SETTINGS_MORE:
            rows.append(toggle(key, label))
        ao = state.get("auto_order_posts", "10")
        rows.append(cycle("auto_order_posts", "⚡️ Авто-порядок: " + ("выкл" if ao in ("", "0") else f"каждые {ao}")))
        rows.append(cycle("subfolders_min", f"🧩 Мин. в подпапке: {state.get('subfolders_min', '5')}"))
        bpe = state.get("backup_every_posts", "5")
        rows.append(cycle("backup_every_posts", "🗄 Копия: " + ("выкл" if bpe in ("", "0") else f"каждые {bpe} постов")))
        rows.append([Button.inline("◀️ Основные настройки", data="settings_main")])
        return rows
    for key, label in SETTINGS_MAIN:
        rows.append(toggle(key, label))
    rows.append([Button.inline("⚙️ Дополнительно", data="settings_more"), Button.inline("📊 Лимиты ИИ", data="ai_limits")])
    return rows


def root_categories_keyboard(tree: list[dict]):
    rows = []
    try:
        n = pending.total()
    except Exception:
        n = 0
    if n:
        rows.append([Button.inline(f"📬 Ждут ответа: {n}", data="pend_list")])
    try:
        import database as _db
        nf = len(_db.favorites())
    except Exception:
        nf = 0
    top = []
    if nf:
        top.append(Button.inline(f"⭐ Избранное ({nf})", data="favlist:0"))
    try:
        import json as _json
        nc = len(_json.loads(_db.get_setting("collections", "{}") or "{}"))
    except Exception:
        nc = 0
    if nc:
        top.append(Button.inline(f"🧩 Подборки ({nc})", data="colls"))
    if top:
        rows.append(top)
    for node in tree:
        tags = _tags_prefix(node.get("tags"))
        if node["type"] == "folder":
            lock = "🔒 " if node.get("locked") else ""
            thematic = theme_icon(node["path"], "")
            prefix = f"📁 {thematic}" if thematic else "📁"
            rows.append(
                [Button.inline(f"{tags}{prefix} {lock}{node['path']} ({node['count']})", data=f"fold|{node['path']}")]
            )
        else:
            emoji = theme_icon(node["category"], "📦")
            lock = "🔒 " if node["locked"] else ""
            rows.append(
                [
                    Button.inline(
                        f"{tags}📁 {emoji} {lock}{node['category']} ({node['count']})", data=f"cat:{node['category']}"
                    )
                ]
            )
    # под списком — только частое; редкое и служебное живёт в «🛠 Сервис»
    rows.append([Button.inline("🤖 Помощник: навести порядок, перенести, переименовать", data="assistant")])
    rows.append([Button.inline("➕ Папка", data="addcat|"), Button.inline("☑️ Выбрать", data="cf_selmode|")])
    rows.append([Button.inline("🗑 Корзина", data="trash_list"), Button.inline("🛠 Сервис", data="service")])
    return rows


def _n(n: int) -> str:
    return f" ({n})" if n else ""


def service_keyboard(new: int = 0, reminders: int = 0, shares: int = 0):
    """Главное; редкое — за «⋯ Ещё» (more_keyboard)."""
    return [
        [Button.inline("📚 Архив с картинками", data="webarchive"), Button.inline("❓ Спросить архив", data="ask")],
        [Button.inline("🤖 Помощник", data="svc_assist"), Button.inline(f"⏰ Напоминания{_n(reminders)}", data="reminders")],
        [Button.inline("🧩 Подборки", data="colls"), Button.inline("🏷 Теги", data="tags_section")],
        [Button.inline("🔁 Дубли", data="dupv"), Button.inline("🧹 Уборка архива", data="cleanup")],
        [Button.inline("📌 Кнопка для браузера", data="clipinfo"), Button.inline("⋯ Ещё", data="svc_more")],
        [Button.inline("◀️ К папкам", data="back_to_cats")],
    ]


def more_keyboard(new: int = 0, shares: int = 0):
    return [
        [Button.inline(f"📥 Разобрать новое{_n(new)}", data="unseen"), Button.inline("📅 Календарь", data="cal:")],
        [Button.inline("🏷 Темы", data="topics:0"), Button.inline("📊 Статистика", data="svc_stats")],
        [Button.inline("🗂 Порядок в папках", data="svc_order"), Button.inline("📡 Правила каналов", data="chrules")],
        [Button.inline(f"🔗 Мои ссылки{_n(shares)}", data="shares"), Button.inline("🔒 Заблокированные", data="locked_list")],
        [Button.inline("💾 Скачать архив", data="export"), Button.inline("🔋 Лимиты ИИ", data="ai_limits|svc")],
        [Button.inline("ℹ️ Про кнопки", data="btn_help"), Button.inline("◀️ Сервис", data="service")],
    ]


def order_keyboard():
    return [
        [Button.inline("🤖 Помощник: «наведи порядок»", data="svc_assist")],
        [Button.inline("🧲 Собрать мелкие", data="compact"), Button.inline("🧩 Выделить подпапки", data="subfolders_preview")],
        [Button.inline("⚡ Авто-порядок", data="auto_order"), Button.inline("🔀 Объединить папки", data="merge")],
        [Button.inline("🔁 Перераспознать…", data="recatall"), Button.inline("◀️ Назад", data="service")],
    ]


TWIN_PREVIEW = 8   # сколько постов самой папки показывать прямо на её странице


def folder_page_keyboard(node: dict, parent_path: str = "", twin: str | None = None,
                         twin_items: list | None = None, twin_total: int = 0):
    """Страница папки. Для пользователя всё — папки: если у папки есть одноимённая
    «категория» с постами (twin), её посты показываются прямо здесь, а сама она
    отдельной подпапкой не рисуется («Технологии» внутри «Технологии»)."""
    rows = []
    for child in node["children"]:
        if twin and child["type"] == "cat" and child["category"] == twin:
            continue
        tags = _tags_prefix(child.get("tags"))
        if child["type"] == "folder":
            lock = "🔒 " if child.get("locked") else ""
            thematic = theme_icon(child["name"], "")
            prefix = f"📁 {thematic}" if thematic else "📁"
            rows.append(
                [Button.inline(f"{tags}{prefix} {lock}{child['name']} ({child['count']})", data=f"fold|{child['path']}")]
            )
        else:
            emoji = theme_icon(child["category"], "📦")
            lock = "🔒 " if child["locked"] else ""
            rows.append(
                [Button.inline(f"{tags}📁 {emoji} {lock}{child['category']} ({child['count']})", data=f"cat:{child['category']}")]
            )
    if twin and twin_total:
        rows.append([Button.inline(f"📄 Посты в этой папке: {twin_total}", data=f"cat:{twin}")])
        rows += _items_rows((twin_items or [])[:TWIN_PREVIEW], twin, 0, 1)
        if twin_total > TWIN_PREVIEW:
            rows.append([Button.inline(f"📄 Все {twin_total} постов →", data=f"cat:{twin}")])
    rows.append([Button.inline("➕ Подпапка", data=f"addcat|{node['path']}"),
                 Button.inline("☑️ Выбрать", data=f"cf_selmode|{node['path']}")])
    rows.append([Button.inline("⋯ Изменить папку", data=f"fmore|{node['path']}")])
    if parent_path:
        rows.append([Button.inline("◀️ Назад", data=f"fold|{parent_path}"), Button.inline("🏠 В начало", data="fold|")])
    else:
        rows.append([Button.inline("◀️ Назад", data="fold|")])
    return rows


def folder_more_keyboard(path: str, private: bool = False, own: str | None = None):
    btns = [Button.inline("✏️ Переименовать", data=f"renfolder|{path}"), Button.inline("📂 Переместить", data=f"mvfolder|{path}"),
            Button.inline("🏷 Теги папки", data=f"ftag|{path}"), Button.inline("🔗 Поделиться", data=f"share|{path}"),
            Button.inline("📤 Выгрузить в файл", data=f"xpf|{path}"), Button.inline("🗑 Удалить папку", data=f"folddel|{path}")]
    if private:
        btns.append(Button.inline("🔓 Не личная", data=f"pvdel|{path}"))
    note = [[Button.inline("📝 Что сюда класть", data=f"fnote|{own}")]] if own else []
    return note + _pairs(btns) + [[Button.inline("◀️ Назад", data=f"fold|{path}")]]


def category_more_keyboard(category: str, locked: bool = False):
    btns = [Button.inline("✏️ Переименовать", data=f"rencat|{category}"), Button.inline("📂 Переместить", data=f"mvcat|{category}"),
            Button.inline("➕ Подпапка", data=f"subcat|{category}"), Button.inline("🏷 Теги", data=f"ctag|{category}"),
            Button.inline("🔗 Поделиться", data=f"sharec|{category}"), Button.inline("📤 Выгрузить в файл", data=f"xpc|{category}"),
            Button.inline("🎨 Сменить иконку", data=f"caticon:{category}"),
            Button.inline("🔁 Перераспознать все", data=f"recatcat|{category}")]
    if not locked:
        btns.append(Button.inline("🔒 Заблокировать", data=f"catlock|{category}"))
    btns.append(Button.inline("🗑 Удалить папку", data=f"catdel:{category}"))
    return ([[Button.inline("📝 Что сюда класть", data=f"fnote|{category}")]] + _pairs(btns)
            + [[Button.inline("◀️ Назад", data=f"cat:{category}")]])


PICK_MAX = 90   # Telegram принимает не больше 100 кнопок в сообщении


def pick_folder_keyboard(tree: list[dict], path: str, nav, pick, back: str, skip: str | None = None, suggest=()):
    """Выбор папки по уровням: сначала верхние, внутри — их подпапки. Раньше был один список всех
    папок, и когда их стало больше ста, Telegram такое сообщение не принимал.
    nav(путь), pick(категория) → данные кнопки; suggest — подходящие папки, показываются первыми."""
    nodes = tree
    for seg in [s for s in path.split("/") if s]:
        node = next((n for n in nodes if n["type"] == "folder" and n["name"] == seg), None)
        if not node:
            nodes = []
            break
        nodes = node["children"]
    last = path.rpartition("/")[2]
    rows = []
    if not path:
        rows += [[Button.inline(f"💡 {theme_icon(c, '📦')} {c}", data=pick(c))] for c in suggest]
    twin = next((n for n in nodes if path and n["type"] == "cat" and n["category"] == last), None)
    if twin and not twin["locked"] and last != skip:
        rows.append([Button.inline(f"✅ Прямо в «{last}» ({twin['count']})", data=pick(last))])
    for n in nodes:
        if n is twin:
            continue
        if n["type"] == "folder":
            only = [x for x in n["children"] if x["type"] == "cat"] if len(n["children"]) == 1 else []
            if only and only[0]["category"] == n["name"]:     # в папке только её же посты — лишний шаг не нужен
                n = only[0]
            elif n["count"]:
                rows.append([Button.inline(f"📁 {theme_icon(n['path'], '')} {n['name']} ({n['count']}) ›", data=nav(n["path"]))])
                continue
            else:
                continue
        if not n["locked"] and n["category"] != skip:
            rows.append([Button.inline(f"{theme_icon(n['category'], '📦')} {n['category']} ({n['count']})", data=pick(n["category"]))])
    rows = rows[:PICK_MAX]
    if path:
        rows.append([Button.inline("◀️ Назад", data=nav(path.rpartition("/")[0]))])
    else:
        rows.append([Button.inline("◀️ Назад", data=back)])
    return rows


def _items_rows(items: list[dict], category: str, page: int, total_pages: int, selection=None):
    ids_sel = selection.get("ids", set()) if selection is not None else set()
    cat_emoji = theme_icon(category, "")
    rows = []
    for item in items:
        tags = _tags_prefix(item.get("tags"))
        emoji = cat_emoji or content_emoji(item["content_type"])
        if item.get("new"):
            emoji = "🆕" + emoji
        lock = " 🔒" if item.get("locked") else ""
        text = strip_markdown(item["summary"])
        text = text[:50] + ("..." if len(text) > 50 else "")
        if selection is not None:
            mark = "☑️" if str(item["id"]) in ids_sel else "⬜️"
            rows.append([Button.inline(f"{mark} {tags}{text}", data=f"sel|{category}|{item['id']}")])
        else:
            rows.append([Button.inline(f"{tags}{emoji} {lock} {text}", data=f"view:{item['id']}")])
    return rows


def items_keyboard(items: list[dict], category: str, page: int, total_pages: int, selection=None, category_locked: bool = False, folder_path: str = ""):
    rows = _items_rows(items, category, page, total_pages, selection)

    nav = []
    if page > 0:
        nav.append(Button.inline("⬅️", data=f"page:{category}|{page - 1}"))
    if page < total_pages - 1:
        nav.append(Button.inline("➡️", data=f"page:{category}|{page + 1}"))
    if nav:
        rows.append(nav)

    if selection is not None:
        rows.append(
            [
                Button.inline("🔁 Перераспознать", data=f"selrecat|{category}"),
                Button.inline("📂 Переместить", data=f"selmv|{category}"),
                Button.inline("✍️ Уточнить", data=f"selclarify|{category}"),
            ]
        )
        rows.append(
            [
                Button.inline("🗑 Удалить", data=f"seldel|{category}"),
                Button.inline("🏷 Теги", data=f"seltags|{category}"),
                Button.inline("👌 Готово", data=f"selclear|{category}"),
            ]
        )
    else:
        rows.append(([Button.inline("🔓 Разблокировать", data=f"catlock|{category}")] if category_locked else [])
                    + [Button.inline("☑️ Выбрать посты", data=f"selmode|{category}"),
                       Button.inline("⋯ Изменить папку", data=f"cmore|{category}")])

    if folder_path:
        rows.append([Button.inline("◀️ Назад", data=f"fold|{folder_path}"), Button.inline("🏠 В начало", data="back_to_cats")])
    else:
        rows.append([Button.inline("◀️ Назад", data="back_to_cats")])
    return rows


def cf_choice_keyboard(nodes: list[dict], selected: set, root: str):
    rows = []
    for node in nodes:
        key = f"cat|{node['category']}" if node["type"] == "cat" else f"fold|{node['path']}"
        mark = "☑️ " if key in selected else "⬜️ "
        if node["type"] == "folder":
            rows.append([Button.inline(f"{mark}📁 {node['path']} ({node['count']})", data=f"cf_tog|{root}|{key}")])
        else:
            emoji = theme_icon(node["category"], "📦")
            lock = " 🔒" if node.get("locked") else ""
            rows.append([Button.inline(f"{mark}{emoji} {node['category']}{lock} ({node['count']})", data=f"cf_tog|{root}|{key}")])
    rows.append(
        [
            Button.inline("☑️ Выбрать всё", data=f"cf_selall|{root}"),
            Button.inline("⬜️ Снять всё", data=f"cf_selnone|{root}"),
        ]
    )
    rows.append(
        [
            Button.inline("🗑 Удалить выбранные", data=f"cf_del|{root}"),
            Button.inline("🏷 Теги выбранных", data=f"cf_tags|{root}"),
        ]
    )
    rows.append([Button.inline("👌 Готово", data=f"cf_back|{root}")])
    return rows


def collections_with(item_id: int) -> int:
    """В скольких 🧩 подборках лежит пост (setting collections)."""
    try:
        import json as _json
        import database as _db
        d = _json.loads(_db.get_setting("collections", "{}") or "{}")
        return sum(1 for c in d.values() if isinstance(c, dict) and item_id in (c.get("ids") or []))
    except Exception:
        return 0


def view_keyboard(item_id: int, category: str, locked: bool = False, remind: str | None = None,
                  article: bool = False, fav: bool = False, foreign: bool = False):
    return [
        [Button.inline("⭐ В избранном · убрать" if fav else "☆ В избранное", data=f"fav:{item_id}"),
         Button.inline("🏷 Теги", data=f"itag:{item_id}")],
        [Button.inline("📂 Переместить", data=f"move:{item_id}"),
         Button.inline("✏️ Переименовать", data=f"renitem:{item_id}")],
        [Button.inline(f"⏰ {remind} · отменить" if remind else "⏰ Напомнить",
                       data=f"remdel:{item_id}" if remind else f"remind:{item_id}"),
         Button.inline("🗑 Удалить", data=f"del:{item_id}")],
        *([[Button.inline("📄 Текст статьи", data=f"art:{item_id}"),
            Button.inline("🧠 Кратко по-русски", data=f"artb:{item_id}")]] if article else []),
        # замок мешает и переносу, и удалению — пока он стоит, снять его можно прямо здесь
        ([Button.inline("🔓 Разблокировать", data=f"itemlock:{item_id}")] if locked
         else [Button.inline("📨 Переслать себе", data=f"forward:{item_id}")])
        + [Button.inline("⋯ Ещё", data=f"imore:{item_id}")],
        [Button.inline("◀️ Назад", data=f"back_to_cat:{category}"),
         Button.inline("🏠 В начало", data="back_to_cats")],
    ]


def _pairs(btns: list) -> list:
    return [btns[i:i + 2] for i in range(0, len(btns), 2)]


def item_more_keyboard(item_id: int, locked: bool = False, foreign: bool = False):
    """Редкие действия с постом — за кнопкой «⋯ Ещё» в карточке."""
    ncol = collections_with(item_id)
    btns = [Button.inline("📝 Заметка", data=f"cmt:{item_id}"),
            Button.inline(f"🧩 В подборках: {ncol}" if ncol else "🧩 В подборку", data=f"colpick:{item_id}"),
            Button.inline("✍️ Подсказать, о чём пост", data=f"clarifyv:{item_id}"),
            Button.inline("🔁 Перераспознать", data=f"recat:{item_id}"),
            Button.inline("🖼 Похожие", data=f"simi:{item_id}"),
            Button.inline("👁 Что увидел ИИ", data=f"aiview:{item_id}"),
            Button.inline("📜 История", data=f"hist:{item_id}")]
    if not locked:
        btns.append(Button.inline("🔒 Заблокировать", data=f"itemlock:{item_id}"))
    else:
        btns.append(Button.inline("📨 Переслать себе", data=f"forward:{item_id}"))
    if foreign:
        btns.append(Button.inline("🌐 Перевести", data=f"trn:{item_id}"))
    return _pairs(btns) + [[Button.inline("◀️ К посту", data=f"card:{item_id}")]]


def mvcat_pick_keyboard(paths: list[str], category: str):
    rows = [[Button.inline("📂 В корень", data=f"mvcat_dest|{category}|")]]
    for p in paths[:PICK_MAX]:
        rows.append([Button.inline(f"📁 {p.replace('/', ' › ')}", data=f"mvcat_dest|{category}|{p}")])
    rows.append([Button.inline("◀️ Назад", data=f"back_to_cat:{category}")])
    return rows


def mvfolder_pick_keyboard(paths: list[str], src: str):
    rows = [[Button.inline("📂 В корень", data=f"mvfolder_dest|{src}|")]]
    for p in [p for p in paths if p != src and not p.startswith(src + "/")][:PICK_MAX]:
        rows.append([Button.inline(f"📁 {p.replace('/', ' › ')}", data=f"mvfolder_dest|{src}|{p}")])
    rows.append([Button.inline("◀️ Назад", data=f"fold|{src}")])
    return rows


def confirm_delete_keyboard(item_id: int):
    return [
        [Button.inline("🗑 В корзину", data=f"delgo:{item_id}")],
        [Button.inline("◀️ Назад", data=f"card:{item_id}")],
    ]


def trash_keyboard(items: list[dict], selected=None):
    selected = selected or set()
    rows = []
    for it in items:
        emoji = theme_icon(it["category"], "📦")
        mark = "☑️" if it["id"] in selected else "⬜️"
        label = f"{mark} {emoji} №{it['id']} {it['summary'][:30]}"
        rows.append([Button.inline(label, data=f"trash_tog:{it['id']}")])
    rows.append(
        [
            Button.inline(f"♻️ Вернуть выбранные ({len(selected)})", data="trash_selrestore"),
            Button.inline("🗑 Удалить выбранные", data="trash_selpurge"),
        ]
    )
    rows.append(
        [
            Button.inline("☑️ Выбрать всё", data="trash_selall"),
            Button.inline("⬜️ Снять всё", data="trash_selnone"),
        ]
    )
    rows.append(
        [
            Button.inline("♻️ Вернуть всё", data="trash_allrestore"),
            Button.inline("🧹 Удалить всё навсегда", data="trash_empty"),
        ]
    )
    rows.append([Button.inline("◀️ Назад", data="back_to_cats")])
    return rows


def confirm_keyboard():
    return [[Button.inline("✅ Сохранено!", data="noop")]]


def quick_fav_button(item_id: int, fav: bool = False):
    return Button.inline("⭐ В избранном" if fav else "☆ В избранное", data=f"qfav:{item_id}")


def quick_actions_keyboard(item_id: int, category: str, fav: bool = False):
    return [
        [quick_fav_button(item_id, fav), Button.inline("📂 Переместить", data=f"move:{item_id}")],
        [Button.inline("✏️ Название", data=f"renitem:{item_id}"), Button.inline("🏷 Теги", data=f"itag:{item_id}")],
        [Button.inline("📄 Открыть пост", data=f"view:{item_id}")],
    ]


def category_emoji(cat: str) -> str:
    return {"Видео": "📹", "Фото": "📸", "Заметки": "📝", "Ссылки": "🔗", "Аудио": "🎵", "Идеи": "💡", "Другое": "📦"}.get(cat, "📦")


def content_emoji(ct: str) -> str:
    return {"video": "📹", "photo": "📸", "text": "📝", "audio": "🎵", "video_note": "🔵", "document": "📄", "voice": "🎤", "animation": "🎞️"}.get(ct, "📦")


THEME_EMOJI = [
    ("арт", "🎨"), ("рисун", "🎨"), ("скетч", "🎨"), ("художн", "🎨"), ("иллюстрац", "🎨"),
    ("фото", "📸"), ("фотограф", "📸"),
    ("видео", "🎬"), ("фильм", "🎬"), ("кино", "🎬"), ("мульт", "🎬"),
    ("сериал", "📺"),
    ("аниме", "🎌"), ("манга", "📕"), ("манхва", "📕"), ("манхв", "📕"),
    ("игр", "🎮"), ("гейм", "🎮"), ("steam", "🕹️"),
    ("музык", "🎵"), ("аудио", "🎵"), ("песн", "🎵"), ("трек", "🎵"), ("плейлист", "🎵"),
    ("книг", "📚"), ("чтени", "📖"), ("комик", "💬"),
    ("кулинар", "🍳"), ("рецепт", "🍳"), ("еда", "🍕"), ("выпечк", "🥐"), ("кондитер", "🧁"),
    ("путешеств", "✈️"), ("туризм", "✈️"), ("поездк", "🌍"), ("отпуск", "🌴"), ("города", "🏙️"),
    ("спорт", "🏆"), ("футбол", "⚽"), ("фитнес", "💪"), ("тренировк", "💪"), ("бег", "🏃"),
    ("кроссовк", "👟"), ("обувь", "👞"), ("nike", "👟"),
    ("мод", "👗"), ("одежд", "👔"), ("стиль", "👕"),
    ("технолог", "💻"), ("программ", "💻"), ("софт", "💻"), ("разработк", "👨‍💻"), ("код", "👨‍💻"),
    ("мышь", "🖱️"), ("мышки", "🖱️"), ("клавиатур", "⌨️"), ("компьютер", "🖥️"),
    ("гаджет", "📱"), ("телефон", "📱"), ("айфон", "📱"), ("apple", "🍎"),
    ("наука", "🔬"), ("астро", "🔭"), ("космос", "🚀"),
    ("авто", "🚗"), ("машин", "🚗"), ("мото", "🏍️"),
    ("дом", "🏠"), ("интерьер", "🛋️"), ("ремонт", "🔧"),
    ("природа", "🌿"), ("живот", "🐾"), ("кот", "🐱"), ("котик", "🐱"), ("котят", "🐱"), ("собак", "🐶"), ("питом", "🐾"),
    ("смеш", "😂"), ("мем", "😆"), ("юмор", "😄"), ("прикол", "😆"), ("шутк", "😜"),
    ("ваканс", "💼"), ("работа", "💼"), ("резюме", "📄"), ("карьер", "💼"), ("hh", "💼"),
    ("ссылки", "🔗"), ("ссыль", "🔗"), ("заметк", "📝"), ("идеи", "💡"), ("идея", "💡"),
    ("истори", "📜"), ("новост", "📰"), ("аналит", "📊"), ("бизнес", "💼"),
]


_icon_overrides: dict = {}


def set_icon_overrides(overrides: dict) -> None:
    global _icon_overrides
    _icon_overrides = overrides or {}


def theme_icon(name: str, fallback: str = "📂") -> str:
    icon = _icon_overrides.get(name)
    if icon:
        return icon
    lowered = (name or "").lower()
    for kw, emoji in THEME_EMOJI:
        if kw in lowered:
            return emoji
    return fallback


def _tags_prefix(tags) -> str:
    return "".join(t.get("icon", "") for t in (tags or []))


def tag_editor_keyboard(tags: list[dict], selected, tag_new_data: str, tag_ctrl: str, back_data: str):
    """Редактор тегов для элемента (checkboxes)."""
    rows = []
    for t in tags:
        mark = "☑️ " if t["id"] in selected else "⬜️ "
        name = f" {t['name']}" if t["name"] else ""
        rows.append([Button.inline(f"{mark}{t['icon']}{name}", data=f"{tag_ctrl}{t['id']}")])
    rows.append([Button.inline("➕ Новый тег", data=tag_new_data)])
    rows.append([Button.inline("⚙️ Управление тегами", data="tags_manage")])
    rows.append([Button.inline("◀️ Назад", data=back_data)])
    return rows


def tag_palette_keyboard(back_data: str):
    rows = []
    for i, c in enumerate(DEFAULT_TAG_CIRCLES):
        rows.append([Button.inline(c, data=f"tagpal:{i}")])
    rows.append([Button.inline("✏️ Свой символ (эмодзи)", data="tagpal:custom")])
    rows.append([Button.inline("◀️ Назад", data=back_data)])
    return rows


def category_icon_keyboard(category: str):
    rows = []
    for i, c in enumerate(DEFAULT_TAG_CIRCLES):
        rows.append([Button.inline(c, data=f"caticon_pick:{i}|{category}")])
    rows.append([Button.inline("✏️ Свой символ (эмодзи)", data=f"caticon_pick:custom|{category}")])
    rows.append([Button.inline("◀️ Назад", data=f"cat:{category}")])
    return rows


def tags_section_keyboard(tags: list[dict], selected: set, counts: dict):
    rows = []
    for t in tags:
        mark = "☑️ " if t["id"] in selected else ""
        name = f" {t['name']}" if t["name"] else ""
        rows.append([Button.inline(f"{mark}{t['icon']}{name}  ({counts.get(t['id'], 0)})", data=f"tagpick:{t['id']}")])
    rows.append(
        [
            Button.inline(f"🔍 Показать ({len(selected)})", data="tagshow"),
            Button.inline("✨ Сбросить", data="tagclear"),
        ]
    )
    rows.append([Button.inline("➕ Новый тег", data="tagnew")])
    rows.append([Button.inline("⚙️ Управление тегами", data="tags_manage")])
    rows.append([Button.inline("◀️ Назад", data="back_to_cats")])
    return rows


def manage_tags_keyboard(tags: list[dict], counts: dict):
    rows = []
    for t in tags:
        name = f" {t['name']}" if t["name"] else ""
        rows.append([Button.inline(f"⚙️ {t['icon']}{name}  ({counts.get(t['id'], 0)})", data=f"tagact:{t['id']}")])
    rows.append([Button.inline("➕ Новый тег", data="tagnew")])
    rows.append([Button.inline("◀️ Назад", data="tags_section")])
    return rows


def manage_tag_actions_keyboard(tag_id: int):
    return [
        [Button.inline("✏️ Переименовать", data=f"tagren:{tag_id}")],
        [Button.inline("🎨 Сменить иконку", data=f"tagicon:{tag_id}")],
        [Button.inline("🔁 Перераспознать посты с тегом", data=f"tagrecat:{tag_id}")],
        [Button.inline("🗑 Удалить тег", data=f"tagdel:{tag_id}")],
        [Button.inline("◀️ Назад", data="tags_manage")],
    ]