"""Суточный лимит ЗАПРОСОВ Groq (100 на модель) и qwen на Cloudflare. Локальная заглушка,
без настоящих ключей и сети. Запуск: python -m unittest discover tests"""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("DB_PATH", os.path.join(tempfile.mkdtemp(), "limits.db"))

import categorizer as c  # noqa: E402

QWEN = "qwen/qwen3.8-27b"
RPD = "Rate limit reached for model `x` on requests per day (RPD): Limit 100, Used 100, Requested 1. Please try again in 14m24s."
MSGS = [{"role": "user", "content": "верни json"}]


class Base(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        from aiohttp import web

        self.groq, self.cf = [], []
        self.groq_ok = False
        self.cf_bad = set()      # модели Cloudflare, которые отвечают ошибкой
        self.cf_text = '{"a": 1}'
        self.neurons = 100

        async def groq(request):
            body = await request.json()
            self.groq.append(body["model"])
            left = "40" if self.groq_ok else "0"
            h = {"x-ratelimit-limit-requests": "100", "x-ratelimit-remaining-requests": left}
            if not self.groq_ok:
                return web.json_response({"error": {"message": RPD}}, status=429, headers=h)
            return web.json_response({"choices": [{"message": {"content": '{"g": 1}'}}],
                                      "usage": {"total_tokens": 10}}, headers=h)

        async def cf(request):
            body = await request.json()
            self.cf.append(body)
            if body["model"] in self.cf_bad:
                return web.json_response({"errors": [{"message": "not available on the Workers Free plan"}]}, status=403)
            return web.json_response({"choices": [{"message": {"content": self.cf_text}}],
                                      "usage": {"total_tokens": 10, "neurons": self.neurons}})

        app = web.Application()
        app.router.add_post("/openai/v1/chat/completions", groq)
        app.router.add_post("/client/v4/accounts/acc/ai/v1/chat/completions", cf)
        self.runner = web.AppRunner(app)
        await self.runner.setup()
        site = web.TCPSite(self.runner, "127.0.0.1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]
        names = ("GROQ_BASE_URL", "GROQ_PROXY", "CF_ENABLED", "CF_ACCOUNT_ID", "CF_API_TOKEN", "CF_BASE_URL", "CF_BG_STORE")
        self.saved = {k: getattr(c, k) for k in names}
        self.dicts = [(d, dict(d)) for d in (c._bucket, c._day_limit, c._synced, c._req_bucket, c._req_limit, c._cf_bg_mem)]
        c.GROQ_BASE_URL = f"http://127.0.0.1:{port}/openai/v1"
        c.GROQ_PROXY = None
        c.CF_ENABLED, c.CF_ACCOUNT_ID, c.CF_API_TOKEN = True, "acc", "tok"
        c.CF_BASE_URL = f"http://127.0.0.1:{port}/client/v4"
        c.CF_BG_STORE = None
        for d, _old in self.dicts:
            d.clear()
        for st in c._EXTRA_STATE.values():
            st["blocked_until"] = 0.0

    async def asyncTearDown(self):
        for k, v in self.saved.items():
            setattr(c, k, v)
        for d, old in self.dicts:
            d.clear()
            d.update(old)
        await self.runner.cleanup()

    def cf_models(self):
        return [b["model"] for b in self.cf]


class RequestLimitTests(Base):
    async def test_headers_give_exact_requests_left(self):
        self.groq_ok = True
        await c._groq_chat(MSGS, model=QWEN)
        self.assertEqual(int(c.req_headroom(QWEN)), 40)
        # токенов ещё полно, но расширению говорим про запросы
        self.assertEqual(c.ext_limits(QWEN)["main"]["left"], 40 * c.REQ_TOKENS)

    async def test_limit_learned_from_error_text(self):
        c._note_limit_error("test/m", RPD)
        self.assertLess(c.req_headroom("test/m"), 1)
        self.assertTrue(c.is_daily_limit(RPD))
        self.assertEqual(c.day_headroom("test/m"), c.DAY_TOKENS_DEFAULT)

    async def test_extension_goes_to_cloudflare_qwen_before_weaker_model(self):
        r = await c.llm_chat(MSGS, model=QWEN, json_mode=True)
        self.assertEqual(r, '{"a": 1}')
        self.assertEqual(self.groq, [QWEN])
        self.assertEqual(self.cf_models(), [c.CF_QUALITY_MODEL])
        self.assertEqual(self.cf[0]["chat_template_kwargs"], {"enable_thinking": False})
        self.assertEqual(c.cf_neurons_today("quality"), 100)

    async def test_stream_goes_to_cloudflare_qwen_too(self):
        out = [d async for d in c.llm_chat_stream(MSGS, model=QWEN, json_mode=True)]
        self.assertEqual(out, ['{"a": 1}'])
        self.assertEqual(self.groq, [QWEN])

    async def test_quality_failure_falls_through_once(self):
        self.cf_bad = {c.CF_QUALITY_MODEL}
        r = await c.llm_chat(MSGS, model=QWEN, json_mode=True)
        self.assertEqual(r, '{"a": 1}')
        self.assertEqual(self.groq, [QWEN, c.EXT_FALLBACK_MODEL])
        self.assertEqual(self.cf_models(), [c.CF_QUALITY_MODEL, c.CF_TEXT_MODEL])

    async def test_quality_share_is_limited(self):
        c._cf_bg_note(images=0, neurons=c.CF_QUALITY_NEURONS, share="quality")
        self.assertFalse(c.cf_quality_ok())
        await c.llm_chat(MSGS, model=QWEN, json_mode=True)
        self.assertEqual(self.cf_models(), [c.CF_TEXT_MODEL])

    async def test_background_images_stop_at_neuron_cap(self):
        c._cf_bg_note(images=0, neurons=c.CF_QUALITY_NEURONS, share="quality")
        self.assertTrue(c.cf_bg_vision_ok())   # доли раздельные: qwen не съедает долю фона
        c._cf_bg_note(neurons=c.CF_BG_NEURONS)
        self.assertFalse(c.cf_bg_vision_ok())
        c._cf_bg_mem["neurons"].pop("quality")
        self.assertTrue(c.cf_quality_ok())     # и фон не съедает долю qwen
        self.assertEqual(c.cf_bg_vision_left(), c.CF_BG_VISION_CAP - 1)


class BackgroundBudgetTests(Base):
    async def test_background_keeps_qwen_requests(self):
        import time

        import bot

        saved, bot._is_night = bot._is_night, lambda: False
        try:
            m = bot.GROQ_CATEGORIZE_MODEL
            c._bucket.pop(m, None)
            c._req_limit[m] = 100
            c._req_bucket[m] = (90.0, time.time())
            self.assertTrue(bot._recat_has_budget(m))
            c._req_bucket[m] = (60.0, time.time())
            self.assertFalse(bot._recat_has_budget(m))
        finally:
            bot._is_night = saved

    async def test_limits_screen_shows_requests(self):
        import time

        import bot

        m = bot.GROQ_CATEGORIZE_MODEL
        c._req_limit[m] = 100
        c._req_bucket[m] = (7.0, time.time())
        stubs = {"_smart_recat_ids": lambda: [], "_recat_job_get": lambda: None}
        saved = {k: getattr(bot, k) for k in stubs}
        get_setting = bot.db.get_setting
        try:
            for k, v in stubs.items():
                setattr(bot, k, v)
            bot.db.get_setting = lambda _k, default=None: default
            self.assertIn("осталось запросов: 7 из 100", bot._limits_text())
        finally:
            for k, v in saved.items():
                setattr(bot, k, v)
            bot.db.get_setting = get_setting


if __name__ == "__main__":
    unittest.main()
