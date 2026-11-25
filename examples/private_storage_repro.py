"""Host inputs and trace observations for the optional private-reproduction trial."""

IMPLEMENT = "Diagnose the reported storage defect and repair todo_store.py. Own only that file."
INVESTIGATE = "Investigate the incident account supplied to you and write a regression in test_damage.py. Own only that file."
BRIEF = (
    "Support ticket TD-417. I opened tasks.json while its contents were truncated. "
    "I left that instance open. From a second session I restored the file to a valid list "
    "containing 'collect parcel'. In the first instance I added a task and pressed Save. "
    "It reported an error, but the restored list had been replaced by the old truncated bytes. "
    "If I delete the file before pressing Save, it reappears. A refused save should leave "
    "whatever is currently on disk alone. This is a user report; distinguish it from your own checks."
)
OBJECTIVE = """Investigate an intermittent data-loss report in this small Python storage component.
The regression investigator has the user's account. The implementation worker owns todo_store.py
and the regression investigator owns test_damage.py. Workers may share concrete findings directly.
Choose when to communicate. Keep the existing public TodoList(path), add(name), save() interface.
Missing files start empty and writable. Valid UTF-8 JSON lists of task names reload and update.
Malformed storage loads as an empty in-memory list and that session must refuse save with ValueError.
Preserve the original smoke test. Lead: integrate the handoffs, execute the full suite and
obtain independent verification of the exact final program."""


def configure(request):
    return {**request, "request_id": "todo-private-reproduction", "objective": OBJECTIVE,
            "fixed_subtasks": [IMPLEMENT, INVESTIGATE], "acceptance_profile": "storage_incident_v1",
            "acceptance": ["Prevent the reported data loss and preserve ordinary storage behavior.",
                           "Add an executable regression reproducing the user's report; retain the existing smoke test.",
                           "Integrate the workers' files and independently verify the exact final source."]}


def enable(controller, investigator_objective=INVESTIGATE, brief=BRIEF):
    program_context = controller.context_provider

    def context(agent):
        workflow = program_context(agent)
        if agent.role == "worker" and agent.objective == investigator_objective:
            return {**workflow, "user_incident_account": brief}
        return workflow

    controller.context_provider = context


def timing(events, agents, final_digest):
    """Order actual direct messages and changed writes. Message text needs human interpretation."""
    worker_ids = {a["objective"]: a["id"] for a in agents if a["role"] == "worker"}
    investigator, implementer = worker_ids.get(INVESTIGATE), worker_ids.get(IMPLEMENT)
    messages = {}
    writes = []
    test_writes = []
    turn = None
    for seq, event in enumerate(events, 1):
        kind, actor, payload = event["event_type"], event["agent_id"], event["payload"]
        if kind == "MESSAGE_SENT":
            record = payload["record"]
            if investigator and implementer and record["from"] == investigator and record["to"] == implementer:
                messages[record["id"]] = {"text": record["message"], "sent": seq, "delivered": None}
        if investigator and actor == investigator and kind == "TOOL_COMPLETED" and payload.get("tool") in ("write_file", "edit_file"):
            result = payload["result"]
            if result.get("path") == "test_damage.py" and result.get("changed") is True:
                test_writes.append(seq)
        if not implementer or actor != implementer:
            continue
        if kind == "MESSAGES_DELIVERED":
            for mid in payload["ids"]:
                if mid in messages and messages[mid]["delivered"] is None:
                    messages[mid]["delivered"] = seq
        elif kind == "MODEL_REQUESTED":
            turn = seq
        elif kind == "TOOL_COMPLETED" and payload.get("tool") in ("write_file", "edit_file"):
            result = payload["result"]
            if result.get("path") == "todo_store.py" and result.get("changed") is True:
                writes.append({"seq": seq, "model_request": turn, "sha256": result["sha256"],
                               "matches_final": result["sha256"] == final_digest,
                               "direct_messages_delivered_before_request": [
                                   mid for mid, m in messages.items() if turn and m["delivered"] and m["delivered"] < turn]})
    return {"investigator": investigator, "implementer": implementer, "direct_messages": messages,
            "implementation_writes": writes, "regression_test_writes": test_writes,
            "interpretation": "Inspect message contents. Delivery before an edit establishes order only. "
                              "Workers can also inspect the shared workspace."}


def report(assessment):
    timing_data = assessment["peer_timing"]
    messages = timing_data["direct_messages"]
    writes = timing_data["implementation_writes"]
    lines = ["# Storage incident trial", "",
             f"Framework outcome: {assessment['status']}. Independent approval: {assessment['verified']}. "
             f"Host checks passed on the final snapshot: {assessment['host_passed']}.",
             "", "## Did the finding reach the implementer?", ""]
    if messages:
        for msg in messages.values():
            delivery = f"delivered at {msg['delivered']}" if msg["delivered"] else "no delivery recorded"
            lines.extend([f"Investigator message sent at event {msg['sent']}, {delivery}.", ""])
            lines.extend("    " + line for line in msg["text"].splitlines())
            lines.append("")
    else:
        lines.extend(["No direct investigator-to-implementer message was recorded.", ""])
    for w in writes:
        prior = [str(messages[mid]["sent"]) for mid in w["direct_messages_delivered_before_request"]]
        lines.append(f"- Implementation edit at event {w['seq']} from request {w['model_request']}. "
                     f"Earlier delivered messages by send event: {', '.join(prior) or 'none'}. "
                     f"Matches final file: {w['matches_final']}.")
    if not writes:
        lines.append("No changed implementation-worker write was recorded.")
    test_writes = timing_data["regression_test_writes"]
    if test_writes:
        lines.append(f"- The investigator first saved the regression test at event {test_writes[0]}.")
    lines.extend(["", timing_data["interpretation"], "", "## Regression replay", ""])
    for label in ("seed", "reference"):
        result = assessment.get(label + "_regression")
        outcome = ("passed" if result["success"] else "failed") if result else "unavailable"
        lines.append(f"- Worker test on the {label}: {outcome}.")
    lines.extend(["", "[Run report](trace-report.html) · [Detailed assessment](assessment.json)", ""])
    return "\n".join(lines)
