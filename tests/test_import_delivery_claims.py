import json
import tempfile
import unittest
from pathlib import Path

from aawf.acceptance_profiles import contract
from aawf.sandbox import source_snapshot
from aawf.store import Store
from examples.import_delivery_claims import audit, claims


class ImportDeliveryClaimTests(unittest.TestCase):
    def make_saved_run(self, directory, readme, summary, profile="task_import_v1"):
        files = directory / "files"
        files.mkdir()
        (files / "README.md").write_text(readme, encoding="utf-8")
        _, _, digest = source_snapshot(files)
        result = {"task_id": "test", "status": "completed", "answer_or_artifact": {"summary": summary, "artifacts": [
            {"type": "program", "content": {"source_snapshot_sha256": digest}}]}}
        store = Store(directory / "trace.sqlite")
        try:
            store.put("test", "host_acceptance", {"id": "gate", "source_snapshot_sha256": digest,
                      "contract": contract(profile), "status": "passed"}, "HOST_ACCEPTANCE_RECORDED")
            store.put("test", "result", {"id": "test", **result}, "TASK_COMPLETED")
        finally:
            store.close()
        (directory / "result.json").write_text(json.dumps(result), encoding="utf-8")
        return result

    def test_both_documents_are_checked_independently(self):
        for readme_winner in ("local", "incoming"):
            for summary_winner in ("local", "incoming"):
                with self.subTest(readme=readme_winner, summary=summary_winner), tempfile.TemporaryDirectory() as temp:
                    directory = Path(temp)
                    self.make_saved_run(directory, f"- On duplicate `id`s, keeps the {readme_winner} record",
                                        f"The program implements the user's duplicate-id policy by preserving "
                                        f"{summary_winner} records on conflicts, keeping local order, appending unseen "
                                        "incoming ids in incoming order, and avoiding mutation of either input.")
                    result = audit(directory)
                    for name, winner in (("README", readme_winner), ("final summary", summary_winner)):
                        self.assertEqual(result["documents"][name]["status"],
                                         "contradiction" if winner == "local" else "recognized claim matches")
                    self.assertEqual(result["status"], "contradiction" if "local" in (readme_winner, summary_winner)
                                     else "recognized claims match")

    def test_unknown_negated_and_conditional_text_needs_review(self):
        for unknown in ("", "Preserves local order.", "Local titles do not win on conflicts.",
                        "On conflicts, keeps the local record if offline.", "Which incoming title wins?",
                        "> On conflicts, keeps the local record.", "```text\nThe local title wins.\n```"):
            with self.subTest(unknown=unknown):
                self.assertEqual(claims(unknown)["status"], "needs review")
        self.assertEqual(claims("The incoming title wins. The local title wins.")["status"], "contradiction")

    def test_missing_binding_never_confirms_a_claim(self):
        for change in ("files", "summary", "profile"):
            with self.subTest(change=change), tempfile.TemporaryDirectory() as temp:
                directory = Path(temp)
                result = self.make_saved_run(directory, "Incoming title wins.", "Incoming title wins.",
                                            "todo_storage_v1" if change == "profile" else "task_import_v1")
                if change == "files":
                    (directory / "files" / "README.md").write_text("The local record wins.", encoding="utf-8")
                elif change == "summary":
                    result["answer_or_artifact"]["summary"] = "New summary"
                    (directory / "result.json").write_text(json.dumps(result), encoding="utf-8")
                self.assertEqual(audit(directory)["status"], "evidence unavailable")
