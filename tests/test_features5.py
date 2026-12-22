"""Темы в боте, слежка за аниме (Shikimori) и релизами (GitHub), «Что почитать сегодня». Без сети.
Запуск: python -m unittest discover tests"""

import asyncio
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("DB_PATH", os.path.join(tempfile.mkdtemp(), "smoke.db"))

import bot  # noqa: E402
import database as db  # noqa: E402


def _post(cat, text):
    return db.save_item(category=cat, content_type="text", summary=text[:60], original_text=text,
                        file_id=None, message_id=1, chat_id=1)


def _data(btn):
    return getattr(btn, "data", None) or getattr(getattr(btn, "type", None), "data", b"")


class Ev:
    chat_id = 1

    def __init__(self):
        self.out = []

    async def edit(self, text=None, **kw):
        self.out.append((text, kw.get("buttons")))

    respond = edit

    async def answer(self, *a, **kw):
        pass


class Base(unittest.TestCase):
    def setUp(self):
        self.tok = db.use_db_path(os.path.join(tempfile.mkdtemp(), "a.db"))
        db.init_db()
        self.sent = []

        async def send(chat, text, **kw):
            self.sent.append((text, kw.get("buttons")))
        self.client = mock.Mock()
        self.client.send_message = send
        p = mock.patch.object(bot, "client", self.client)
        p.start()
        self.addCleanup(p.stop)

    def tearDown(self):
        db.reset_db_path(self.tok)


class TopicTests(Base):
    def test_topics_pages(self):
        a, b, c = _post("Игры", "трейлер"), _post("Новости", "слух"), _post("Мемы", "мем")
        db.set_item_topics({a: ["GTA 6"], b: ["GTA 6", "Rockstar"], c: ["Rockstar"]})
        db.trash_item(c)                                          # удалённые не считаем
        self.assertEqual(db.topic_counts(), [("GTA 6", 2)])
        ev = Ev()
        asyncio.run(bot.show_topics(ev))
        self.assertEqual(_data(ev.out[-1][1][0][0]), "tpc|0|GTA 6".encode())
        asyncio.run(bot.show_topic(ev, "GTA 6"))
        self.assertIn("GTA 6 — 2", ev.out[-1][0])
        self.assertEqual({_data(r[0]) for r in ev.out[-1][1][:2]}, {f"view:{a}".encode(), f"view:{b}".encode()})


if __name__ == "__main__":
    unittest.main()
