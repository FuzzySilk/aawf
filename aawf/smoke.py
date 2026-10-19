"""A bounded live-provider exercise with a deterministic host acceptance check."""
from dataclasses import replace
from uuid import uuid4

from .models import Features, Task
from .runtime import Controller
from .tools import Registry, Tool


def smoke_controller(provider, store, budget):
    probe = {"values": [17, 25], "marker": uuid4().hex}
    expected = {"sum": 42, "marker": probe["marker"]}
    task = Task(
        objective='Perform the connection smoke test: call read_probe, add its two values, then publish ONE summary artifact with content as a JSON OBJECT (not a quoted JSON string) exactly {"sum": <numeric total>, "marker": <marker from read_probe>}. Finally call complete_agent citing that artifact ID. Do not delegate or request verification.',
        acceptance_criteria=("Use read_probe and preserve its marker; return the correct numeric sum.",),
        budget=replace(budget, max_agents=1, max_agent_depth=0),
        features=Features(mode="single", verification=False), require_verification=False)
    tools = Registry([Tool("read_probe", "Read the smoke-test values and marker; takes no arguments", lambda: dict(probe))])
    controller = None

    def accept(task, artifacts):
        tool_used = any(e["event_type"] == "TOOL_COMPLETED" and e["payload"]["tool"] == "read_probe"
                        for e in store.events(controller.id))
        if not tool_used:
            raise ValueError("Smoke acceptance failed: call read_probe before completing")
        if len(artifacts) != 1:
            raise ValueError("Smoke acceptance failed: cite exactly one final artifact")
        if not isinstance(artifacts[0]["content"], dict):
            raise ValueError("Smoke acceptance failed: content must be a JSON object, not a quoted JSON string. Publish a NEW artifact with object content and complete using its ID.")
        if artifacts[0]["content"] != expected:
            raise ValueError("Smoke acceptance failed: content must contain only the numeric sum and the unchanged marker from read_probe. Publish a corrected artifact and complete using its ID.")
        return True

    controller = Controller(task, provider, store, tools, acceptance=accept)
    return controller
