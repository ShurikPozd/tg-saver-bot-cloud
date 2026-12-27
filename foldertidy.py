"""Порядок в подпапках без ИИ: когда подпапка полезна, а когда только мешает.

Раньше авто-порядок после каждых 10 постов дробил каждую папку на кучки по 5 постов — за месяц
1200 постов разъехались по 211 подпапкам на пять уровней вглубь. Здесь общие правила «какой
подпапке быть» и план «собрать мелкие подпапки обратно» (compact_plan). Только расчёт: архив не меняет."""

import re

KEEP_MIN = 10       # подпапка меньше — это не тема, а несколько постов: им место в самой папке
SPLIT_FROM = 40     # папку меньше делить незачем: её и так видно за пару перелистываний
MAX_LEVEL = 3       # Развлечения → Игры → Моды; глубже человек уже не находит
MAX_NEW = 3         # новых подпапок за один раз
WORDLESS_MAX = 0.3  # картинок без подписи больше — папку не делить: видна только внешность, а не тема

_GENERIC = re.compile(r"(групп\w*|разно\w*|разны\w*|друг\w*|проч\w*|общ\w*|остальн\w*|смешанн\w*|other|misc)\b", re.I)


def _segs(path: str) -> list[str]:
    return [s for s in (path or "").strip("/").split("/") if s]


def _stems(name: str) -> frozenset:
    """Слова имени без окончаний: «Кот»/«Коты», «Мемы о технологиях»/«мемы про технологии»."""
    out = set()
    for w in re.findall(r"[a-zа-я0-9]+", (name or "").casefold().replace("ё", "е")):
        if w in ("и", "о", "об", "в", "на", "с", "со", "для", "про", "по", "из", "от", "к", "a", "the", "of", "and"):
            continue
        out.add(re.sub(r"(иями|иям|иях|ией|ии|ями|ами|ого|ему|ому|ых|их|ах|ях|ов|ев|ей|ий|ый|ой|ая|яя|ое|ее|ые|ие|ия|ию|ам|ям|а|я|ы|и|у|ю|е|о|ь)$",
                       "", w) if len(w) > 3 else w.rstrip("аыи") or w)
    return frozenset(out)


def good_new_name(name: str, existing) -> bool:
    """Годится ли имя для новой подпапки: не общее слово и не двойник уже существующей."""
    name = (name or "").strip()
    if len(name) < 2 or "/" in name or _GENERIC.match(name) or looks_name(name):
        return False
    st = _stems(name)
    return bool(st) and all(_stems(e) != st for e in existing)


_LOOKS = re.compile(r"\b(волос\w*|прич[её]ск\w*|глазами|в постели|на кровати|в купальник\w*|в платье|ушками|"
                    r"коротк\w+ видео|(две|три|несколько) девуш\w+)\b", re.I)

def looks_name(name: str) -> bool:
    """Имя описывает, что нарисовано («девушка с длинными волосами»), а не тему."""
    return bool(_LOOKS.search(name or ""))


def wordless(posts: list[tuple[str, str]]) -> bool:
    """posts: [(вид поста, свой текст)]. True — в папке в основном картинки без подписи (арты, мемы).
    ИИ видит у них только описание картинки и делит по причёскам и позам — такую папку не дробим."""
    if not posts:
        return False
    bare = sum(kind != "text" and len(re.sub(r"https?://\S+|[@#]\w+", "", text or "").strip()) < 40 for kind, text in posts)
    return bare / len(posts) > WORDLESS_MAX


def level_ok(path: str) -> bool:
    """Подпапка в папке path будет не глубже MAX_LEVEL."""
    return len(_segs(path)) < MAX_LEVEL


def compact_plan(cats: list[dict], locked_folders=(), keep_min: int = KEEP_MIN) -> dict:
    """cats: [{category, count, group, locked, keep}]; keep — внутри посты под замком: такую папку не вливаем.
    Возвращает {"merge": {откуда: куда}, "path": {папка: новый путь}}.

    Снизу вверх: мелкая подпапка вливается в папку, где лежит; крупная остаётся, но не глубже
    MAX_LEVEL; двойники («Кот» и «Коты») складываются вместе. Верхние папки, папки под замком
    и всё внутри них не трогаются."""
    cur = [dict(c, group=(c["group"] or "").strip("/")) for c in cats]
    merge: dict[str, str] = {}
    for _ in range(6):                   # после подъёма папок наверх снова находится мелочь — повторяем до покоя
        step = _compact_once(cur, locked_folders, keep_min, merge)
        if not step["merge"] and not step["path"]:
            break
        for src in list(merge):
            merge[src] = step["merge"].get(merge[src], merge[src])
        merge.update(step["merge"])
        cur = step["cats"]
    was = {c["category"]: (c["group"] or "").strip("/") for c in cats}
    now = {c["category"]: c["group"] for c in cur}
    return {"merge": {a: b for a, b in merge.items() if a != b},
            "path": {n: g for n, g in now.items() if was.get(n) != g}}


