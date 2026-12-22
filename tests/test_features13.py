"""«Назад» правит то же сообщение, отчёт ночного добора с конкретикой, тихие уведомления,
сортировка без вопросов с отменой. Без сети и Telegram.
Запуск: python -m unittest discover tests"""

import asyncio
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
import pending  # noqa: E402

UID = 777013


def _rows(buttons):
    out = []
    for r in buttons or []:
        for b in (r if isinstance(r, (list, tuple)) else [r]):
            d = getattr(getattr(b, "type", b), "data", None) or getattr(b, "data", None)
            if isinstance(d, bytes):
                out.append((getattr(b, "text", ""), d.decode()))
    return out


class Msg:
    def __init__(self, i):
        self.id = i

    async def edit(self, *a, **kw):
        return self


class Client:
    def __init__(self):
        self.log = []
        self.n = 1000

    async def send_message(self, entity, message="", **kw):
        self.log.append(("new", message, kw.get("buttons"), kw))
        self.n += 1
        return Msg(self.n)

    async def send_file(self, entity, file=None, **kw):
        self.log.append(("file", entity, file, kw))
        return Msg(1)

    async def edit_message(self, entity, mid=None, text=None, **kw):
        self.log.append(("edit", text, kw.get("buttons"), kw))

    async def forward_messages(self, *a, **kw):
        self.log.append(("new", "forward", None, kw))
        return [Msg(1)]

    async def get_messages(self, *a, **kw):
        return []


class Ev:
    def __init__(self, cl, data):
        self.client, self.data = cl, data.encode()
        self.chat_id = self.sender_id = UID
        self.message_id = self.id = 500

    async def answer(self, *a, **kw):
        pass

    async def edit(self, text=None, buttons=None, **kw):
        self.client.log.append(("edit", text, buttons, kw))
        return Msg(500)

    async def respond(self, text="", buttons=None, **kw):
        return await self.client.send_message(UID, text, buttons=buttons, **kw)

    reply = respond

    async def delete(self):
        self.client.log.append(("del", None, None, {}))

    async def get_message(self):
        return None


class Base(unittest.TestCase):
    def setUp(self):
        self.tok = db.use_db_path(os.path.join(tempfile.mkdtemp(), "a.db"))
        db.init_db()
        self.cl = Client()

        async def no_ai(*a, **kw):
            return ""
        for p in (mock.patch.object(bot, "client", self.cl),
                  mock.patch.object(bot._cat, "_groq_chat", no_ai),
                  mock.patch.object(db, "set_current_user", lambda *_a, **_k: None),
                  mock.patch.object(db, "register_user", lambda *_a, **_k: None),
                  mock.patch.object(bot, "BACKUP_CHANNEL_ID", 0)):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(lambda: [pending.pop(UID) for _ in range(50)])

    def tearDown(self):
        db.reset_db_path(self.tok)

    def post(self, cat, text, mid=11):
        return db.save_item(category=cat, content_type="text", summary=text[:60], original_text=text,
                            file_id=None, message_id=mid, chat_id=UID)

    def press(self, data):
        self.cl.log.clear()
        asyncio.run(bot.on_callback(Ev(self.cl, data)))
        return list(self.cl.log)


# что обходчик не нажимает: сеть, ИИ, файлы и необратимое
SKIP = ("recat", "forward:", "xpg", "yes_", "delgo", "art", "trn:", "ghb|", "auto_order", "subfolders_preview", "webarchive",
        "svc_assist", "assistant", "as_", "purge", "merge", "tagrecat", "clipnew", "noop", "backup", "export")
BACK = ("◀️", "⬅️ Назад", "Отмена", "✖")


class BackTests(Base):
    def test_every_back_button_edits_the_same_message(self):
        a = self.post("Игры", "GTA 6 https://example.com/a", 11)
        self.post("Игры", "Скидка на RoboCop", 12)
        self.post("Мемы", "Кот в коробке", 13)
        db.set_category_path("Игры", "Развлечения/Видеоигры")
        db.add_tag("👾", "посмотреть")
        bot.coll_create("На отпуск")
        queue, seen, bad, backs = [f"card:{a}", "back_to_cats", "service", "settings_main", "tags_section", "colls"], set(), [], 0
        while queue and len(seen) < 400:
            d = queue.pop(0)
            if d in seen or d.startswith(SKIP) or not db.get_item(a):
                continue
            seen.add(d)
            try:
                log = self.press(d)
            except Exception as e:
                bad.append((d, "УПАЛО", repr(e)[:120]))
                continue
            for kind, _t, buttons, _kw in log:
                if kind not in ("new", "edit"):
                    continue
                for label, nd in _rows(buttons):
                    if label.startswith(BACK) or "Отмена" in label:
                        backs += 1
                        if nd in ("dismiss", "noop"):
                            continue
                        res = self.press(nd)
                        if any(x[0] == "new" for x in res):
                            bad.append((d, label, nd, [str(x[1])[:50] for x in res if x[0] == "new"]))
                    if nd not in seen:
                        queue.append(nd)
        self.assertGreater(backs, 40)
        self.assertEqual(sorted(set(map(str, bad))), [])

    def test_open_from_list_is_new_reply_but_card_edits(self):
        a = self.post("Игры", "GTA 6", 11)
        log = self.press(f"view:{a}")
        self.assertEqual((log[0][0], log[0][3].get("reply_to")), ("new", 11))
        self.assertEqual([x[0] for x in self.press(f"card:{a}")], ["edit"])
        # вопрос бота после «Отмена» исчезает, а не остаётся строкой в чате
        self.press(f"cmt:{a}")
        self.assertEqual([x[0] for x in self.press("cancel_action")], ["del"])


