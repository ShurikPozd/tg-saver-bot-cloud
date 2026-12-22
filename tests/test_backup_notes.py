"""Копия архива хранит всё, что ввёл пользователь: заметка переживает перезапуск сервера.
Запуск: python -m unittest discover tests"""

import gzip
import json
import os
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("DB_PATH", os.path.join(tempfile.mkdtemp(), "smoke.db"))

import database as db  # noqa: E402


class NotesBackupTests(unittest.TestCase):
    def fresh(self):
        self.path = os.path.join(tempfile.mkdtemp(), "a.db")
        tok = db.use_db_path(self.path)
        self.addCleanup(db.reset_db_path, tok)
        db.init_db()

    def test_note_survives_both_imports(self):
        self.fresh()
        a, b = (db.save_item(category="Кино", content_type="text", summary=x, original_text=x, file_id=None,
                             message_id=i, chat_id=1) for i, x in enumerate(("с заметкой", "без"), 1))
        db.set_item_comment(a, "показать Саше")
        dump = db.export_json()
        self.assertNotIn("comment", next(i for i in dump["items"] if i["id"] == b))
        for load in (lambda: db.import_json(json.loads(json.dumps(dump))),
                     lambda: db.import_json_stream(gzip.compress(json.dumps(dump).encode()))):
            self.fresh()
            load()
            self.assertEqual((db.get_item(a)["comment"], db.get_item(b)["comment"] or ""), ("показать Саше", ""))

    def test_every_post_column_is_in_backup(self):
        """Новая колонка у поста, забытая в копии, — тихая потеря данных. Ловим здесь."""
        self.fresh()
        iid = db.save_item(category="Кино", content_type="text", summary="s", original_text="t", file_id=None,
                           message_id=1, chat_id=1)
        db.set_item_comment(iid, "x")
        with sqlite3.connect(self.path) as c:
            cols = {r[1] for r in c.execute("PRAGMA table_info(saved_items)")}
        self.assertEqual(cols - set(db.export_json()["items"][0]), set())


if __name__ == "__main__":
    unittest.main()
