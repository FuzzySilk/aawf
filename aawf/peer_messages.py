"""Authorized peer routes, bounded mailboxes and audited delivery."""
from hashlib import sha256

from .runtime_rules import TERMINAL, text
from .store import identifier
from .tools import PolicyDenied


def packet(controller, agent):
    number = agent.fixed_worker_number
    packets = controller.task.evidence_packets
    if not packets or agent.role != 'worker' or not number or not 1 <= number <= len(packets):
        return None
    source = packets[number - 1]
    if not source:
        return None
    digest = sha256(source.encode('utf-8')).hexdigest()
    return {'id': f'source-{number}-{digest[:12]}', 'worker': number, 'sha256': digest, 'text': source}


def attachment_args(controller, agent, args):
    """Resolve an opt-in attachment at dispatch, never from model-provided peer data."""
    if 'attach_source' not in args:
        return args
    args = dict(args)
    attach = args.pop('attach_source')
    if type(attach) is not bool or 'evidence_refs' in args:
        raise PolicyDenied('Use a boolean attach_source alone, without evidence_refs.')
    if attach:
        own = packet(controller, agent)
        if not own:
            raise PolicyDenied('No assigned packet. Cite received IDs in prose only.')
        args['evidence_refs'] = [own['id']]
    return args


def attachments(controller, agent, refs):
    if refs is None or refs == []:
        return []
    item = packet(controller, agent)
    if item is None or refs != [item['id']]:
        raise PolicyDenied('Only the assigned worker may attach its own exact host evidence ID. Cite peer sources in prose only. Omit evidence_refs and use attach_source=true for your own packet only.')
    return [item]


def peer_allowed(controller, sender, recipient):
    if controller.communication.config:
        return controller.communication.message_allowed(sender, recipient)
    return (controller.task.features.peer_messaging and controller.task.features.mode != "fixed") or sender.parent_id == recipient.id or recipient.parent_id == sender.id

def prepare(controller, agent, recipient_id, message, type="FYI", priority="normal", artifact_refs=None, evidence_refs=None):
    if recipient_id not in controller.agents:
        raise ValueError("Unknown recipient")
    recipient = controller.agents[recipient_id]
    if recipient.standby_from:
        raise PolicyDenied("Worker is already answering a standby request")
    if recipient.status in TERMINAL and not controller.exchange.available(agent, recipient):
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
    sources = attachments(controller, agent, evidence_refs)
    if sources:
        record['host_evidence'] = sources
    return record

def deliver(controller, agent, record):
    recipient_id = record['to']
    controller.store.put(controller.id, "message", record, "MESSAGE_SENT", agent.id)
    if record['priority'] == "high":
        controller.mailboxes[recipient_id].insert(0, record)
    else:
        controller.mailboxes[recipient_id].append(record)
    recipient = controller.agents[recipient_id]
    if recipient.status == 'completed':
        controller.exchange.wake(recipient, record)
    controller.peer_waits.message_arrived(recipient_id)
    return record

def send(controller, agent, recipient_id, message, type="FYI", priority="normal", artifact_refs=None,
         evidence_refs=None, reply_to=None, response=None):
    record = prepare(controller, agent, recipient_id, message, type, priority, artifact_refs, evidence_refs)
    from .request_tracker import link
    link(controller, record, reply_to, response)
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

def broadcast(controller, agent, message, category="finding", evidence_refs=None):
    if category not in {"finding", "warning", "blocker", "decision", "question"}:
        raise ValueError("Unknown broadcast category")
    if controller.communication.config and agent.role == 'verifier':
        raise PolicyDenied('Verifier evidence is isolated from messages and broadcasts')
    attachments(controller, agent, evidence_refs)
    recipients = [a for a in controller.agents.values() if a.id != agent.id and a.status not in TERMINAL and not a.standby_from and a.role != "verifier" and peer_allowed(controller, agent, a)]
    if not recipients:
        controller.emit("BROADCAST_NO_RECIPIENTS", {"recipient_count": 0}, agent)
        return {"recipient_count": 0, "message": "No active eligible recipients. Broadcast does not reach the human. Choose a useful task action."}
    if controller.communication.config:
        records = [prepare(controller, agent, a.id, f"[{category}] {message}", "BLOCKER" if category == "blocker" else "FYI", evidence_refs=evidence_refs) for a in recipients]
        controller.communication.admit_messages(records)  # No partial fan-out on a policy/limit failure.
        return [deliver(controller, agent, record) for record in records]
    return [send(controller, agent, a.id, f"[{category}] {message}", "BLOCKER" if category == "blocker" else "FYI", evidence_refs=evidence_refs) for a in recipients]