class NightReportTests(Base):
    def test_names_posts_and_changes(self):
        a, b = self.post("Сериалы", "Вышел Бегущий по лезвию 2099"), self.post("Мемы", "Кот")
        log = [[b, "Мемы"], [a, "Другое"]]
        asyncio.run(bot._recat_finish(UID, {"night": True, "done": 3, "log": log, "chat_id": UID}))
        _k, text, buttons, kw = self.cl.log[-1]
        self.assertIn(f"#{a} Вышел Бегущий по лезвию 2099\n   «Другое» → «Сериалы»", text)
        self.assertIn("остался в «Мемы»", text)
        self.assertLess(text.index(f"#{a} "), text.index(f"#{b} "))       # переехавшие — первыми
        self.assertIn("…и ещё 1.", text)
        self.assertEqual(_rows(buttons)[0][1], f"view:{a}")
        self.assertTrue(kw["silent"])


class QuietTests(Base):
    def test_default_is_silent_reminder_is_not(self):
        cl = Client()
        bot._install_quiet(cl)
        bot._install_quiet(cl)
        asyncio.run(cl.send_message(1, "x"))
        asyncio.run(cl.send_message(1, "⏰", silent=False))
        self.assertEqual([x[3]["silent"] for x in cl.log], [True, False])

    def test_extra_letters_off_once(self):
        db.set_setting("game_deals", "1")
        self.assertTrue(bot.apply_quiet_defaults())
        self.assertEqual({db.get_setting(k, "1") for k in bot.QUIET_OFF}, {"0"})
        db.set_setting("game_deals", "1")                                 # включил сам — больше не трогаем
        self.assertFalse(bot.apply_quiet_defaults())
        self.assertEqual(db.get_setting("game_deals", "0"), "1")
        self.assertEqual(db.get_setting("cleanup_monthly", "1"), "1")

    def test_service_files_go_to_channel_with_fallback(self):
        with mock.patch.object(bot, "BACKUP_CHANNEL_ID", -100):
            asyncio.run(bot._send_service_file(UID, lambda: b"1", "копия"))
            self.assertEqual((self.cl.log[-1][1], self.cl.log[-1][3]["silent"]), (-100, True))
            real = self.cl.send_file

            async def flaky(entity, file=None, **kw):
                if entity == -100:
                    raise RuntimeError("нет доступа")
                return await real(entity, file, **kw)
            with mock.patch.object(self.cl, "send_file", flaky):
                asyncio.run(bot._send_service_file(UID, lambda: b"1", "копия"))
        self.assertEqual(self.cl.log[-1][1], UID)                         # копия не пропала


class AutoApplyTests(Base):
    def plan(self):
        return {"merges": [{"src": "Коты", "dst": "Мемы", "count": 1}], "folders": {}, "subfolders": [],
                "skip_merges": set(), "skip_folders": set(), "skip_sub": set(), "dissolve": [], "skip_dis": set()}

    def run_auto(self):
        self.cl.log.clear()

        async def fake():
            return ["план"], self.plan()
        with mock.patch.object(bot, "_auto_order_plan", fake):
            asyncio.run(bot._auto_order_notify(self.cl, UID, UID))
        return list(self.cl.log)

    def test_apply_undo_and_never_repeat(self):
        a, b = self.post("Коты", "Кот"), self.post("Мемы", "Мем")
        log = self.run_auto()
        self.assertEqual(db.get_item(a)["category"], "Мемы")
        self.assertIn("Коты → Мемы", log[0][1])
        undo = next(d for t, d in _rows(log[0][2]) if d.startswith("aundo:"))
        db.update_item_category(b, "Другое")                              # руками уже после — не трогаем
        self.press(undo)
        self.assertEqual((db.get_item(a)["category"], db.get_item(b)["category"]), ("Коты", "Другое"))
        self.assertEqual(self.run_auto(), [])                             # отменённое само не повторяется
        self.assertEqual(db.get_item(a)["category"], "Коты")

    def test_switch_off_asks_first(self):
        a = self.post("Коты", "Кот")
        self.post("Мемы", "Мем")
        db.set_setting("auto_apply", "0")
        log = self.run_auto()
        self.assertEqual(db.get_item(a)["category"], "Коты")
        self.assertIn("auto_order_apply", [d for _t, d in _rows(log[0][2])])

    def test_weekly_applies_without_recat(self):
        for i in range(12):
            self.post("Коты" if i % 2 else "Мемы", f"пост {i}", 20 + i)

        async def plan(*a, **kw):
            return {"reply": "ок", "actions": []}

        async def res(actions, allowed):
            return actions
        ok = [{"op": "merge_categories", "from": "Коты", "to": "Мемы", "text": "Влить «Коты» в «Мемы»"},
              {"op": "recat_category", "name": "Мемы", "text": "Перераспознать «Мемы»"}]
        with mock.patch.object(bot._cat, "assistant_plan", plan), mock.patch.object(bot.assistant, "resolve_matching", res), \
                mock.patch.object(bot.assistant, "validate", lambda *a: (ok, [])):
            self.assertTrue(asyncio.run(bot.assistant_weekly(UID)))
        self.assertEqual({db.get_item(i)["category"] for i in db.get_item_ids()}, {"Мемы"})
        self.assertNotIn("Перераспознать", self.cl.log[-1][1])

    def test_skipped_subfolder_is_skipped(self):
        for i in range(3):
            self.post("Игры", f"GTA {i}", 30 + i)
        p = {"category": "Игры", "path": "Игры", "topic": "GTA", "ids": db.get_item_ids()}
        plan = dict(self.plan(), merges=[], subfolders=[p], skip_sub={str(id(p))})
        bot._auto_order_apply(plan)
        self.assertEqual({db.get_item(i)["category"] for i in db.get_item_ids()}, {"Игры"})


if __name__ == "__main__":
    unittest.main()
