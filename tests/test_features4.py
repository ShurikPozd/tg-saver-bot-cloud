"""«🧠 Кратко», ⭐ Избранное, скидки Steam. Без сети: ИИ и Steam подменяются.
Запуск: python -m unittest discover tests"""

import asyncio
import gzip
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("DB_PATH", os.path.join(tempfile.mkdtemp(), "smoke.db"))

import bot  # noqa: E402
import database as db  # noqa: E402
import webarchive  # noqa: E402


def _post(cat, text):
    return db.save_item(category=cat, content_type="text", summary=text[:40], original_text=text,
                        file_id=None, message_id=1, chat_id=1)


class Ev:
    chat_id = 1
    sender_id = 1

    def __init__(self):
        self.out, self.answers = [], []

    async def edit(self, text=None, **kw):
        self.out.append((text, kw.get("buttons")))

    respond = edit

    async def answer(self, *a, **kw):
        self.answers.append(a[0] if a else "")


class Base(unittest.TestCase):
    def setUp(self):
        self.tok = db.use_db_path(os.path.join(tempfile.mkdtemp(), "a.db"))
        db.init_db()

    def tearDown(self):
        db.reset_db_path(self.tok)


class FavoriteTests(Base):
    def test_toggle_list_search_and_backup(self):
        a = _post("Игры", "обзор кота в игре")
        b = _post("Игры", "ещё один кот")
        db.set_favorite(a, True)
        self.assertEqual(db.favorites(), [a])
        self.assertEqual(db.search_items("кот")[0]["id"], a)           # избранное — первым
        db.set_favorite(b, True)
        self.assertEqual(db.favorites(), [b, a])                      # новые — сверху
        db.set_favorite(b, False)
        self.assertEqual(db.favorites(), [a])
        raw = gzip.compress(json.dumps(db.export_json(), ensure_ascii=False, default=str).encode())
        tok = db.use_db_path(os.path.join(tempfile.mkdtemp(), "b.db"))
        db.init_db()
        db.import_json_stream(raw)
        self.assertEqual(db.favorites(), [a])                         # переживает восстановление
        db.reset_db_path(tok)

    def test_favorites_page_and_card_button(self):
        a = _post("Игры", "пост в избранном")
        db.set_favorite(a, True)
        ev = Ev()
        asyncio.run(bot.show_favorites(ev))
        text, rows = ev.out[-1]
        self.assertIn("⭐ Избранное (1)", text)
        btn = rows[0][0]
        data = getattr(btn, "data", None) or getattr(getattr(btn, "type", None), "data", b"")
        self.assertEqual(data, f"view:{a}".encode())
        kb = bot.view_keyboard(a, "Игры", fav=True)
        self.assertIn("⭐ В избранном", kb[0][0].text)

    def test_archive_marks_and_guest_never_sees(self):
        a = _post("Игры", "любимое")
        db.set_favorite(a, True)
        d = webarchive.archive_data({}, "", None)
        self.assertTrue(next(i for i in d["items"] if i["id"] == a)["fv"])
        db.set_category_path("Игры", "Хобби")
        g = webarchive.archive_data({}, "", None, {"kind": "folder", "val": "Хобби"})
        self.assertFalse(next(i for i in g["items"] if i["id"] == a)["fv"])


class BriefTests(Base):
    def test_brief_is_cached(self):
        a = _post("IT", "https://github.com/x/y")
        db.article_set(a, "https://github.com/x/y", "Repo", "long text " * 50, "ok")
        calls = []

        async def fake(title, text):
            calls.append(title)
            return "• Кратко о главном"
        with mock.patch.object(bot._cat, "article_brief", fake):
            self.assertEqual(asyncio.run(bot.article_brief_for(a)), "• Кратко о главном")
            self.assertEqual(asyncio.run(bot.article_brief_for(a)), "• Кратко о главном")
        self.assertEqual(calls, ["Repo"])                             # второй раз — из кэша, без ИИ
        self.assertIsNone(asyncio.run(bot.article_brief_for(999)))
        kb = bot.view_keyboard(a, "IT", article=True)
        self.assertTrue(any(b.text.startswith("🧠") for r in kb for b in r))


if __name__ == "__main__":
    unittest.main()
