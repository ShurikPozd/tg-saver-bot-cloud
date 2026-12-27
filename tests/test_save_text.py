"""POST /api/save-text: выделенный текст со страницы → пост архива.
Без сети: Telegram и Groq подменяются (как в test_save_links). Запуск: python -m unittest discover tests"""

import asyncio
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
import savelinks  # noqa: E402
import savetext  # noqa: E402
import webarchive  # noqa: E402

from telethon.extensions import markdown  # noqa: E402
from test_save_links import Base as LinksBase  # noqa: E402
from test_save_video import OWNER, SECRET  # noqa: E402

PAGE = "https://example.com/blog/post"
SHORTS = "https://www.youtube.com/shorts/5mWHAIxn0zA"
PARA = "Если бы Эггман действительно ненавидел Метал Соника, он бы не стал его чинить. "


def q(text="Короткая мысль.", url=PAGE, **kw):
    return {"text": text, "url": url, "title": "Заметка", "site": "example.com", **kw}


def long_text(n):
    out = []
    while sum(map(len, out)) < n:
        out.append(f"Абзац {len(out)}. " + PARA * 4)
    return "\n\n".join(s.strip() for s in out)


class Base(LinksBase):
    def setUp(self):
        super().setUp()
        self.stub(bot, "SAVE_LINKS_RESEND_PAUSE", 0)

    def send(self, body, secret=SECRET, raw=None):
        from aiohttp import web
        from aiohttp.test_utils import TestClient, TestServer

        async def run():
            app = web.Application()
            app.router.add_post("/api/save-text", bot.handler_api_save_text)
            async with TestClient(TestServer(app)) as cl:
                data = raw if raw is not None else json.dumps(body, ensure_ascii=False).encode("utf-8", "surrogatepass")
                r = await cl.post("/api/save-text", data=data, headers={"X-Sec-Token": secret})
                return r.status, await r.json()
        return asyncio.run(run())

    def texts(self):
        """Сообщения с самим текстом (без служебного «⏳»)."""
        return [m for m in self.client.messages if not m[1].startswith("⏳")]


class PureTests(unittest.TestCase):
    def test_clean_keeps_paragraphs_and_indent(self):
        t = savetext.clean_text("  a\r\n\r\n\r\n\r\n    b\u00a0c  \u200b\n〔распознано〕\ud83d x👨‍👩‍👧\n")
        self.assertEqual(t, "a\n\n    b c\n[распознано] x👨‍👩‍👧")

    def test_split_loses_nothing_and_fits(self):
        for text in (long_text(9000), "слово " * 2000, "я" * 9000, "😀" * 5000, "a\n" * 5000):
            text = savetext.clean_text(text)
            msgs = savetext.messages(text, "Название", PAGE)
            self.assertTrue(all(savetext.u16(m) <= savelinks.MSG_MAX for m in msgs))
            got = "".join(m.rpartition("\n\n" + savelinks.SOURCE_MARK)[0] for m in msgs)
            self.assertEqual("".join(got.split()), "".join(text.split()))
            self.assertIn(f"· 1/{len(msgs)}\n{PAGE}", msgs[0])

    def test_split_prefers_paragraphs(self):
        msgs = savetext.messages(long_text(9000), "Н", PAGE)
        self.assertTrue(all(m.startswith("Абзац ") for m in msgs))

    def test_exact_limit_is_one_message(self):
        room = savelinks.MSG_MAX - savetext.u16(savetext.footer("Н", PAGE)) - 2
        self.assertEqual(len(savetext.messages("я" * room, "Н", PAGE)), 1)
        self.assertEqual(len(savetext.messages("я" * (room + 1), "Н", PAGE)), 2)

    def test_huge_url_and_caption(self):
        url = PAGE + "?" + "a" * 2000
        q1 = savetext.parse_request(q(long_text(30000), url, title="Т" * 300))
        self.assertTrue(all(savetext.u16(m) <= savelinks.MSG_MAX for m in savetext.messages(q1["text"], q1["title"], url)))
        self.assertLessEqual(savetext.u16(savetext.file_caption(q1)), savelinks.CAPTION_MAX)
        q2 = savetext.parse_request(q("😀" * 30000))
        self.assertLessEqual(savetext.u16(savetext.file_caption(q2)), savelinks.CAPTION_MAX)
        self.assertEqual(savetext.file_name('a/b: "c"?.'), "a b c.txt")

    def test_anchor_only_same_page(self):
        ok = PAGE + "#:~:text=%D0%BA(1)"
        self.assertEqual(savetext.parse_request(q(anchor=ok))["anchor"], PAGE + "#:~:text=%D0%BA%281%29")
        for bad in ("https://evil.example/#:~:text=x", PAGE + "#x", "javascript:1#:~:text=", PAGE + "#:~:text=a b"):
            self.assertEqual(savetext.parse_request(q(anchor=bad))["anchor"], "")

    def test_split_source(self):
        stored = savetext.stored_text(savetext.parse_request(q()))
        self.assertEqual(savelinks.split_source(stored)[0], "Короткая мысль.")
        self.assertEqual(savelinks.split_source("просто пост " + PAGE), ("просто пост " + PAGE, ""))
        self.assertEqual(savelinks.split_source(None), ("", ""))
        aux = stored + "\n\n〔распознано〕\nпревью"
        self.assertEqual(savelinks.split_source(aux)[0], "Короткая мысль.")

    def test_shorten_keeps_source(self):
        s = savetext.shorten(savetext.stored_text(savetext.parse_request(q(long_text(5000)))), 1500)
        self.assertLessEqual(len(s), 1500)
        self.assertTrue(s.endswith(PAGE))
        self.assertEqual(savetext.shorten("б" * 2000, 1500), "б" * 1500)


