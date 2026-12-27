"""Обновление бота не теряет свежие правки: новый экземпляр просит старый сохраниться до чтения копии.
Запуск: python -m unittest discover tests"""

import asyncio
import inspect
import os
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import bot  # noqa: E402
import database as db  # noqa: E402
from test_features13 import UID, Base  # noqa: E402


class FlushTests(Base):
    def setUp(self):
        super().setUp()
        self.pushed = []

        async def push(path, raw):
            self.pushed.append(raw)
            return True
        for p in (mock.patch.object(bot, "_push_github_file", push), mock.patch.object(bot, "GITHUB_TOKEN", "t"),
                  mock.patch.object(bot, "BOT_TOKEN", "1:test"),
                  mock.patch.object(bot, "_refresh_seed", lambda *_a: None),
                  mock.patch.object(db, "all_users", lambda: [UID])):
            p.start()
            self.addCleanup(p.stop)
        self.post("Игры", "Пост перед обновлением")

    def serve(self, act):
        from aiohttp import web
        from aiohttp.test_utils import TestServer

        async def run():
            app = web.Application()
            app.router.add_post("/api/flush", bot.handler_api_flush)
            async with TestServer(app) as srv:
                with mock.patch.dict(os.environ, {"PUBLIC_URL": str(srv.make_url("/"))}):
                    return await act(str(srv.make_url("/api/flush")))
        return asyncio.run(run())

    def test_old_instance_saves_on_request(self):
        self.assertTrue(self.serve(lambda _u: bot._ask_previous_to_save()))
        self.assertEqual(len(self.pushed), 1)
        self.assertIn("Пост перед обновлением".encode(), bot._maybe_gunzip(self.pushed[0]))
        self.assertTrue(self.serve(lambda _u: bot._ask_previous_to_save()))
        self.assertEqual(len(self.pushed), 1)                  # ничего не менялось — лишней копии нет

    def test_strangers_are_refused(self):
        import aiohttp
        old, now = str(int(time.time()) - 900), str(int(time.time()))

        async def ask(url):
            out = []
            async with aiohttp.ClientSession() as s:
                for h in ({}, {"X-Flush-Time": now, "X-Flush-Sign": "ю"}, {"X-Flush-Time": old, "X-Flush-Sign": bot._flush_sig(old)}):
                    async with s.post(url, headers=h) as r:
                        out.append(r.status)
            return out
        self.assertEqual(self.serve(ask), [403, 403, 403])
        self.assertEqual(self.pushed, [])

    def test_no_previous_instance(self):
        with mock.patch.dict(os.environ, {"PUBLIC_URL": "http://127.0.0.1:9"}):
            self.assertFalse(asyncio.run(bot._ask_previous_to_save(3)))

    def test_asked_before_connecting(self):
        src = inspect.getsource(bot)
        self.assertLess(src.index("await _ask_previous_to_save()"), src.index("await client.start(bot_token=BOT_TOKEN)"))
        self.assertIn('add_post("/api/flush", handler_api_flush)', src)

    def test_bridge_survives_bad_source(self):
        with mock.patch.object(bot, "_install_web_capture", lambda: None):
            r = asyncio.run(bot.web_bridge(UID, {"kind": "cb", "data": "cmore|Игры", "src": "x"}))
        self.assertEqual(r["toasts"], [])


if __name__ == "__main__":
    unittest.main()
