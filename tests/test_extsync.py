"""Общее состояние расширения для нескольких компьютеров (/api/ext-sync).
Без сети: Telegram подменяется. Запуск: python -m unittest discover tests"""

import asyncio
import base64
import gzip
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("DB_PATH", os.path.join(tempfile.mkdtemp(), "smoke.db"))

import bot  # noqa: E402
import database as db  # noqa: E402
import extsync  # noqa: E402
from test_save_video import OWNER, SECRET  # noqa: E402


def pack(ids, **extra):
    d = {"v": 1, "q": {i: {"i": 1} for i in ids}, "ord": list(ids), "oa": 0, "n": {}, **extra}
    return gzip.compress(json.dumps(d).encode())


def unpack(b64):
    return json.loads(gzip.decompress(base64.b64decode(b64)))


class ExtSync(unittest.TestCase):
    def setUp(self):
        self.tok = db.use_db_path(os.path.join(tempfile.mkdtemp(), "a.db"))
        db.init_db()
        self.old = {k: getattr(bot, k) for k in ("EXT_SECRET", "OWNER_ID", "_yq_backup_soon", "_activate_user")}
        self.soon = []
        bot.EXT_SECRET = SECRET
        bot.OWNER_ID = str(OWNER)
        bot._yq_backup_soon = lambda: self.soon.append(1)
        bot._activate_user = lambda uid: uid
        bot._ext_sync_hits.clear()

    def tearDown(self):
        for k, v in self.old.items():
            setattr(bot, k, v)
        db.reset_db_path(self.tok)

    def call(self, query, data=None, token=SECRET):
        from aiohttp import web
        from aiohttp.test_utils import TestClient, TestServer

        async def run():
            app = web.Application()
            app.router.add_post("/api/ext-sync", bot.handler_api_ext_sync)
            async with TestClient(TestServer(app)) as cl:
                r = await cl.post("/api/ext-sync" + query, data=data, headers={"X-Sec-Token": token})
                return r.status, await r.json()

        return asyncio.run(run())

    def test_two_computers(self):
        self.assertEqual(self.call("?have="), (200, {"ok": True, "rev": ""}))
        st, a = self.call("?base=", pack(["dQw4w9WgXcQ"]))
        self.assertEqual(st, 200, a)
        self.assertEqual(self.soon, [1])  # уйдёт в копию архива
        self.assertNotIn("state", self.call(f"?have={a['rev']}")[1])  # нового нет — лишнего не шлём
        st, b = self.call("?have=")
        self.assertEqual(unpack(b["state"])["ord"], ["dQw4w9WgXcQ"])
        # второй пишет по старому отпечатку — не затирает, а получает свежее
        st, c = self.call("?base=", pack(["jNQXAC9IVRw"]))
        self.assertEqual((st, c["code"], c["rev"]), (409, "conflict", a["rev"]))
        self.assertEqual(unpack(c["state"])["ord"], ["dQw4w9WgXcQ"])
        st, d = self.call(f"?base={a['rev']}", pack(["dQw4w9WgXcQ", "jNQXAC9IVRw"]))
        self.assertEqual(st, 200)
        self.assertEqual(unpack(self.call("?have=")[1]["state"])["ord"], ["dQw4w9WgXcQ", "jNQXAC9IVRw"])
        self.assertEqual(self.soon, [1, 1])

    def test_lost_state_is_a_conflict_without_state(self):
        st, d = self.call("?base=abc", pack([]))
        self.assertEqual((st, d["rev"]), (409, ""))
        self.assertNotIn("state", d)

    def test_rejects(self):
        self.assertEqual(self.call("?have=", token="no")[0], 403)
        self.assertEqual(self.call("?base=", b"")[0], 400)
        self.assertEqual(self.call("?base=", b"{}")[0], 400)
        self.assertEqual(self.call("?base=", gzip.compress(b"[]"))[0], 400)
        self.assertEqual(self.call("?base=", gzip.compress(b'{"v":2,"q":{}}'))[0], 400)
        self.assertEqual(self.call("?base=", b"\x1f\x8b" + os.urandom(extsync.MAX_BODY))[0], 413)
        self.assertEqual(extsync.load()["rev"], "")

    def test_rate_limit(self):
        n, _ = bot.EXT_SYNC_LIMIT
        import time
        bot._ext_sync_hits[:] = [time.time()] * n
        self.assertEqual(self.call("?have=")[0], 429)

    def test_survives_archive_backup(self):
        _, a = self.call("?base=", pack(["dQw4w9WgXcQ"]))
        dump = json.loads(json.dumps(db.export_json() if not isinstance(db.export_json(), (str, bytes)) else json.loads(db.export_json())))
        self.assertTrue(any(s["key"] == extsync.SETTING and a["rev"] in s["value"] for s in dump["settings"]))


if __name__ == "__main__":
    unittest.main()
