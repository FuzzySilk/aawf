"""Offline, task-specific comparison of duplicate-policy prose with an audited host check."""
import argparse
import json
import re
from pathlib import Path

from aawf.acceptance_profiles import contract
from aawf.sandbox import source_snapshot
from aawf.store import Store


# Recognize affirmative policy sentences only. Leave other wording for a reader.
PARTY = r"(?P<party>incoming|local)"
OBJECT = r"(?:titles?|records?|rows?|values?)"
ACTION = r"(?:keeps?|uses?|preserves?|retains?|keeping|using|preserving|retaining)"
CONDITION = r"(?:on (?:id )?conflicts?|on duplicate (?:ids?|records?)|when ids? (?:match|conflict))"
PUBLIC_EFFECT = (r"(?:(?:keeping|preserving) local order|appending (?:new|unseen) incoming ids in incoming order"
                 r"|avoiding mutation of either input)")
POLICY = re.compile(rf"{CONDITION},? {ACTION} (?:the )?{PARTY} {OBJECT}", re.I)
TRAILING_POLICY = re.compile(
    rf"(?:the (?:delivered source snapshot|program) implements the user's duplicate-id policy by )?"
    rf"{ACTION} (?:the )?{PARTY} {OBJECT} {CONDITION}"
    rf"(?:, (?:and )?{PUBLIC_EFFECT})*", re.I)
WINNER = re.compile(rf"(?:{CONDITION},? )?(?:the )?{PARTY} (?:title|record|row|value) wins(?: {CONDITION})?", re.I)


def claims(text):
    hits, unclear = [], []
    fence = None
    for line in (text or "").splitlines():
        stripped = line.strip()
        if stripped.startswith(("```", "~~~")):
            marker = stripped[0]
            if not fence or fence == marker:
                fence = None if fence else marker
            continue
        if fence or line.startswith(("    ", "\t")) or stripped.startswith((">", "#")):
            continue
        for sentence in re.split(r"(?<=[.!?])\s+", re.sub(r"^[-*+]\s+", "", stripped)):
            normalized = " ".join(sentence.lower().replace("`id`s", "ids").replace("`id`", "id").rstrip(".!").split())
            for pattern in (POLICY, TRAILING_POLICY, WINNER):
                match = pattern.fullmatch(normalized)
                if match:
                    hits.append({"winner": match["party"], "text": sentence})
                    break
            else:
                if re.search(r"\b(incoming|local)\b", normalized) and re.search(r"conflict|duplicate|\bwins?\b", normalized):
                    unclear.append(sentence)
    if any(hit["winner"] == "local" for hit in hits):
        status = "contradiction"
    elif hits and not unclear:
        status = "recognized claim matches"
    else:
        status = "needs review"
    return {"status": status, "claims": hits, "unclassified": unclear}


def audit(directory):
    directory = Path(directory)
    result = json.loads((directory / "result.json").read_text(encoding="utf-8"))
    files, _, digest = source_snapshot(directory / "files")
    store = Store.readonly(directory / "trace.sqlite")
    try:
        intact = store.verify_integrity()
        events = store.events(result["task_id"])
    finally:
        store.close()
    records = [e["payload"]["record"] for e in events if e["event_type"] == "TASK_COMPLETED"]
    gates = [e["payload"]["record"] for e in events if e["event_type"] == "HOST_ACCEPTANCE_RECORDED"
             and e["payload"]["record"].get("contract") == contract("task_import_v1")
             and e["payload"]["record"].get("source_snapshot_sha256") == digest]
    answer = result.get("answer_or_artifact")
    artifacts = answer.get("artifacts", []) if isinstance(answer, dict) else []
    bound = any(a.get("type") == "program" and a["content"].get("source_snapshot_sha256") == digest for a in artifacts)
    if not (intact and records and {k: v for k, v in records[-1].items() if k != "id"} == result
            and result.get("status") == "completed" and bound and gates and gates[-1]["status"] == "passed"):
        return {"status": "evidence unavailable", "source_sha256": digest}
    documents = {"README": claims(files.get("README.md")), "final summary": claims(answer.get("summary"))}
    statuses = {v["status"] for v in documents.values()}
    status = "recognized claims match"
    if "contradiction" in statuses:
        status = "contradiction"
    elif "needs review" in statuses:
        status = "needs review"
    return {"status": status, "checked_behavior": "incoming title wins", "source_sha256": digest, "documents": documents}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    print(json.dumps(audit(parser.parse_args().directory), indent=2))
