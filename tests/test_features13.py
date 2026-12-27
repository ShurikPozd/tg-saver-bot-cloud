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
import webarchive  # noqa: E402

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


class MoreTests(Base):
    """Редкое спрятано за «⋯ Ещё», но ничего не потерялось; убранного нигде нет."""

    def datas(self, start):
        seen, queue = set(), list(start)
        while queue:
            d = queue.pop()
            if d in seen:
                continue
            seen.add(d)
            if d.startswith(("service", "svc_more", "svc_order", "fold|", "fmore|", "cat:", "cmore|", "card:", "imore:")):
                for _kind, _t, buttons, _kw in self.press(d):
                    queue += [x for _l, x in _rows(buttons)]
        return {bot._kb.LONG_DATA.get(x, x) for x in seen}

    def test_hidden_is_reachable_removed_is_gone(self):
        a = self.post("Игры", "GTA 6 is coming to the new consoles this year, says the developer")
        db.set_category_path("Игры", "Развлечения/Видеоигры")
        got = self.datas(["service", "fold|Развлечения/Видеоигры", "cat:Игры", f"card:{a}"])
        for d in ("unseen", "cal:", "topics:0", "svc_stats", "chrules", "shares", "locked_list", "ai_limits|svc", "btn_help",
                  "auto_order", "subfolders_preview", "merge", "ask", "svc_assist", "reminders", "colls", "tags_section", "dupv",
                  "cleanup", "clipinfo", "webarchive", f"cmt:{a}", f"simi:{a}", f"aiview:{a}", f"hist:{a}", f"itemlock:{a}",
                  f"trn:{a}", "share|Развлечения/Видеоигры", "xpf|Развлечения/Видеоигры", "xpc|Игры", "recatcat|Игры",
                  "catlock|Игры", "sharec|Игры", "caticon:Игры"):
            self.assertIn(d, got)
        self.assertFalse([d for d in got if d.startswith(("ck:", "pvset|", "ghb|", "rdnext"))])
        self.assertNotIn("game_deals", bot.SETTINGS_DEFAULTS)

    def test_locked_post_can_be_unlocked_from_card(self):
        a = self.post("Игры", "GTA 6")
        db.set_item_locked(a, True)
        self.assertIn(f"itemlock:{a}", [d for _t, d in _rows(self.press(f"card:{a}")[-1][2])])

    def test_old_button_and_big_stats(self):
        self.assertEqual(self.press("ck:1"), [])                          # старая кнопка: только всплывашка, без падения
        for i in range(300):
            self.post(f"Папка с довольно длинным названием {i}", f"пост {i}", 100 + i)
        text = self.press("svc_stats")[-1][1]
        self.assertLess(len(text), 4096)
        self.assertIn("… и ещё 260", text)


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

        async def fake(auto=False):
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


class NewMsg:
    """Сообщение пользователя: текст, пересланный пост или своё голосовое."""
    photo = video = gif = audio = document = video_note = None
    grouped_id = chat = None

    def __init__(self, text="", fwd=None, voice=None):
        self.text = self.message = text
        self.fwd_from, self.voice, self.chat_id, self.id = fwd, voice, UID, 900


class PendingYieldsTests(Base):
    def send(self, msg):
        ev = Ev(self.cl, "")
        ev.message = msg
        got = {"ask": [], "saved": []}

        async def ask(_e, q):
            got["ask"].append(q)

        async def save(*a, **kw):
            got["saved"].append(1)

        async def sender():
            return None

        async def voice(_m):
            return "вопрос голосом"
        ev.get_sender = sender
        with mock.patch.object(bot, "do_ask", ask), mock.patch.object(bot, "_save_single", save), \
                mock.patch.object(bot, "_voice_to_text", voice), mock.patch.object(bot, "_pack_file", lambda o: "f"), \
                mock.patch.object(bot, "_media_token", lambda t, o: "u"):
            asyncio.run(bot.on_new_message(ev))
        return got

    def test_forwarded_post_is_saved_not_taken_as_answer(self):
        asyncio.run(bot.ask_prompt(Ev(self.cl, "")))
        got = self.send(NewMsg("Пост из канала", fwd=object()))
        self.assertEqual((got["ask"], len(got["saved"])), ([], 1))
        self.assertIsNone(pending.top(UID))

    def test_text_and_own_voice_are_answers(self):
        asyncio.run(bot.ask_prompt(Ev(self.cl, "")))
        self.assertEqual(self.send(NewMsg("что я сохранял?"))["ask"], ["что я сохранял?"])
        asyncio.run(bot.ask_prompt(Ev(self.cl, "")))
        self.assertEqual(self.send(NewMsg(voice=object()))["ask"], ["вопрос голосом"])

    def test_answer_with_link_preview_is_still_an_answer(self):
        """У текста со ссылкой Telethon отдаёт картинку превью как msg.photo — это не новый пост."""
        from telethon.tl import types
        asyncio.run(bot.ask_prompt(Ev(self.cl, "")))
        m = NewMsg("что я сохранял про https://example.com?")
        m.photo, m.media = object(), types.MessageMediaWebPage(webpage=types.WebPageEmpty(id=1))
        got = self.send(m)
        self.assertEqual((got["ask"], got["saved"]), (["что я сохранял про https://example.com?"], []))
        # а настоящее фото без пересылки — по-прежнему новый пост
        asyncio.run(bot.ask_prompt(Ev(self.cl, "")))
        m = NewMsg("подпись")
        m.photo, m.media = object(), types.MessageMediaPhoto()
        got = self.send(m)
        self.assertEqual((got["ask"], len(got["saved"])), ([], 1))


class ReviewFixTests(AutoApplyTests):
    def test_folder_with_two_subfolders_is_not_dissolved(self):
        self.post("Коты", "Кот")
        self.post("Мемы", "Мем")
        for c in ("Коты", "Мемы"):
            db.set_category_path(c, "Смешное")
        # слияние отменяли раньше — из плана выпало, а «убрать Смешное» осталось
        db.set_setting("auto_rejected", json.dumps(["m:Коты>Мемы"]))
        plan = dict(self.plan(), dissolve=[{"path": "Смешное", "cat": "Мемы"}])
        bot._auto_order_apply(bot._plan_drop_rejected(plan), own_folders=False)
        self.assertIn("Смешное", db.get_folder_paths())

    def test_auto_keeps_my_empty_folder(self):
        self.post("Коты", "Кот")
        self.post("Мемы", "Мем")
        db.create_category("Ремонт", "")
        self.run_auto()
        self.assertIsNotNone(db.get_category_row("Ремонт"))

    def test_undo_lives_a_week_even_after_many_runs(self):
        keys = []
        for i in range(6):
            self.post(f"К{i}", "x", 50 + i)
            keys.append(bot._apply_with_undo(lambda i=i: db.merge_categories(f"К{i}", "Мемы", lock_items=False) or [], [])[2])
        self.assertEqual(set(keys), set(bot._auto_undo_all()))

    def test_similar_in_same_message_and_shared_collection_hides_paths(self):
        a = self.post("Анализы", "Анализ крови")
        db.set_category_path("Анализы", "Здоровье/Врачи")
        self.assertEqual([x[0] for x in self.press(f"simi:{a}")], ["edit"])
        cid = bot.coll_create("Другу")
        bot.coll_toggle(cid, [a], True)
        bot._shares_set({"s": {"kind": "coll", "val": cid}})
        self.assertNotIn("Здоровье", json.dumps(webarchive.archive_data({}, "", None, bot.get_share("s")), ensure_ascii=False))


if __name__ == "__main__":
    unittest.main()
