"""Paired modes, feature ablations, agent-cap curves, and honest missing metrics."""
import csv
import json
from dataclasses import asdict, replace
from pathlib import Path

from .benchmarks import builtin_cases, ScriptedProvider
from .models import Budget, Features, Task
from .runtime import Controller
from .store import Store
from .tools import Registry


def score(result, expected):
    artifacts = result.answer_or_artifact.get("artifacts", [])
    # Only the declared final artifact counts; intermediate matches cannot pass.
    finals = [a for a in artifacts if a["id"] in result.evidence]
    return float(result.status == "completed" and len(finals) == 1 and finals[0]["content"] == expected)


def metrics(result, events):
    from datetime import datetime
    def first_elapsed(event_type):
        first = next((e for e in events if e["event_type"] == event_type), None)
        return (datetime.fromisoformat(first["timestamp"]) - datetime.fromisoformat(events[0]["timestamp"])).total_seconds() if first else None
    counts = {}
    for event in events:
        counts[event["event_type"]] = counts.get(event["event_type"], 0) + 1
    reports = result.verification_summary
    rejected = sum(r["verdict"] == "failed" for r in reports)
    return {"wall_clock_time": result.elapsed_time, "total_tokens": result.cost["total_tokens"],
            "external_cost": result.cost["external_cost"], "tool_calls": result.cost["tool_calls"],
            "model_cost": result.cost["model_cost"], "tool_cost": result.cost["tool_cost"],
            "agents_used": result.agents_used, "messages": counts.get("MESSAGE_SENT", 0),
            "messages_per_agent": counts.get("MESSAGE_SENT", 0) / result.agents_used,
            "duplicates_prevented": counts.get("DUPLICATE_PREVENTED", 0),
            "verification_failures": rejected, "verified": result.verified,
            "time_to_first_artifact": first_elapsed("ARTIFACT_CREATED"),
            "time_to_first_passing_verification": first_elapsed("VERIFICATION_PASSED"),
            # These require labels or richer workloads; do not invent values.
            "unsupported_claim_rate": None, "useful_message_rate": None,
            "duplicate_work_rate": None, "false_accept_rate": None, "false_reject_rate": None}


def efficiency(base, candidate):
    # Explicit multiplicative ratios; undefined denominators stay null.
    if not base["quality"] or not candidate["wall_clock_time"] or not base["external_cost"] or not candidate["external_cost"]:
        return None
    return ((candidate["quality"] / base["quality"]) * (base["wall_clock_time"] / candidate["wall_clock_time"])
            / (candidate["external_cost"] / base["external_cost"]))


def make_task(case, features=None, budget=None):
    features = features or Features()
    budget = budget or Budget()
    verify = features.verification and features.mode != "single" and budget.max_agents >= 2
    if features.mode == "single":
        budget = replace(budget, max_agents=1)
    fixed = tuple(f"Inspect partition {i} of 3" for i in range(3)) if features.mode == "fixed" else ()
    return Task(case.objective, acceptance_criteria=("Return the complete findings object using the specified output contract.",),
                context=case.public_context(), budget=budget, features=features, require_verification=verify, fixed_subtasks=fixed)


async def run_evaluations(output: Path, cases=None, provider_factory=ScriptedProvider,
                          repetitions=1, ablations=False, scaling=False, budget=None, provider_label="scripted"):
    if repetitions < 1:
        raise ValueError("repetitions must be positive")
    output.mkdir(parents=True, exist_ok=True)
    cases = builtin_cases() if cases is None else cases
    budget = budget or Budget()
    variants = [("single", Features(mode="single", verification=False), budget),
                ("fixed", Features(mode="fixed", peer_messaging=False), budget),
                ("adaptive", Features(), budget)]
    if budget.max_agents < 5:
        raise ValueError("The fixed baseline needs 5 lifetime slots: lead, 3 workers, verifier")
    if ablations:
        variants += [(f"no_{name}", replace(Features(), **{name: False}), budget)
                     for name in ("peer_messaging", "shared_workspace", "context_forking", "verification", "agent_visibility")]
    if scaling:
        variants += [(f"cap_{n}", Features(mode="single", verification=False) if n == 1 else Features(), replace(budget, max_agents=n)) for n in (1, 2, 4, 8)]
    rows = []
    with_store = Store(output / "traces.sqlite")
    try:
        for case in cases:
            for repetition in range(repetitions):
                # Rotate execution order between repetitions to reduce warmup bias.
                order = variants[repetition % len(variants):] + variants[:repetition % len(variants)]
                for variant, features, limits in order:
                    task = make_task(case, features, limits)
                    controller = Controller(task, provider_factory(), with_store, Registry(case.tools()))
                    result = await controller.run()
                    row = {"case": case.name, "variant": variant, "repetition": repetition,
                           "task_id": result.task_id, "provider": provider_label,
                           "quality": score(result, case.expected), "status": result.status,
                           **metrics(result, with_store.events(result.task_id))}
                    rows.append(row)
        for row in rows:
            base = next(r for r in rows if r["case"] == row["case"] and r["repetition"] == row["repetition"] and r["variant"] == "single")
            row["agentic_efficiency"] = efficiency(base, row)
            row["cost_per_success"] = row["external_cost"] / row["quality"] if row["quality"] else None
    finally:
        with_store.close()
    report = {"schema_version": 1, "provider": provider_label,
              "note": "Scripted runs validate orchestration only; they do not measure LLM capability or demonstrate multi-agent superiority. Null metrics were not measured. Scaling varies total agent cap, not guaranteed concurrency.",
              "budget": asdict(budget), "rows": rows}
    (output / "results.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    with (output / "results.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]) if rows else [])
        writer.writeheader()
        writer.writerows(rows)
    return report