class SaveTests(Base):
    def test_short(self):
        st, d = self.send(q("Мысль про Соника"))
        self.assertEqual((st, d["status"], d["category"], d["parts"], d["file"]), (200, "saved", "Аниме", 1, False))
        (chat, text, kw, msg), = self.texts()
        self.assertEqual((chat, text), (OWNER, f"Мысль про Соника\n\n✂️ Со страницы: Заметка\n{PAGE}"))
        self.assertTrue(kw["link_preview"])
        it = db.get_item(d["id"])
        self.assertEqual((it["original_text"], it["message_id"], it["content_type"]), (text, msg.id, "text"))
        self.assertIn("Мысль про Соника", self.calls["categorize"][0])

    def test_title_is_link_to_place(self):
        anchor = PAGE + "#:~:text=abc"
        self.send(q("😀 Мысль", anchor=anchor))
        _, text, kw, _ = self.texts()[0]
        e, = kw["formatting_entities"]
        raw = text.encode("utf-16-le")
        self.assertEqual(raw[e.offset * 2:(e.offset + e.length) * 2].decode("utf-16-le"), "Заметка")
        self.assertEqual(e.url, anchor)

    def test_no_preview_when_text_has_links(self):
        self.send(q("см. https://other.example/x"))
        self.assertFalse(self.texts()[0][2]["link_preview"])

    def test_long_is_one_item_several_messages(self):
        text = long_text(9000)
        st, d = self.send(q(text))
        self.assertEqual((st, d["parts"], len(self.texts())), (200, 3, 3))
        self.assertEqual(db.get_total_items(d["category"]), 1)
        self.assertEqual(savelinks.split_source(db.get_item(d["id"])["original_text"])[0], text)
        self.assertEqual(len(self.calls["categorize"]), 1)

    def test_very_long_is_file(self):
        text = long_text(20000)
        st, d = self.send(q(text))
        self.assertEqual((st, d["parts"], len(self.texts()), len(self.client.files)), (200, 1, 0, 1))
        _, name, caption, _ = self.client.files[0]
        self.assertEqual(name, "Заметка.txt")
        self.assertTrue(caption.endswith(PAGE))
        self.assertEqual(savelinks.split_source(db.get_item(d["id"])["original_text"])[0], text)

    def test_repeat_and_other_piece(self):
        _, a = self.send(q("Первый кусок"))
        _, b = self.send(q("Первый  кусок\n", title="(12) Заметка"))
        _, c = self.send(q("Второй кусок"))
        self.assertEqual((b["status"], b["id"], c["status"]), ("exists", a["id"], "saved"))
        self.assertEqual(len(self.texts()), 2)
        for url in ("http://localhost:3000/a", SHORTS, "https://ru.wikipedia.org/wiki/Python_(язык)",
                    "https://en.wikipedia.org/wiki/Murphy's_law", "https://x.ru/a?q=[1]"):
            self.assertEqual([self.send(q("Кусок", url))[1]["status"] for _ in range(2)], ["saved", "exists"])

    def test_page_and_video_still_saved_after_quote(self):
        """Отрывок с YouTube — не повод считать, что само видео уже в архиве."""
        self.send(q("Комментарий", SHORTS))
        st, d = self.each({"url": SHORTS, "title": "Видео"})
        self.assertEqual(d["results"][0]["status"], "saved")
        db.trash_item(d["results"][0]["id"])

        async def thumb(video_id, timeout=10):
            return None
        self.stub(bot.ytvideo, "fetch_thumb", thumb)
        bot._save_video_times.clear()
        v = {"videoId": "5mWHAIxn0zA", "title": "Видео", "channel": "К", "len": 5, "tldr": "т"}
        st, d = asyncio.run(bot.save_video(bot.ytvideo.parse_request(v)))
        self.assertEqual((st, d["status"]), (200, "saved"))
        st, d = asyncio.run(bot.save_video(bot.ytvideo.parse_request(v)))
        self.assertEqual(d["status"], "exists")

    def test_message_matches_item(self):
        """Проверка «пост совпадает со своим сообщением» не должна счесть отрывок битым."""
        for text in ("Да", "Мысль *со* звёздами_и `кодом`", "[1 сноска без конца", "https://a.ru/1 https://a.ru/2",
                     long_text(9000)):
            self.client.messages.clear()
            st, d = self.send(q(text, title="Как [это] работает", anchor=PAGE + "#:~:text=a(b)"))
            _, sent, kw, _ = self.texts()[0]

            class Msg:
                text = markdown.unparse(sent, kw["formatting_entities"] or [])
                raw_text = sent
            self.assertTrue(bot._origin_matches(db.get_item(d["id"]), Msg), text[:30])
            Msg.raw_text = "Совсем другое сообщение"
            self.assertFalse(bot._origin_matches(db.get_item(d["id"]), Msg), text[:30])

    def test_resend_long_sends_all(self):
        _, d = self.send(q(long_text(9000)))
        first = [m[1] for m in self.texts()]
        self.client.messages.clear()

        async def gone(client, item):          # первое сообщение удалили из чата
            return []
        self.stub(bot, "_origin_messages_checked", gone)
        self.assertTrue(asyncio.run(bot.send_item_to_chat(OWNER, d["id"])))
        self.assertEqual([m[1] for m in self.client.messages], first)

    def test_reclassify_keeps_full_text(self):
        """Файл со списком ссылок: перераспознавание не меняет полный текст на подпись к файлу."""
        text = "\n".join(f"https://site.ru/{i}/{'a' * 30}" for i in range(600))
        _, d = self.send(q(text))
        before = db.get_item(d["id"])

        async def never(*a, **kw):
            raise AssertionError("сообщение перечитывать незачем")
        self.client.get_messages = never
        for refetch in (None, True):
            self.assertTrue(asyncio.run(bot._recat_text(before, refetch)))
        self.assertEqual(db.get_item(d["id"])["original_text"], before["original_text"])

    def test_web_view_keeps_link(self):
        _, d = self.send(q(long_text(9000)))
        x = savetext.shorten(db.get_item(d["id"])["original_text"], 1500)
        self.assertIn(PAGE, x)
        self.assertTrue(hasattr(webarchive, "savetext"))

    def test_errors(self):
        self.assertEqual(self.send(q(), secret="x")[0], 403)
        for bad in (q("  \n"), q(url="chrome://x"), {"url": PAGE}, [], q(text=5)):
            self.assertEqual(self.send(bad)[0], 400)
        self.assertEqual(self.send(q("я" * (savetext.TEXT_MAX + 1)))[0], 413)
        self.assertEqual(self.send(None, raw=b"x" * (savetext.MAX_BODY + 1))[0], 413)
        self.client.connected = False
        self.assertEqual(self.send(q())[1]["code"], "tg_offline")
        self.assertEqual(self.client.messages, [])

    def test_send_fails(self):
        orig = self.client.send_message
        fail = {"from": 0}

        async def send(chat, text, **kw):
            if "· 2/3" in text or fail["from"]:
                raise RuntimeError("FLOOD")
            return await orig(chat, text, **kw)
        self.client.send_message = send
        st, d = self.send(q(long_text(9000)))
        self.assertEqual((st, d["status"], d["unsent"]), (200, "saved", 1))      # в архиве — целиком
        fail["from"] = 1
        st, d = self.send(q("ещё"))
        self.assertEqual((st, d["code"]), (502, "tg_send"))
        self.assertEqual(db.get_total_items("Аниме"), 1)

    def test_rate_shared_with_links(self):
        import time
        bot._save_links_times[:] = [time.time()] * bot.SAVE_LINKS_RATE[0]
        st, d = self.send(q())
        self.assertEqual((st, d["code"]), (429, "rate"))
        self.assertGreater(d["retryAfter"], 0)

    def test_routes(self):
        with open(bot.__file__, encoding="utf-8") as f:
            src = f.read()
        self.assertIn('add_post("/api/save-text", handler_api_save_text)', src)
        self.assertIn('add_options("/api/save-text", handler_options)', src)


if __name__ == "__main__":
    unittest.main()
