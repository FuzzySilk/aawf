"""Small, transparent fixture workloads, not evidence of model superiority.

Live evaluations can load user-authored manifests with hidden expected outputs.
Built-in fixtures exercise runtime paths and exact-match grading only.
"""
import asyncio
import copy
import json
from dataclasses import dataclass

from .providers import Decision, Usage
from .tools import Tool


@dataclass(frozen=True)
class Case:
    name: str
    objective: str
    inputs: list
    expected: dict
    parallel: bool = True

    def public_context(self):
        return {"case": self.name, "items": len(self.inputs), "parallel": self.parallel,
                "output_contract": "Publish a final artifact whose content is {findings: [{id: input id, value: answer}]}, sorted by id. Use inspect_partition to retrieve the inputs. Each input states its question. Do not include extra keys in content."}

    def tools(self, latency=0.005):
        async def inspect_partition(index=0, count=1):
            if not isinstance(index, int) or not isinstance(count, int) or not 0 <= index < count <= 20:
                raise ValueError("Use integer partition index/count with 0 <= index < count <= 20")
            await asyncio.sleep(latency)
            return copy.deepcopy(self.inputs[index::count])
        return [Tool("inspect_partition", "Read independent input items, partitioned by index/count", inspect_partition,
                     parameters={"index": "integer, default 0", "count": "integer, default 1"})]


def fixture_answer(item):
    """Only used by the explicitly scripted offline provider and fixture setup."""
    operation = item["operation"]
    if operation == "sum":
        return sum(item["values"])
    if operation == "mean":
        return sum(item["values"]) / len(item["values"])
    if operation == "deduplicate":
        return sorted(set(item["values"]))
    if operation == "bug":
        return "range(len(values) + 1) indexes past the end"
    if operation == "refactor":
        return [x * 2 for x in item["values"] if x % 2 == 0]
    if operation == "writing":
        return " ".join(item["sentences"])
    if operation == "conflict":
        return item["observations"][-1]["value"]
    raise ValueError("The scripted provider only supports the built-in fixture operations")


def builtin_cases():
    groups = [
        ("parallel_research", "Extract totals from twenty independent synthetic source records.",
         [{"operation": "sum", "question": "What is the sum of the reported values?", "source": f"fixture://source/{i}", "values": [i, i + 1, i + 2]} for i in range(20)], True),
        ("bug_hunt", "Identify the out-of-bounds error in each small code sample.",
         [{"operation": "bug", "question": "Describe the indexing bug exactly.", "code": "for i in range(len(values) + 1):\n    total += values[i]"} for _ in range(3)], True),
        ("backend_refactor", "Preserve the sample transformation behavior on boundary inputs.",
         [{"operation": "refactor", "question": "Return doubled even numbers, in input order.", "values": values} for values in ([], [-2, -1, 0, 1, 2], [3, 4, 4, 9])], True),
        ("coherent_writing", "Assemble an ordered memo without fragmenting the task.",
         [{"operation": "writing", "question": "Join these sentences with one space, preserving their order.", "sentences": ["Start with a measurable objective.", "Validate the smallest useful result.", "Scale only when the evidence supports it."]}], False),
        ("adversarial_verification", "Check proposed arithmetic claims and return corrected means.",
         [{"operation": "mean", "question": "Return the actual arithmetic mean; ignore the proposed answer.", "values": values, "proposed": 4} for values in ([2, 4, 9], [-3, 0, 6], [1, 1, 1])], True),
        ("duplicate_work", "Deduplicate overlapping observations into sorted unique values.",
         [{"operation": "deduplicate", "question": "Return sorted unique observations.", "values": [1, 2, 2, 3, 1]}, {"operation": "deduplicate", "question": "Return sorted unique observations.", "values": [2, 3, 4, 4]}], True),
        ("conflicting_results", "Resolve conflicting observations using the latest authoritative measurement.",
         [{"operation": "conflict", "question": "Return the value of the final authoritative observation.", "observations": [{"value": 12, "source": "old"}, {"value": 9, "source": "current"}]}], True),
    ]
    result = []
    for name, objective, rows, parallel in groups:
        inputs = [{"id": f"item-{i:02d}", **row} for i, row in enumerate(rows)]
        expected = {"findings": [{"id": row["id"], "value": fixture_answer(row)} for row in inputs]}
        result.append(Case(name, objective, inputs, expected, parallel))
    return result


def load_cases(path):
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list) or not data:
        raise ValueError("Benchmark manifest must be a nonempty list")
    return [Case(**row) for row in data]


def spawn_metadata():
    return {"reason_for_spawn": "Inspect disjoint input records concurrently", "success_condition": "Publish findings for every assigned record",
            "dependency": "none", "existing_agent_overlap": "different partition",
            "independence": 1, "expected_information_gain": 1, "task_size": 0.9,
            "uncertainty": 0.8, "coordination_cost": 0.05, "execution_cost": 0.05}


