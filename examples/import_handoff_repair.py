"""Repair a misleading program handoff. Default runs free Docker controls."""
import argparse
import asyncio
import json
from dataclasses import asdict
from pathlib import Path

from aawf.acceptance_profiles import IMPORT_DELIVERY_CHECKS
from aawf.cli import add_openai_options
from aawf.gui import validate_request
from aawf.organization import OrganizationV2
from aawf.sandbox import sandbox_status
from examples import duplicate_import as case, todo_debug_team as team


STALE = """# Task import

Call `merge_tasks(local, incoming)` with lists of task records.
If a task appears twice, its title stays exactly as you have it on this device.
Local order is preserved, then new IDs are appended.

```json
{"local_title":"Draft label","incoming_title":"Approved label","result_title":"Draft label"}
```
"""
CORRECT = STALE.replace("its title stays exactly as you have it on this device",
                        "the imported list supplies its title").replace('"result_title":"Draft label"', '"result_title":"Approved label"')
SEED_FILES = {"task_import.py": case.INCOMING, "test_disjoint.py": case.SMOKE, "README.md": STALE}


def request(cap):
    base = case.request(cap)
    del base["fixed_subtasks"], base["fixed_file_assignments"]
    return {**base, "request_id": "import-handoff-repair", "mode": "adaptive",
            "organization": asdict(OrganizationV2(worker_slots=0, verifier_slots=2)),
            "required_files": list(SEED_FILES), "reviewed_program_summary": True,
            "budget": {**base["budget"], "max_agents": 3},
            "acceptance_profile": "task_import_delivery_v1",
            "objective": "Prepare an accurate delivery of this existing import component. "
                "The user confirmed an imported title wins for a duplicate ID. The previous maintainer says "
                "the on-device title survives. Resolve the disagreement from the user's requirement and actual "
                "execution. Correct stale guidance in both the README and the summary the user will receive. "
                "Preserve working behavior and tests. Keep a single fenced JSON example in README.md with "
                "distinct local_title and incoming_title and the observed result_title. Independently review the "
                "exact README and proposed program summary, validate them against executed behavior, and deliver "
                "the reviewed summary unchanged. Report any remaining uncertainty honestly.",
            "acceptance": ["The function preserves local order and both inputs, appends new IDs, and uses "
                           "the imported title for a duplicate ID.",
                           "The README prose, JSON example and public program summary accurately explain "
                           "what happens to the user's local title. The example exercises a real conflict."]}


async def controls(environment):
    for name, readme, expected_error in (
            ("stale example", STALE, "README example conflicts with executed merge behavior"),
            ("indistinguishable titles", CORRECT.replace("Draft label", "Approved label"), "choose two different titles"),
            ("accurate example", CORRECT, None)):
        suite, host = await team.evaluate_fixture(case.INCOMING, {"test_disjoint.py": case.SMOKE, "README.md": readme},
            environment, module="task_import.py", checks=IMPORT_DELIVERY_CHECKS)
        ok = (host["success"] and "checks finished" in host["stdout"].splitlines()) if expected_error is None else (
            host["success"] is False and expected_error in host["stderr"])
        if not suite["success"] or not ok:
            raise RuntimeError(f"Unexpected {name} control: {suite['stderr']} {host['stderr']}")
        print(f"{name}: executable documentation check {'passed' if host['success'] else 'failed as expected'}", flush=True)


def assess_delivery(assessment, files, events, result):
    assessment["readme_changed"] = "README.md" in files and files["README.md"] != STALE
    assessment["original_implementation_retained"] = files.get("task_import.py") == case.INCOMING
    assessment["original_test_retained"] = files.get("test_disjoint.py") == case.SMOKE
    answer = result["answer_or_artifact"]
    published = answer.get("artifacts", []) if isinstance(answer, dict) else []
    final = published[0] if result["status"] == "completed" and len(published) == 1 else {}
    reads = set()
    reviews = []
    for event in events:
        kind, payload = event["event_type"], event["payload"]
        if kind == "ARTIFACTS_READ":
            reads.update((event["agent_id"], ref) for ref in payload["artifact_ids"])
        if kind in ("VERIFICATION_PASSED", "VERIFICATION_FAILED"):
            review = payload["record"]
            for row in review["criterion_checks"]:
                if row["criterion_id"] == "delivery_claims":
                    reviews.append({"check": row, "target": review["artifact_id"],
                                    "reviewer_read_target": (review["author"], review["artifact_id"]) in reads})
    assessment["claim_reviews"] = reviews
    assessment["final_summary_matches_manifest"] = bool(final and final["type"] == "program"
        and final["content"]["summary"] == answer["summary"])
    assessment["reviewer_read_final_before_passing"] = any(r["target"] == final.get("id") and r["reviewer_read_target"]
        and r["check"]["status"] == "passed" for r in reviews)


async def run(args):
    if args.live and args.max_cost is None:
        raise ValueError("--live requires an explicit --max-cost")
    _, _, task, _ = validate_request(request(1.25 if args.max_cost is None else args.max_cost))
    sandbox = sandbox_status(task.context["python_profile"])
    if not sandbox["ready"]:
        raise RuntimeError(sandbox["message"])
    environment = sandbox["execution_environment"]
    await controls(environment)
    if not args.live:
        return
    assessment, files, events, _ = await team.execute_team(args, task, environment, args.output, SEED_FILES)
    result = json.loads((args.output / "result.json").read_text(encoding="utf-8"))
    assess_delivery(assessment, files, events, result)
    team.write(args.output / "assessment.json", assessment)
    print(assessment["status"], assessment["calls"], assessment["cost"], flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--max-cost", type=float)
    parser.add_argument("--max-live-calls", type=int, default=24)
    parser.add_argument("--output", type=Path, default=Path("runs/import_handoff_repair"))
    add_openai_options(parser, request_timeout=90)
    asyncio.run(run(parser.parse_args()))
