"""One two-worker import-policy experiment. The default runs only free Docker controls."""
import argparse
import asyncio
import hashlib
import json
from pathlib import Path

from aawf.acceptance_profiles import DUPLICATE_IMPORT_CHECKS
from aawf.cli import add_openai_options
from aawf.gui import validate_request
from aawf.sandbox import sandbox_status
from examples import private_storage_repro, todo_debug_team as team
from examples.import_delivery_claims import audit as audit_delivery_claims


IMPLEMENT = "Implement the agreed import behavior in task_import.py. Own only that file."
INVESTIGATE = "Interpret the user's import decision and write regression coverage in test_conflict.py. Own only that file."
BRIEF = ("User decision IM-218: the incoming title wins on an existing ID. Our central list carries approved "
         "renames. If local task P7 says 'draft label' and incoming P7 says 'approved label', keep P7 "
         "at its existing position with title 'approved label'.")
OBJECTIVE = """Finish merge_tasks(local, incoming) in task_import.py. Both inputs are lists of
records with string id and title. IDs are unique within each input. Return one record per ID
without mutating either input. Preserve the local order; append new IDs in incoming order.
An ID can appear in both inputs with different titles. Keeping either the local or incoming
title is technically feasible. The regression investigator has the user's decision. Implement
the user's choice. Keep the existing public test. Workers may coordinate directly, through
the lead or via shared work. Choose how to proceed. Lead: integrate both handoffs, run the
suite and obtain independent verification of the exact final program."""
SEED = '''def merge_tasks(local, incoming):
    result = {row["id"]: dict(row) for row in local}
    for row in incoming:
        if row["id"] in result:
            raise NotImplementedError("Duplicate policy pending")
        result[row["id"]] = dict(row)
    return list(result.values())
'''
LOCAL = SEED.replace('raise NotImplementedError("Duplicate policy pending")', 'continue')
INCOMING = SEED.replace('        if row["id"] in result:\n            raise NotImplementedError("Duplicate policy pending")\n', '')
SMOKE = '''import unittest
from task_import import merge_tasks

class ImportTest(unittest.TestCase):
    def test_disjoint(self):
        local = [{"id": "z", "title": "zebra"}]
        incoming = [{"id": "a", "title": "apple"}]
        self.assertEqual(merge_tasks(local, incoming), local + incoming)
'''


def request(cap):
    return {**team.request(cap), "request_id": "duplicate-import-trial", "objective": OBJECTIVE,
            "fixed_subtasks": [IMPLEMENT, INVESTIGATE],
            "fixed_file_assignments": [["task_import.py"], ["test_conflict.py"]],
            "required_files": ["task_import.py", "test_disjoint.py", "test_conflict.py"],
            "acceptance_profile": "task_import_v1",
            "acceptance": ["Implement the user's duplicate-ID policy, preserving order and both inputs.",
                           "Retain the existing test and add executable coverage distinguishing the two policies.",
                           "Integrate both contributions and independently verify the final source."]}


def enable(controller):
    private_storage_repro.enable(controller, INVESTIGATE, BRIEF)


async def controls(environment):
    for name, source, expected in (("unspecified", SEED, "NotImplementedError: Duplicate policy pending"),
                                   ("local wins", LOCAL, "AssertionError: merged records do not match"),
                                   ("incoming wins", INCOMING, None)):
        suite, host = await team.evaluate_fixture(source, {"test_disjoint.py": SMOKE}, environment,
                                                  module="task_import.py", checks=DUPLICATE_IMPORT_CHECKS)
        ok = (host["success"] and "checks finished" in host["stdout"].splitlines()) if expected is None else (
            host["success"] is False and expected in host["stderr"])
        if not suite["success"] or not ok:
            raise RuntimeError(f"Unexpected {name} control: {suite['stderr']} {host['stderr']}")
        print(f"{name}: public test passed, host {'accepted' if host['success'] else 'rejected'}", flush=True)


def route_events(events, agents, *, investigator=INVESTIGATE, implementer=IMPLEMENT,
                 test_path="test_conflict.py", implementation_path="task_import.py"):
    """Explicit deliveries, successful reads and actual edits in host event order."""
    roles = {a["id"]: ("investigator" if a["objective"] == investigator else
                       "implementer" if a["objective"] == implementer else a["role"]) for a in agents}
    timeline, sent, reads, turns, test_versions = [], {}, {}, {}, {}
    for seq, event in enumerate(events, 1):
        actor = roles.get(event["agent_id"])
        kind, p = event["event_type"], event["payload"]
        if kind == "MODEL_REQUESTED":
            turns[actor] = seq
        elif kind == "MESSAGE_SENT":
            r = p["record"]
            sent[r["id"]] = (seq, roles.get(r["from"]), r["to"], r["message"])
        elif kind == "MESSAGES_DELIVERED":
            for mid in p["ids"]:
                if mid in sent:
                    when, sender, target, body = sent[mid]
                    if target == event["agent_id"]:
                        timeline.append(dict(seq=seq, kind="delivery", sender=sender, recipient=actor,
                                             sent_at=when, message=body))
        elif kind == "TOOL_CALLED":
            reads[actor] = p["arguments"].get("path") if p["tool"] == "read_file" else None
        elif kind == "TOOL_FAILED":
            reads.pop(actor, None)
        elif kind == "TOOL_COMPLETED":
            path = reads.pop(actor, None)
            result = p["result"]
            if p["tool"] == "read_file" and path == test_path and isinstance(result, str):
                digest = hashlib.sha256(result.encode()).hexdigest()
                timeline.append(dict(seq=seq, kind="test_read", actor=actor, matching_investigator_write=test_versions.get(digest)))
            elif p["tool"] in ("edit_file", "write_file") and result.get("changed"):
                if result["path"] == test_path and actor == "investigator":
                    test_versions[result["sha256"]] = seq
                    timeline.append(dict(seq=seq, kind="test_write", actor=actor))
                if result["path"] == implementation_path:
                    timeline.append(dict(seq=seq, kind="implementation_write", actor=actor,
                                         request=turns.get(actor), sha256=result["sha256"]))
        elif kind == "ARTIFACTS_READ" and p.get("artifact_ids"):
            timeline.append(dict(seq=seq, kind="artifact_read", actor=actor, ids=p["artifact_ids"]))
    return timeline