def _compact_once(cats: list[dict], locked_folders, keep_min: int, gone: dict) -> dict:
    """Один проход. gone — что уже влито раньше: такие имена заново не заводим."""
    locked_folders = [f.strip("/") for f in locked_folders]

    def frozen(path):
        return any(path == f or path.startswith(f + "/") for f in locked_folders)

    info = {c["category"]: {"count": c["count"], "locked": c["locked"], "keep": bool(c.get("keep")), "group": (c["group"] or "").strip("/")} for c in cats}
    # home — папка-«адрес» категории: у одноимённой (посты самой папки) это папка, где лежит сама папка
    twins = {v["group"]: n for n, v in info.items() if v["group"] and _segs(v["group"])[-1] == n}
    merge: dict[str, str] = {}
    nodes = set()
    for v in info.values():
        s = _segs(v["group"])
        nodes.update("/".join(s[:i]) for i in range(1, len(s) + 1))

    def pour(src, path) -> bool:
        """Влить src в посты папки path."""
        dst = twins.get(path)
        if not dst:
            dst = path.rpartition("/")[2]
            if dst in gone or dst in merge:   # одноимённую уже влили в соседнюю — туда же и эту
                while dst in gone or dst in merge:
                    dst = merge.get(dst) or gone[dst]
                if dst not in info or not (info[dst]["group"] + "/").startswith(path + "/"):
                    return False
            elif dst in info:           # такое имя уже занято в другом месте
                return False
            else:
                info[dst] = {"count": 0, "locked": False, "keep": False, "group": path}
                twins[path] = dst
        if dst == src or info[dst]["locked"]:
            return False
        info[dst]["count"] += info[src]["count"]
        merge[src] = dst
        del info[src]
        return True

    groups: dict = {}
    for n in sorted(info, key=lambda n: (twins.get(info[n]["group"]) != n, -info[n]["count"], n)):
        v = info[n]
        if v["group"] and _stems(n) and not v["locked"] and not v["keep"] and not frozen(v["group"]):
            groups.setdefault((_segs(v["group"])[0], _stems(n)), []).append(n)
    for (_top, _st), names in groups.items():
        if max(info[n]["count"] for n in names) < keep_min:
            continue                     # обе мелкие — и так уйдут в общую папку
        for src in names[1:]:
            info[names[0]]["count"] += info[src]["count"]
            merge[src] = names[0]
            if twins.get(info[src]["group"]) == src:
                twins.pop(info[src]["group"])
            del info[src]

    for path in sorted(nodes, key=lambda p: (-len(_segs(p)), p)):
        if frozen(path):
            continue
        for n in [n for n, v in info.items() if v["group"] == path and n != twins.get(path)]:
            if info[n]["count"] < keep_min and not info[n]["locked"] and not info[n]["keep"]:
                pour(n, path)
        parent = path.rpartition("/")[0]
        t = twins.get(path)
        alone = not any(v["group"] == path or v["group"].startswith(path + "/") for n, v in info.items() if n != t)
        if t and parent and alone and not info[t]["locked"]:
            # кроме собственных постов в папке ничего не осталось: сама папка — лишний шаг
            twins.pop(path)
            info[t]["group"] = parent
            if info[t]["count"] < keep_min and not info[t]["keep"] and not frozen(parent):
                pour(t, parent)
    for v in info.values():
        s = _segs(v["group"])
        if len(s) >= MAX_LEVEL and not v["locked"] and not frozen(v["group"]):
            v["group"] = "/".join(s[:MAX_LEVEL - 1])
    was = {c["category"]: c["group"] for c in cats}
    final = {}
    for src, dst in merge.items():
        while dst in merge:
            dst = merge[dst]
        final[src] = dst
    return {"merge": final, "path": {n: v["group"] for n, v in info.items() if was.get(n) != v["group"]},
            "cats": [{"category": n, **v} for n, v in info.items()]}
