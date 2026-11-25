import hashlib
import unittest

from examples.duplicate_import import IMPLEMENT, INVESTIGATE, route_events


class DecisionRouteTests(unittest.TestCase):
    def test_recipient_delivery_and_successful_read_of_investigator_revision(self):
        agents = [dict(id="i", role="worker", objective=IMPLEMENT),
                  dict(id="r", role="worker", objective=INVESTIGATE),
                  dict(id="l", role="lead", objective="Integrate")]
        def event(kind, actor, **payload):
            return dict(event_type=kind, agent_id=actor, payload=payload)

        def sent(mid, sender, target):
            return event("MESSAGE_SENT", sender, record={"id": mid, "from": sender, "to": target, "message": "policy"})

        read = event("TOOL_CALLED", "i", tool="read_file", arguments={"path": "test_conflict.py"})
        digest = hashlib.sha256(b"test").hexdigest()
        events = [sent("first", "r", "l"), event("MESSAGES_DELIVERED", "i", ids=["first"]),
                  event("MESSAGES_DELIVERED", "l", ids=["first"]), sent("relay", "l", "i"),
                  event("MODEL_REQUESTED", "i"), event("MESSAGES_DELIVERED", "i", ids=["relay"]),
                  event("TOOL_COMPLETED", "i", tool="edit_file", result=dict(path="task_import.py", changed=True, sha256="abc")),
                  event("TOOL_COMPLETED", "r", tool="write_file", result=dict(path="test_conflict.py", changed=True, sha256=digest)),
                  read, event("TOOL_FAILED", "i", tool="read_file"),
                  read, event("TOOL_COMPLETED", "i", tool="read_file", result="test"),
                  read, event("TOOL_COMPLETED", "i", tool="read_file", result="other revision")]
        rows = route_events(events, agents)
        self.assertEqual([r["seq"] for r in rows], [3, 6, 7, 8, 12, 14])
        self.assertEqual((rows[0]["sender"], rows[1]["recipient"]), ("investigator", "implementer"))
        self.assertEqual(rows[2]["request"], 5)  # Relay arrived after the editing request.
        self.assertEqual(rows[-2]["matching_investigator_write"], 8)
        self.assertIsNone(rows[-1]["matching_investigator_write"])