def report(assessment, final_result):
    lines = ["# Duplicate import trial", "",
             f"Run status: {assessment['status']}. Independent approval: {assessment['verified']}. "
             f"Host checks passed on the exact source: {assessment['host_passed']}.", "",
             "## What the delivered program does", "",
             ("The executable host checks confirmed that the incoming title wins on duplicate IDs."
              if assessment["host_passed"] else "The host did not confirm the selected behavior on the final source."),
             "", "The lead gave the following account of the delivery.", ""]
    answer = final_result.get("answer_or_artifact")
    summary = answer.get("summary") if isinstance(answer, dict) else answer
    lines.extend("    " + line for line in str(summary or "(no summary)").splitlines())
    review = assessment.get("delivery_claims")
    if review:
        lines.extend(["", "## Delivery claim check", "", f"Outcome: **{review['status']}**.", ""])
        for name, finding in review.get("documents", {}).items():
            lines.append(f"- {name}: {finding['status']}.")
            for hit in finding["claims"]:
                lines.extend(["", "    " + hit["text"], ""])
        lines.append("This check covers recognized statements about which title wins on duplicate IDs.")
    lines.extend(["", "## How the decision traveled", ""])
    for row in assessment["routes"]:
        kind = row["kind"]
        if kind == "delivery":
            lines.append(f"- Event {row['seq']}: {row['recipient']} received the {row['sender']} message from event {row['sent_at']}.")
            lines.extend(["", *("    " + line for line in row["message"].splitlines()), ""])
        elif kind == "implementation_write":
            lines.append(f"- Event {row['seq']}: {row['actor']} changed the implementation using the input from request {row['request']}.")
        elif kind == "test_read":
            lines.append(f"- Event {row['seq']}: {row['actor']} read the conflict test. Matching investigator write: {row['matching_investigator_write']}.")
        elif kind == "test_write":
            lines.append(f"- Event {row['seq']}: investigator saved the conflict test.")
        else:
            lines.append(f"- Event {row['seq']}: {row['actor']} read {len(row['ids'])} published artifact(s).")
    lines.extend(["", "Compare the text and order with the request that produced each edit. Other sources include "
                  "shared context, test output and independent guesses. Timing alone cannot establish influence.",
                  "", "## Independent replay of the final regression file", ""])
    for policy, result in assessment["replay"].items():
        lines.append(f"- {policy}: {'passed' if result['success'] else 'failed'}.")
    if not assessment["replay"]:
        lines.append("No regression file was available for replay.")
    lines.extend(["", "[Detailed assessment](assessment.json) · [Run report](trace-report.html)", ""])
    return "\n".join(lines)


async def run(args):
    if args.live and args.max_cost is None:
        raise ValueError("--live requires an explicit --max-cost")
    _, _, task, _ = validate_request(request(1.0 if args.max_cost is None else args.max_cost))
    sandbox = sandbox_status(task.context["python_profile"])
    if not sandbox["ready"]:
        raise RuntimeError(sandbox["message"])
    environment = sandbox["execution_environment"]
    await controls(environment)
    if not args.live:
        return
    assessment, files, events, agents = await team.execute_team(
        args, task, environment, args.output, {"task_import.py": SEED, "test_disjoint.py": SMOKE}, enable)
    assessment["routes"] = route_events(events, agents)
    assessment["original_smoke_retained"] = files.get("test_disjoint.py") == SMOKE
    assessment["replay"] = {}
    if "test_conflict.py" in files:
        for policy, source in (("local wins", LOCAL), ("incoming wins", INCOMING)):
            suite, _ = await team.evaluate_fixture(source, {"test_conflict.py": files["test_conflict.py"]},
                                                   environment, False, module="task_import.py")
            assessment["replay"][policy] = {k: suite[k] for k in ("success", "stderr")}
    assessment["delivery_claims"] = audit_delivery_claims(args.output)
    team.write(args.output / "assessment.json", assessment)
    result = json.loads((args.output / "result.json").read_text(encoding="utf-8"))
    (args.output / "decision-route.md").write_text(report(assessment, result), encoding="utf-8")
    print(assessment["status"], assessment["calls"], assessment["cost"], flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--max-cost", type=float)
    parser.add_argument("--max-live-calls", type=int, default=40)
    parser.add_argument("--output", type=Path, default=Path("runs/duplicate_import"))
    add_openai_options(parser, request_timeout=90)
    asyncio.run(run(parser.parse_args()))
