import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from aawf.store import Store
from aawf.tools import FileWorkspace, Permission, PolicyDenied, Tool
from aawf.trace import export_trace


class StoreAndToolsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.store = Store(self.root / "trace.sqlite")

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def test_append_only_and_versions(self):
        self.store.put("task", "claim", {"id": "c", "status": "proposed"}, "CLAIM_CREATED")
        self.store.put("task", "claim", {"id": "c", "status": "rejected"}, "CLAIM_REJECTED")
        self.assertEqual(self.store.get("task", "claim", "c")["status"], "rejected")
        self.assertEqual(len(self.store.events()), 2)
        for statement in ("DELETE FROM events", "UPDATE events SET body='{}'", "DELETE FROM records"):
            with self.assertRaises(sqlite3.IntegrityError):
                self.store.db.execute(statement)
        self.assertTrue(self.store.verify_integrity())

    def test_task_isolation_and_defensive_records(self):
        self.store.put("a", "artifact", {"id": "x", "content": [1]}, "ARTIFACT_CREATED")
        first = self.store.get("a", "artifact", "x")
        first["content"].append(2)
        self.assertEqual(self.store.get("a", "artifact", "x")["content"], [1])
        with self.assertRaises(ValueError):
            self.store.get("b", "artifact", "x")

    def test_trace_escapes_hostile_content(self):
        attack = '</script><script>alert("injected")</script>'
        self.store.event("t", "TASK_STARTED", {"objective": attack})
        output = export_trace(self.store, "t", self.root / "trace.html")
        html = output.read_text(encoding="utf-8")
        self.assertNotIn(attack, html)
        self.assertIn("\\u003c/script", html)
        self.assertNotIn("innerHTML", html)

    def test_file_confinement(self):
        files = FileWorkspace(self.root / "files")
        files.write("nested/note.txt", "hello")
        self.assertEqual(files.read("nested/note.txt"), "hello")
        for path in ("../escape", "C:/escape", "/escape", "a/../../escape", "a.txt:stream", "NUL", "dir/CON.txt", "a\\b", "a./b", "a /b"):
            with self.subTest(path=path), self.assertRaises(PolicyDenied):
                files.write(path, "bad")
        self.assertFalse((self.root / "escape").exists())

    def test_hard_links_rejected(self):
        files = FileWorkspace(self.root / "files")
        source = self.root / "outside.txt"
        source.write_text("original")
        try:
            os.link(source, files.root / "linked.txt")
        except OSError as exc:
            self.skipTest(f"Hard links unavailable: {exc}")
        with self.assertRaises(PolicyDenied):
            files.write("linked.txt", "overwritten")
        self.assertEqual(source.read_text(), "original")

    def test_high_risk_tools_cannot_be_auto(self):
        with self.assertRaises(ValueError):
            Tool("deploy", "deploy", lambda: None, risk="critical")
        Tool("deploy", "deploy", lambda: None, risk="critical", permission=Permission.APPROVAL_REQUIRED)

    def test_missing_read_and_edit_are_recoverable_without_creating_files(self):
        files = FileWorkspace(self.root / 'files')
        for operation in (lambda: files.read('missing.py'), lambda: files.edit('missing.py', 'old', 'new')):
            with self.assertRaisesRegex(ValueError, 'write_file'):
                operation()
        self.assertEqual(files.list_files()['files'], [])
        with self.assertRaises(PolicyDenied):
            files.read('../missing.py')

    def test_exact_edit_rejects_ambiguity_overflow_and_escape(self):
        files = FileWorkspace(self.root / 'files', max_bytes=100)
        files.write('app.py', 'value = 1\nprint(value)\n')
        files.edit('app.py', 'value = 1\n', 'value = 2\n')
        self.assertIn('value = 2', files.read('app.py'))
        before = files.read('app.py')
        for old, new in [('', 'x'), ('missing', 'x'), ('value', 'x'), ('value = 2', 'x' * 101)]:
            with self.assertRaises(ValueError):
                files.edit('app.py', old, new)
            self.assertEqual(files.read('app.py'), before)
        with self.assertRaises(PolicyDenied):
            files.edit('../outside.py', 'x', 'y')
        tool = next(t for t in files.tools() if t.name == 'edit_file')
        self.assertEqual(tool.permission, Permission.REVIEW_AFTER)
        self.assertEqual(tool.risk, 'medium')
