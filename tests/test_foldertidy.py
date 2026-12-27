"""Подпапки по делу: мелкие собираются обратно, большие делятся осторожно, выбор папки влезает в Telegram.
Запуск: python -m unittest discover tests"""

import asyncio
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import bot  # noqa: E402
import database as db  # noqa: E402
import foldertidy as ft  # noqa: E402
import imghash  # noqa: E402
import keyboards as kb  # noqa: E402
from test_features13 import UID, Base, Ev, _rows  # noqa: E402


def cat(name, count, group="", **kw):
    return {"category": name, "count": count, "group": group, "locked": False, **kw}


class PlanTests(unittest.TestCase):
    def test_small_go_up_big_stay(self):
        p = ft.compact_plan([cat("Смешное", 16, "Развлечения/Смешное"), cat("Кот", 2, "Развлечения/Смешное/Кот"),
                             cat("Кот с предметами", 5, "Развлечения/Смешное/Кот"), cat("Собаки", 5, "Развлечения/Смешное"),
                             cat("Мемы про животных", 12, "Развлечения/Смешное"), cat("Игры", 50, "Развлечения/Игры"),
                             cat("Моды", 15, "Развлечения/Игры")])
        self.assertEqual(p["merge"], {"Кот": "Смешное", "Кот с предметами": "Смешное", "Собаки": "Смешное"})
        self.assertEqual(p["path"], {})

    def test_depth_is_limited_and_lonely_folder_goes(self):
        p = ft.compact_plan([cat("ИИ", 30, "Технологии/ИИ"), cat("Модели", 20, "Технологии/ИИ/Сервисы/Видео/Модели")])
        self.assertEqual((p["merge"], p["path"]), ({}, {"Модели": "Технологии/ИИ"}))

    def test_missing_parent_is_created_and_twins_join(self):
        p = ft.compact_plan([cat("Обувь", 5, "Одежда и обувь"), cat("Куртки", 6, "Одежда и обувь"),
                             cat("Заметка", 10, "Заметки"), cat("Заметки", 4, "Заметки")])
        self.assertEqual(p["merge"], {"Обувь": "Одежда и обувь", "Куртки": "Одежда и обувь", "Заметка": "Заметки"})
        self.assertEqual(p["path"]["Одежда и обувь"], "Одежда и обувь")

    def test_locked_kept_and_top_level_untouched(self):
        cats = [cat("Игры", 50, "Игры"), cat("Замок", 1, "Игры", locked=True), cat("Мои", 2, "Игры", keep=True),
                cat("Личное", 1, "Сейф"), cat("Сейф", 3, "Сейф"), cat("Путешествия", 1), cat("Кулинария", 3, "Кулинария")]
        p = ft.compact_plan(cats, ["Сейф"])
        self.assertEqual((p["merge"], p["path"].get("Путешествия")), ({}, None))

    def test_name_is_not_reused_after_merge(self):
        p = ft.compact_plan([cat("Аниме", 6, "Р/Аниме/Аниме и манга"), cat("Анонсы", 40, "Р/Аниме/Аниме и манга"),
                             cat("Манга", 7, "Р/Аниме/Аниме и манга"), cat("Фигурки", 3, "Р/Аниме/Фигурки")])
        self.assertFalse(set(p["merge"]) & (set(p["merge"].values()) | set(p["path"])))
        self.assertEqual(set(p["merge"].values()), {"Аниме и манга"})

    def test_new_names(self):
        have = ["Мемы о технологиях", "Коты"]
        for bad in ("Другие", "группа пейзажей", "Разные мемы", "мемы про технологии", "Кот", "a/b", ""):
            self.assertFalse(ft.good_new_name(bad, have), bad)
        self.assertTrue(ft.good_new_name("GTA 6", have))
        self.assertTrue(ft.good_new_name("GTA 5", ["GTA 6"]))


