"""Пустые посты после перераспознавания и новые функции раунда 12. Без сети и Telegram.
Запуск: python -m unittest discover tests"""

import asyncio
import os
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("DB_PATH", os.path.join(tempfile.mkdtemp(), "smoke.db"))

import bot  # noqa: E402
import database as db  # noqa: E402
import keyboards  # noqa: E402
import webarchive  # noqa: E402


def _post(cat, text, ctype="text", mid=1):
    return db.save_item(category=cat, content_type=ctype, summary=text[:40] or "Заметка", original_text=text,
                        file_id=None, message_id=mid, chat_id=1)


class Base(unittest.TestCase):
    def setUp(self):
        self.tok = db.use_db_path(os.path.join(tempfile.mkdtemp(), "a.db"))
        db.init_db()

    def tearDown(self):
        db.reset_db_path(self.tok)


class _Ev:
    def __init__(self, chat_id=5):
        self.chat_id = chat_id
        self.out = []

    async def edit(self, text, buttons=None, **kw):
        self.out.append((text, buttons))

    respond = edit

    async def answer(self, *a, **kw):
        self.out.append(("answer", a))


class NoDataTests(Base):
    def test_empty_text_post_reads_chat_message(self):
        a = _post("Заметки", "", mid=77)

        class FakeClient:
            async def get_messages(self, chat, ids=None):
                return [SimpleNamespace(media=None, text="Опрос: какую игру взять на выходные?")]

        async def fake_analyze(client, msgs, ct):
            return {"llm_text": msgs[0].text, "aux": "", "display": msgs[0].text}
        with mock.patch.object(bot, "client", FakeClient()), mock.patch.object(bot, "_analyze", fake_analyze):
            txt = asyncio.run(bot._recat_text(db.get_item(a), report={"no_refetch": True}))
        self.assertIn("какую игру", txt)

    def test_show_and_purge_survive_restart(self):
        a, b = _post("Заметки", "", mid=1), _post("Заметки", "", mid=2)
        bot._nodata_set(5, [a, b])
        bot.nodata_batch.clear()                        # «перезапуск» — список берётся из настроек
        ev = _Ev()
        asyncio.run(bot.show_nodata(ev))
        text, rows = ev.out[-1]
        self.assertIn("Пустые посты: 2", text)
        datas = [getattr(getattr(x, "type", x), "data", b"") for r in rows for x in r]
        self.assertIn(f"lcitem:{a}".encode(), datas)
        self.assertIn(b"purge_nodata", datas)
        db.trash_item(a)
        self.assertEqual(bot._nodata_get(5), [b])        # уже убранный не показываем

    def test_old_button_shows_first_and_cleanup_lists_empty(self):
        a = _post("Заметки", "", mid=3)
        full = _post("Разное", "нормальный пост с текстом", mid=4)
        self.assertEqual(bot.empty_posts(), [a])
        self.assertIn(a, dict(bot.cleanup_candidates()))
        self.assertNotIn(full, dict(bot.cleanup_candidates()))
        ev = _Ev(chat_id=9)
        ev.data, ev.sender_id, ev.client = b"purge_nodata", 9, None
        with mock.patch.object(bot, "_activate_user", lambda u: u):
            asyncio.run(bot.on_callback(ev))
        self.assertIn("Пустые посты: 1", ev.out[-1][0])     # старая кнопка: сначала список, не удаление
        self.assertTrue(db.get_item(a))


class AskTests(Base):
    def test_answer_with_sources(self):
        a = _post("Рецепты", "Паста карбонара: 200 г спагетти, гуанчале, желтки, пекорино")
        b = _post("Рецепты", "Борщ со свёклой")
        seen = {}

        async def smart(q):
            return [db.get_item(a), db.get_item(b)], ""

        async def answer(q, posts):
            seen["posts"] = posts
            return {"answer": f"Карбонару: спагетти, гуанчале, желтки и пекорино [#{a}].", "ids": [a, 999]}
        with mock.patch.object(bot, "smart_search", smart), mock.patch.object(bot._cat, "answer_from_posts", answer):
            res = asyncio.run(bot.ask_archive("какой рецепт пасты я сохранял?"))
        self.assertEqual(res["ids"], [a])                      # выдуманный ИИ номер отброшен
        self.assertEqual(res["found"], [a, b])
        self.assertIn("гуанчале", seen["posts"][0]["t"])
        text, rows = bot._ask_view("какой рецепт пасты?", res)
        self.assertIn(f"#{a}", text)
        self.assertNotIn("[#", text)
        datas = [getattr(getattr(x, "type", x), "data", b"") for r in rows for x in r]
        self.assertEqual(datas[:2], [f"lcitem:{a}".encode(), f"lcitem:{b}".encode()])
        self.assertIn(b"ask", datas)

    def test_ai_busy_and_nothing_found(self):
        a = _post("Рецепты", "Паста")

        async def smart(q):
            return [db.get_item(a)], ""

        async def busy(q, posts):
            return None
        with mock.patch.object(bot, "smart_search", smart), mock.patch.object(bot._cat, "answer_from_posts", busy):
            res = asyncio.run(bot.ask_archive("паста?"))
        self.assertEqual((res["answer"], res["found"]), ("", [a]))
        self.assertIn("занят", res["note"])

        async def empty(q):
            return [], ""
        with mock.patch.object(bot, "smart_search", empty):
            res = asyncio.run(bot.ask_archive("что-то?"))
        self.assertIn("не нашёл", res["note"])


