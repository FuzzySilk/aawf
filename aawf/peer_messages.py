"""Authorized peer routes, bounded mailboxes and audited delivery."""
from .runtime_rules import TERMINAL, text
from .store import identifier
from .tools import PolicyDenied


def peer_allowed(controller, sender, recipient):
    if controller.communication.config:
        return controller.communication.message_allowed(sender, recipient)
    return (controller.task.features.peer_messaging and controller.task.features.mode != "fixed") or sender.parent_id == recipient.id or recipient.parent_id == sender.id

def prepare(controller, agent, recipient_id, message, type="FYI", priority="normal", artifact_refs=None):
    if recipient_id not in controller.agents:
        raise ValueError("Unknown recipient")
    recipient = controller.agents[recipient_id]
    if recipient.status in TERMINAL:
        raise PolicyDenied("Recipient has already stopped")
    if recipient.role == "verifier" or agent.role == "verifier":
        raise PolicyDenied("Verifier evidence is isolated from persuasive peer messages")
    if not peer_allowed(controller, agent, recipient):
        raise PolicyDenied("Message route is denied by the communication policy" if controller.communication.config else "Peer messaging is disabled; parent/child messages remain available")
    if type not in {"FYI", "QUESTION", "REQUEST", "CONTRADICTION", "BLOCKER", "HANDOFF"} or priority not in {"normal", "high"}:
        raise ValueError("Invalid message type or priority")
    if len(controller.mailboxes[recipient_id]) >= 100:
        raise PolicyDenied("Recipient mailbox is full")
    record = {"id": identifier("message"), "from": agent.id, "to": recipient_id,
              "message": text(message, "message", 8000), "type": type, "priority": priority,
              "artifact_refs": controller._evidence(artifact_refs or [], agent)}
    return record

def deliver(controller, agent, record):
    recipient_id = record['to']
    controller.store.put(controller.id, "message", record, "MESSAGE_SENT", agent.id)
    if record['priority'] == "high":
        controller.mailboxes[recipient_id].insert(0, record)
    else:
        controller.mailboxes[recipient_id].append(record)
    controller.peer_waits.message_arrived(recipient_id)
    return record

def send(controller, agent, recipient_id, message, type="FYI", priority="normal", artifact_refs=None):
    record = prepare(controller, agent, recipient_id, message, type, priority, artifact_refs)
    controller.communication.admit_messages([record])
    return deliver(controller, agent, record)

def notify_parent(controller, agent, message, **kwargs):
    try:
        return send(controller, agent, agent.parent_id, message, **kwargs)
    except PolicyDenied as exc:
        if not controller.communication.config:
            raise
        # The authoritative handoff/status is recorded even if delivery is capped.
        controller.emit('NOTIFICATION_SUPPRESSED', {'reason': str(exc)}, agent)
        return None

def read(controller, agent, message_id):
    if agent.role == 'verifier':
        raise PolicyDenied('Verifier evidence is isolated from peer messages')
    message = controller.store.get(controller.id, 'message', message_id)
    if agent.id not in {message['from'], message['to']}:
        raise PolicyDenied('Only the sender or recipient can read this message')
    return message

def broadcast(controller, agent, message, category="finding"):
    if category not in {"finding", "warning", "blocker", "decision", "question"}:
        raise ValueError("Unknown broadcast category")
    if controller.communication.config and agent.role == 'verifier':
        raise PolicyDenied('Verifier evidence is isolated from messages and broadcasts')
    recipients = [a for a in controller.agents.values() if a.id != agent.id and a.status not in TERMINAL and a.role != "verifier" and peer_allowed(controller, agent, a)]
    if not recipients:
        controller.emit("BROADCAST_NO_RECIPIENTS", {"recipient_count": 0}, agent)
        return {"recipient_count": 0, "message": "No active eligible recipients. Broadcast does not reach the human. Choose a useful task action."}
    if controller.communication.config:
        records = [prepare(controller, agent, a.id, f"[{category}] {message}", "BLOCKER" if category == "blocker" else "FYI") for a in recipients]
        controller.communication.admit_messages(records)  # No partial fan-out on a policy/limit failure.
        return [deliver(controller, agent, record) for record in records]
    return [send(controller, agent, a.id, f"[{category}] {message}", "BLOCKER" if category == "blocker" else "FYI") for a in recipients]