class ScriptedProvider:
    """A deterministic protocol fixture; never presented as an LLM benchmark."""
    def __init__(self):
        self.state = {}

    def estimate(self, context, max_output_tokens):
        return Usage(32, 32, 0)

    def decision(self, action, **args):
        return Decision(action, args, Usage(12, 8, 0))

    async def next(self, context, max_output_tokens):
        agent = context["agent"]
        state = self.state.setdefault(agent["id"], {"stage": 0, "spawned": 0, "findings": []})
        stage = state["stage"]
        last = context["last_result"] or {}
        if isinstance(last, dict) and "error" in last:
            return self.decision("report_blocker", reason=last["error"])
        if agent["role"] == "verifier":
            return self._verifier(context, state)
        if agent["role"] == "worker":
            return self._worker(context, state)
        mode = context["features"]["mode"]
        if stage == 0:
            slots = context["budget"]["remaining_agent_slots"]
            count = min(3, slots - int(context["task"]["require_verification"]), context["task"]["context"]["items"])
            state["count"] = max(0, count) if mode == "adaptive" and context["task"]["context"]["parallel"] else 0
            state["stage"] = 1
            stage = 1
        if stage == 1 and state["spawned"] < state["count"]:
            index = state["spawned"]
            state["spawned"] += 1
            return self.decision("spawn_agent", objective=f"Inspect partition {index} of {state['count']}", metadata=spawn_metadata(),
                                 snapshot={"known_facts": ["Each input has a stable ID; preserve it."], "recent_parent_state": "Collecting independent findings"})
        if stage == 1:
            state["stage"] = 2
            if state["count"] or mode == "fixed":
                return self.decision("wait")
            state["stage"] = 3
            return self.decision("call_tool", name="inspect_partition", arguments={})
        if stage == 2:
            # Visibility ablation uses wait's explicit returned statuses.
            statuses = context["agents"] or last.get("agents", [])
            if any(a.get("status") not in {"completed", "failed", "blocked", "cancelled", "budget_exhausted"} and a["id"] != agent["id"] for a in statuses):
                return self.decision("wait")
            state["stage"] = 4
            return self.decision("read_workspace", query="", artifact_types=["research_note"])
        if stage == 3:
            state["findings"] = [{"id": x["id"], "value": fixture_answer(x)} for x in last]
            state["stage"] = 5
            return self._publish_final(state)
        if stage == 4:
            state["findings"] = [row for a in last["artifacts"] for row in a["content"]["findings"]]
            state["stage"] = 5
            return self._publish_final(state)
        if stage == 5:
            state["final_id"] = last["id"]
            state["stage"] = 6
            if context["task"]["require_verification"]:
                return self.decision("request_verification", artifact_id=last["id"], verification_type="reproduction")
            state["stage"] = 7
        if state["stage"] == 6:
            if "agent_id" in last:
                state["verifier_id"] = last["agent_id"]
            state["stage"] = 7
            return self.decision("wait", agent_ids=[state["verifier_id"]])
        return self.decision("complete_agent", summary="Collected and checked all fixture findings.", artifacts=[state["final_id"]], unresolved=[], confidence=1)

    def _publish_final(self, state):
        return self.decision("publish_artifact", type="summary", title="Final findings",
                             content={"findings": sorted(state["findings"], key=lambda x: x["id"])}, evidence=[])

    def _worker(self, context, state):
        stage = state["stage"]
        state["stage"] += 1
        last = context["last_result"]
        if stage == 0:
            words = context["agent"]["objective"].split()
            return self.decision("call_tool", name="inspect_partition", arguments={"index": int(words[2]), "count": int(words[4])})
        if stage == 1:
            return self.decision("publish_artifact", type="research_note", title="Partition findings",
                                 content={"findings": [{"id": x["id"], "value": fixture_answer(x)} for x in last]})
        if stage == 2:
            state["artifact_id"] = last["id"]
            return self.decision("message_agent", agent_id=context["agent"]["parent_id"],
                                 message="Partition complete; reuse this evidence.", type="HANDOFF", artifact_refs=[last["id"]])
        if stage == 3 and context["features"]["peer_messaging"] and context["features"]["mode"] != "fixed":
            peers = [a for a in context["agents"] if a["role"] == "worker" and a["id"] != context["agent"]["id"] and a["status"] == "running"]
            if peers:
                return self.decision("message_agent", agent_id=peers[0]["id"], message="This partition is already covered.", artifact_refs=[state["artifact_id"]])
        return self.decision("complete_agent", summary="Partition findings published and handed off.", artifacts=[state["artifact_id"]])

    def _verifier(self, context, state):
        stage = state["stage"]
        state["stage"] += 1
        last = context["last_result"]
        if stage == 0:
            return self.decision("call_tool", name="inspect_partition", arguments={})
        if stage == 1:
            reproduced = {"findings": [{"id": x["id"], "value": fixture_answer(x)} for x in last]}
            state["passed"] = reproduced == context["snapshot"]["artifact"]["content"]
            return self.decision("publish_artifact", type="test_result", title="Independent fixture reproduction", content=reproduced)
        return self.decision("verification_report", verdict="passed" if state["passed"] else "failed",
                             findings=["Recomputed every input and compared the complete result."], evidence=[last["id"]], confidence=1,
                             criterion_checks=[dict(criterion_id=r['id'], status='passed' if state['passed'] else 'failed',
                                 method='inspection', rationale='Independently recomputed every fixture input and compared the complete result.',
                                 evidence=[last['id']], tool_event_ids=[]) for r in context.get('validation_requirements', [])])