class CollectionTests(Base):
    def test_collections_and_share(self):
        a, b = _post("Игры", "Подарок: геймпад"), _post("Книги", "Подарок: книга")
        secret = _post("Личное", "Подарок: секрет")
        db.set_category_path("Личное", "Сейф")
        db.set_private_paths(["Сейф"])
        cid = bot.coll_create("Подарки маме")
        self.assertEqual(bot.coll_create("подарки МАМЕ"), cid)          # то же имя — та же подборка
        bot.coll_toggle(cid, [a, b, secret], True)
        self.assertEqual(keyboards.collections_with(a), 1)
        rows = keyboards.view_keyboard(a, "Игры")
        self.assertIn("🧩 В подборках: 1", [getattr(x, "text", "") for r in rows for x in r])
        bot._shares_set({"s1": {"kind": "coll", "val": cid}})
        data = webarchive.archive_data({}, "", None, bot.get_share("s1"))
        self.assertEqual({i["id"] for i in data["items"]}, {a, b})       # личное гостю — никогда
        self.assertEqual((data["title"], data["sk"], data["folders"]), ("Подарки маме", "coll", []))
        self.assertNotIn("Личное", data["groups"])
        webarchive._EDIT["collections"] = bot.colls_public
        try:
            self.assertIn(a, webarchive.archive_data({}, "", None)["cols"][cid]["ids"])
            self.assertEqual(webarchive.archive_data({}, "", None, bot.get_share("s1"))["cols"], {})
        finally:
            webarchive._EDIT.pop("collections", None)
        r = bot.web_coll(1, {"do": "toggle", "cid": cid, "ids": [a], "on": False})
        self.assertNotIn(a, r["cols"][cid]["ids"])
        self.assertIn("error", bot.web_coll(1, {"do": "new", "name": "  "}))
        db.trash_item(b)
        self.assertNotIn(b, bot.coll_items(cid))
        bot.coll_delete(cid)
        self.assertIsNone(bot.get_share("s1"))                           # ссылка на удалённую — не работает
        self.assertTrue(db.get_item(a))                                  # посты на месте

    def test_bot_screens(self):
        a = _post("Игры", "геймпад")
        ev = _Ev()
        asyncio.run(bot.show_colls(ev))
        self.assertIn("Подборок пока нет", ev.out[-1][0])
        cid = bot.coll_create("На отпуск")
        asyncio.run(bot.show_coll_picker(ev, a))
        datas = [getattr(getattr(x, "type", x), "data", b"") for r in ev.out[-1][1] for x in r]
        self.assertIn(f"colt:{a}:{cid}".encode(), datas)
        bot.coll_toggle(cid, [a], True)
        asyncio.run(bot.show_coll(ev, cid))
        self.assertIn("1 пост", ev.out[-1][0])


class ClipTests(Base):
    def test_key_and_save(self):
        k1 = bot.clip_key()
        self.assertTrue(bot.clip_check(k1))
        self.assertFalse(bot.clip_check("nope"))
        k2 = bot.clip_key(fresh=True)
        self.assertFalse(bot.clip_check(k1))                             # старая кнопка больше не работает
        self.assertTrue(bot.clip_check(k2))
        saved = {}

        class C:
            def is_connected(self):
                return True

        async def meta(url):
            return {}                                                    # сайт не отдал заголовок боту

        async def one(uid, it):
            saved.update(it)
            iid = _post("Статьи", it.get("title") or "")
            return {"status": "saved", "id": iid, "category": "Статьи"}
        with mock.patch.object(bot, "client", C()), mock.patch.object(bot.linkmeta, "fetch_article", meta), \
                mock.patch.object(bot, "_save_one_link", one):
            r = asyncio.run(bot.clip_save(1, "https://example.com/a", "Заголовок из браузера", "", "важная цитата"))
            bad = asyncio.run(bot.clip_save(1, "chrome://settings"))
        self.assertEqual(r["status"], "saved")
        self.assertEqual(saved.get("title"), "Заголовок из браузера")
        self.assertIn("важная цитата", db.get_item(r["id"])["comment"])
        self.assertEqual(bad["status"], "error")

    def test_routes(self):
        from aiohttp import web
        from aiohttp.test_utils import TestClient, TestServer
        key = bot.clip_key()
        got = {}

        async def save(uid, u, t, d, s):
            got.update(uid=uid, u=u, t=t)
            return {"status": "saved", "id": 1}

        async def run():
            app = web.Application()

            async def smart(q):
                return [], ""
            with mock.patch.object(webarchive.db, "all_users", return_value=[5]):
                webarchive.setup(app, get_client=lambda: None, activate_user=lambda u: u, get_icons=lambda: {},
                                 smart_search=smart, get_bot_username=lambda: "b",
                                 clip={"check": bot.clip_check, "save": save})
                async with TestClient(TestServer(app)) as cl:
                    self.assertEqual((await cl.get(f"/clip/5.{key}/")).status, 200)
                    self.assertEqual((await cl.get("/clip/5.wrong/")).status, 404)
                    self.assertEqual((await cl.get(f"/clip/9.{key}/")).status, 404)
                    r = await cl.post(f"/clip/5.{key}/save", json={"u": "https://x.ru/", "t": "X"})
                    self.assertEqual((await r.json())["status"], "saved")
                    sw = await cl.get("/a/sw.js")
                    self.assertEqual(sw.status, 200)
                    self.assertIn("arch-offline", await sw.text())
        asyncio.run(run())
        self.assertEqual(got, {"uid": 5, "u": "https://x.ru/", "t": "X"})


if __name__ == "__main__":
    unittest.main()