class ArchiveTests(Base):
    def fill(self, name, n, path=""):
        ids = [self.post(name, f"{name}: пост {i}", 100 + i) for i in range(n)]
        db.set_category_path(name, path)
        return ids

    def scattered(self):
        self.fill("Смешное", 12, "Развлечения/Смешное")
        for i in range(90):
            self.fill(f"Мемы {i}", 2, f"Развлечения/Смешное/Мемы {i}")
            db.create_folder(f"Развлечения/Смешное/Мемы {i}")
        db.create_folder("Моя пустая")

    def test_once_with_undo_and_rules(self):
        self.scattered()
        bot._channel_rules_set({"канал": "Мемы 7"})
        before = db.structure_snapshot()
        self.assertTrue(asyncio.run(bot._compact_once(UID)))
        self.assertEqual([(c["category"], c["count"]) for c in db.get_categories()], [("Смешное", 192)])
        self.assertEqual(bot._channel_rules(), {"канал": "Смешное"})
        self.assertIn("Моя пустая", db.get_folder_paths())
        self.assertFalse([p for p in db.get_folder_paths() if "Мемы" in p])
        self.assertFalse(asyncio.run(bot._compact_once(UID)))            # второй раз само не запускается
        undo = next(d for _t, d in _rows(self.cl.log[-1][2]) if d.startswith("aundo:"))
        self.press(undo)
        self.assertEqual(db.structure_snapshot(), before)
        self.assertFalse(asyncio.run(bot._compact_once(UID)))            # отменили — не навязываемся

    def test_asks_when_auto_is_off_and_posts_under_lock_stay(self):
        self.scattered()
        db.set_setting("auto_apply", "0")
        held = db.get_items_by_category("Мемы 3")[0]["id"]
        db.set_item_locked(held, True)
        self.assertTrue(asyncio.run(bot._compact_once(UID)))
        self.assertEqual(len(db.get_categories()), 91)                   # пока не нажали — ничего не изменилось
        self.press("compact_go")
        self.assertEqual({c["category"] for c in db.get_categories()}, {"Смешное", "Мемы 3"})
        self.assertEqual(db.get_item(held)["category"], "Мемы 3")

    def test_split_only_big_and_weekly(self):
        self.fill("Мелкая", 39)
        big = self.fill("Игры", 60, "Развлечения/Игры")
        self.fill("Глубокая", 60, "А/Б/В")
        asked = []

        async def groups(name, items, n):
            asked.append(name)
            return {"Моды": big[:12], "Разные игры": big[12:24], "Игра": big[24:36]}

        async def org(*_a):
            return {"folders": {"Хобби": ["Мелкая", "Игры"]}, "merge": {}}
        with mock.patch.object(bot, "propose_subgroups", groups), mock.patch.object(bot, "organize", org):
            _l, plan = asyncio.run(bot._auto_order_plan(auto=True))
            self.assertEqual((asked, [p["topic"] for p in plan["subfolders"]]), (["Игры"], ["Моды"]))
            self.assertEqual(plan["folders"], {"Хобби": ["Мелкая"]})     # уже разложенное не перекладываем
            _l, again = asyncio.run(bot._auto_order_plan(auto=True))
            self.assertEqual((asked, again["subfolders"]), (["Игры"], []))   # чаще раза в неделю ИИ не тратим
            asyncio.run(bot._auto_order_plan())
            self.assertEqual(asked, ["Игры", "Игры"])                    # по кнопке — сразу

    def test_pickers_fit_telegram(self):
        a = self.fill("Игры", 3, "Развлечения/Игры")[0]
        for i in range(150):
            self.fill(f"Тема {i}", 1, f"Группа {i % 5}/Тема {i}")
        for d in (f"move:{a}", f"mvin:{a}:Группа 1", "merge", "mgsrc|Группа 1", "merge_src|Игры", "mgdst|Группа 1", "mvcat|Игры"):
            rows = _rows(self.press(d)[-1][2])
            self.assertLessEqual(len(rows), 100, d)
            self.assertGreater(len(rows), 4, d)
        self.press(f"mvset:{a}:Тема 1")
        self.assertEqual(db.get_item(a)["category"], "Тема 1")
        self.press("merge_src|Тема 2")
        self.press("merge_dst|Тема 3")
        self.assertEqual(db.get_total_items("Тема 3"), 2)

    def test_setting_defaults_are_values_and_every_setting_is_explained(self):
        self.assertFalse({k: v for k, v in bot.SETTINGS_DEFAULTS.items() if not str(v).isdigit()})
        for page in ("main", "more"):
            self.assertIn("▸", bot._settings_text(bot.settings_state(), page))
        self.assertEqual({k for k, _ in kb.SETTINGS_MAIN + kb.SETTINGS_MORE} - set(bot._SETTINGS_NOTES), set())

    def test_similar_folder_is_suggested_first(self):
        self.post("Моды", "Большой мод для Skyrim добавляет новые квесты и подземелья")
        a = self.post("Другое", "Вышел мод для Skyrim с новыми квестами")
        self.assertIn("Моды", _rows(self.press(f"move:{a}")[-1][2])[0][0])

    def test_star_right_under_saved_message(self):
        a = self.post("Игры", "GTA 6")
        rows = [[kb.Button.inline("→ Моды", data=f"mvset:{a}:Моды")]] + kb.quick_actions_keyboard(a, "Игры")
        data = [d for _t, d in _rows(rows)]
        self.assertEqual(data[1:], [f"qfav:{a}", f"move:{a}", f"renitem:{a}", f"itag:{a}", f"view:{a}"])

        class B:
            def __init__(self, text, d):
                self.text, self.data = text, d.encode()

        class M:
            buttons = [[B(t, d)] for t, d in _rows(rows)]

        async def get_message(_self):
            return M
        with mock.patch.object(Ev, "get_message", get_message, create=True):
            after = _rows(self.press(f"qfav:{a}")[-1][2])
            self.assertEqual(db.favorites(), [a])
            self.assertEqual([d for _t, d in after], data)               # подсказки папок остались на месте
            self.assertIn(("⭐ В избранном", f"qfav:{a}"), after)
            self.assertIn(("☆ В избранное", f"qfav:{a}"), _rows(self.press(f"qfav:{a}")[-1][2]))
            self.assertEqual(db.favorites(), [])

    def test_folders_of_pictures_are_not_split_by_looks(self):
        for name in ("девушка с длинными волосами", "Длинные волосы", "Девушки в постели", "Две девушки", "Короткие видео"):
            self.assertFalse(ft.good_new_name(name, []), name)
        self.assertTrue(ft.good_new_name("Тёмные души", []))
        self.assertTrue(ft.wordless([("photo", "https://t.me/x #art"), ("photo", ""), ("text", "")]))
        self.assertFalse(ft.wordless([("photo", "Разбор новой игры студии с подробностями и датой выхода")] * 3 + [("photo", "")]))
        for i in range(50):
            db.save_item("Арты", "photo", summary=f"Аниме-девушка {i}", original_text="#art", file_id=None, message_id=i + 1, chat_id=UID)
        asked = []

        async def groups(name, items, n):
            asked.append(name)
            return {}
        with mock.patch.object(bot, "propose_subgroups", groups):
            asyncio.run(bot._subfolders_preview())
        self.assertEqual(asked, [])

    def test_removed_folder_is_not_made_again(self):
        self.fill("Кошки", 3, "Мемы/Кошки")
        self.fill("Мемы", 60, "Мемы")
        self.press("merge_src|Кошки")
        self.press("merge_dst|Мемы")
        self.assertEqual(bot._gone_folders(), ["Кошки"])
        ids = [i["id"] for i in db.get_items_by_category("Мемы", limit=50)]

        async def groups(*_a):
            return {"Кошка": ids[:15], "Собаки": ids[15:30]}
        with mock.patch.object(bot, "propose_subgroups", groups):
            _l, plan = asyncio.run(bot._subfolders_preview())
        self.assertEqual([p["topic"] for p in plan], ["Собаки"])

    def test_sort_plan_with_undo(self):
        a = self.fill("ИИ и нейросети", 4, "Технологии/ИИ")
        b = self.fill("Технологии", 5, "Технологии")
        held = self.fill("Сейф", 2)
        db.set_item_locked(b[0], True)
        db.set_category_locked("Сейф", True)
        before = db.structure_snapshot()
        plan = {"path": {"ИИ": "Технологии/ИИ"}, "merge": {"ИИ и нейросети": "ИИ", "Сейф": "ИИ"},
                "moves": {"ИИ": [b[0], b[1], held[0], 999]}, "gone": ["Длинные волосы"]}
        r = asyncio.run(bot.web_sort(UID, plan))
        self.assertEqual((r["ok"], r["moved"]), (True, 5))
        self.assertEqual({c["category"]: c["count"] for c in db.get_categories()}, {"ИИ": 5, "Технологии": 4, "Сейф": 2})
        self.assertEqual(set(bot._gone_folders()), {"ИИ и нейросети", "Длинные волосы"})
        self.press(next(d for _t, d in _rows(self.cl.log[-1][2]) if d.startswith("aundo:")))
        self.assertEqual(db.structure_snapshot(), before)
        self.assertEqual({len(db.get_items_by_category(n)) for n in ("ИИ и нейросети",)}, {len(a)})
        for bad in ({}, {"merge": {"Технологии": "Нет такой"}}, {"moves": {"Нет такой": b}}, {"path": {"Х": "а/б/в/г"}}):
            self.assertFalse(asyncio.run(bot.web_sort(UID, bad))["ok"], bad)
        self.assertEqual(db.structure_snapshot(), before)

    def test_question_button_only_when_there_is_question(self):
        def labels():
            return [t for r in kb.main_keyboard() for b in r for t in
                    (getattr(b, "text", None), getattr(getattr(b, "button", None), "text", None),
                     getattr(getattr(b, "type", None), "text", None)) if isinstance(t, str)]
        with mock.patch.object(bot.pending, "total", lambda: 0):
            texts = labels()
        self.assertEqual(len(texts), 6)
        self.assertFalse([t for t in texts if "ответа" in t or "Дубли" in t])
        bot.pending.push(UID, {"kind": "x"}, "Вопрос")
        self.assertTrue(labels()[0].startswith("📬 Ждут ответа: "))


class BlackFrameTests(unittest.TestCase):
    def test_black_frames_are_not_duplicates(self):
        black, real = "1.778:" + "0" * 64, "1.778:" + "4acd44c1" * 8
        self.assertEqual([p[:2] for p in imghash.similar_pairs([(1, black), (2, black), (3, real), (4, real)])], [(3, 4)])
        self.assertEqual(imghash.find_similar(black, [(1, black), (3, real)]), [])


if __name__ == "__main__":
    unittest.main()
