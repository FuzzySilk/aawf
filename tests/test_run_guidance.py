import unittest
from aawf.run_guidance import guidance, replan_note


class GuidanceTests(unittest.TestCase):
    def test_replan_names_blocked_worker_and_parent(self):
        snapshot = dict(state='blocked', integrity=True, can_resume=True,
                        agents=[dict(id='lead', display_name='Lead'), dict(id='beta', parent_id='lead',
                                display_name='Worker 2', status='blocked', summary='Need CSV mapping')])
        advice = guidance(snapshot)
        for phrase in ('Worker 2', 'Lead', 'CSV mapping'):
            self.assertIn(phrase, advice)
        note = replan_note(snapshot)
        self.assertIn('Worker 2',note)
        self.assertIn('Lead',note)
        self.assertNotIn('CSV mapping',note)
        snapshot.update(state='interrupted', metrics={'requests_in_flight':1})
        self.assertIn('reservation', guidance(snapshot))
        snapshot.update(integrity=False)
        self.assertIn('audit chain', guidance(snapshot))
        self.assertFalse(replan_note(snapshot))
