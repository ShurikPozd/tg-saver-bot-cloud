"""Пояснения к папкам «что сюда класть»: доходят до ИИ, правятся кнопкой, переезжают вместе с именем.
Запуск: python -m unittest discover tests"""

import asyncio
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import bot  # noqa: E402
import database as db  # noqa: E402
from test_features13 import UID, Base, Ev, _rows  # noqa: E402


class FolderNotesTests(Base):
    def setUp(self):
        super().setUp()
        self.item = self.post("Игры", "Новый патч для игры")
        self.post("Моды", "Модпак")
        db.set_category_path("Игры", "Развлечения/Игры")
        db.set_category_path("Моды", "Развлечения/Игры")

    def answer(self, text):
        self.cl.log.clear()
        entry = bot.pending.pop(UID)
        asyncio.run(bot._handle_pending_action(Ev(self.cl, ""), entry["act"], text))

    def test_note_reaches_ai(self):
        asked = []

        async def chat(messages, **kw):
            asked.append(messages)
            return '{"category": "Моды", "summary": "Модпак", "confidence": 0.9}'
        db.set_folder_notes({"Моды": "модпаки  и\nдополнения"})
        with mock.patch.object(bot._cat, "_groq_chat", chat):
            r = asyncio.run(bot._ai_categorize("Вышел модпак", "text", None))
        self.assertEqual(r["category"], "Моды")
        self.assertIn("- Моды — модпаки и дополнения\n", asked[0][1]["content"])
        self.assertIn("- Игры\n", asked[0][1]["content"])

    def test_button_in_both_menus_and_edit(self):
        for menu, name in (("cmore|Моды", "Моды"), ("fmore|Развлечения/Игры", "Игры")):
            log = self.press(menu)
            self.assertIn(f"fnote|{name}", [d for _t, d in _rows(log[-1][2])])
            self.assertIn("Пока не написано", self.press(f"fnote|{name}")[-1][1])
            self.answer("про это")
            self.assertEqual(db.folder_notes()[name], "про это")
            self.assertIn("Сейчас: про это", self.press(f"fnote|{name}")[-1][1])
            self.answer("")                                  # пустое сообщение подсказку не стирает
            self.assertEqual(db.folder_notes()[name], "про это")
            self.press(f"fnote|{name}")
            self.answer("-")
            self.assertNotIn(name, db.folder_notes())
        self.assertNotIn("fnote|", " ".join(d for _t, d in _rows(self.press("fmore|Развлечения")[-1][2])))

    def test_note_moves_with_rename(self):
        db.set_folder_notes({"Моды": "модпаки", "Игры": "игры"})
        self.assertTrue(db.rename_category("Моды", "Дополнения")[0])
        self.assertTrue(db.rename_twin("Игры", "Гейминг"))
        self.assertEqual(db.folder_notes(), {"Дополнения": "модпаки", "Гейминг": "игры"})

    def test_notes_by_owner_api(self):
        r = asyncio.run(bot.web_sort(UID, {"notes": {"Игры": "про игры"}}))
        self.assertEqual((r["ok"], r["notes"]), (True, 1))
        self.assertFalse(asyncio.run(bot.web_sort(UID, {"notes": {"Нет такой": "х", "Моды": "у"}}))["ok"])
        self.assertEqual(db.folder_notes(), {"Игры": "про игры"})


if __name__ == "__main__":
    unittest.main()
