"""«Точнее» в переводе слова (/api/word): только Cloudflare, своя доля нейронов.
Локальная заглушка, без ключей и сети. Запуск: python -m unittest discover tests"""

import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("DB_PATH", os.path.join(tempfile.mkdtemp(), "word.db"))

import bot  # noqa: E402
import categorizer as c  # noqa: E402
from test_request_limit import QWEN, Base  # noqa: E402

SECRET = "test-secret-not-real"
BODY = {"word": "asked back", "phrase": "You're never asked back.", "text": "He corners you. You're never asked back. So I listen."}
GOOD = {"word": "зовут снова", "note": "ask back — пригласить ещё раз", "phrase": "Вас больше не зовут."}


class WordTests(Base):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.old = {k: getattr(bot, k) for k in ("EXT_SECRET", "_cached_owner")}
        bot.EXT_SECRET = SECRET
        bot._cached_owner = lambda: None
        self.cf_text = json.dumps(GOOD, ensure_ascii=False)
        self.neurons = 30

    async def asyncTearDown(self):
        for k, v in self.old.items():
            setattr(bot, k, v)
        await super().asyncTearDown()

    async def call(self, body=None, token=SECRET, raw=None):
        from aiohttp import web
        from aiohttp.test_utils import TestClient, TestServer

        app = web.Application()
        app.router.add_post("/api/word", bot.handler_api_word)
        async with TestClient(TestServer(app)) as cl:
            data = raw if raw is not None else json.dumps(BODY if body is None else body)
            r = await cl.post("/api/word", data=data, headers={"X-Sec-Token": token})
            return r.status, await r.json()

    async def test_answer_comes_from_cloudflare_only(self):
        self.assertEqual(await self.call(), (200, {"ok": True, **GOOD}))
        self.assertEqual(self.groq, [])
        self.assertEqual(self.cf_models(), [c.CF_QUALITY_MODEL])
        sent = self.cf[0]["messages"]
        for part in BODY.values():
            self.assertIn(part, sent[-1]["content"])
        self.assertIn('{"word":', sent[0]["content"])
        self.assertIn("1-4 слова", sent[0]["content"])

    async def test_words_have_their_own_share(self):
        await self.call()
        self.assertEqual(c.cf_neurons_today("word"), 30)
        self.assertEqual(c.cf_neurons_today("quality"), 0)
        c._cf_bg_note(images=0, neurons=c.CF_WORD_NEURONS, share="word")
        self.assertTrue(c.cf_quality_ok())      # сводкам их запас остался
        st, d = await self.call()
        self.assertEqual((st, d["code"]), (429, "limit"))
        self.assertEqual(len(self.cf), 1)
        self.assertEqual(self.groq, [])

    async def test_summaries_do_not_eat_words(self):
        c._cf_bg_note(images=0, neurons=c.CF_QUALITY_NEURONS, share="quality")
        self.assertEqual((await self.call())[0], 200)

    async def test_shares_fit_the_daily_quota(self):
        self.assertLessEqual(c.CF_QUALITY_NEURONS + c.CF_WORD_NEURONS + c.CF_BG_NEURONS, 9000)

    async def test_failures_never_reach_groq(self):
        self.cf_bad = {c.CF_QUALITY_MODEL}
        self.assertEqual((await self.call())[1]["code"], "ai")
        self.cf_bad = set()
        for bad in ("не json", "[1]", '{"word": ""}', '{"word": 5}'):
            self.cf_text = bad
            self.assertEqual((await self.call())[1]["code"], "ai", bad)
        c.CF_ENABLED = False
        self.assertEqual((await self.call())[0], 503)
        self.assertEqual(self.groq, [])

    async def test_extension_chat_still_starts_with_groq(self):
        self.groq_ok = True
        await self.call()
        await c.llm_chat([{"role": "user", "content": "json"}], model=QWEN, json_mode=True)
        self.assertEqual(self.groq, [QWEN])

    async def test_bad_requests(self):
        self.assertEqual((await self.call(token="nope"))[0], 403)
        self.assertEqual((await self.call(raw="не json".encode()))[0], 400)
        self.assertEqual((await self.call(raw="[]"))[0], 400)
        self.assertEqual((await self.call({"word": " "}))[0], 400)
        self.assertEqual((await self.call({"word": "a" * 401}))[0], 400)
        self.assertEqual((await self.call({"word": "a", "text": "x" * 20000}))[0], 413)
        self.assertEqual(self.cf, [])

    async def test_long_selection_is_translated_whole(self):
        await self.call({"word": "I wrote ninety pages over seventy two hours"})
        self.assertIn("целиком", self.cf[0]["messages"][0]["content"])
        self.assertNotIn("1-4 слова", self.cf[0]["messages"][0]["content"])


del Base  # иначе unittest прогонит и чужую основу

if __name__ == "__main__":
    unittest.main()
