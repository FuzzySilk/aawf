import unittest
from datetime import datetime, timedelta, timezone

from aawf.agent_timing import AgentTiming, agent_timing, timing_chart, timing_markdown
from aawf.identity import agent_names


START = datetime(2026, 1, 1, tzinfo=timezone.utc)
AGENTS = [{'id': key, 'role': role} for key, role in
          [('a', 'worker'), ('b', 'worker'), ('r', 'verifier'), ('l', 'lead')]]


def event(second, kind, actor=None, **payload):
    return dict(timestamp=(START + timedelta(seconds=second)).isoformat(),
                event_type=kind, agent_id=actor, payload=payload)


class TimingTests(unittest.TestCase):
    def test_live_observation_does_not_close_or_extend_recorded_activity(self):
        timing = AgentTiming(agent_names(AGENTS))
        timing.observe(event(0, 'TASK_STARTED'))
        timing.observe(event(1, 'MODEL_REQUESTED', 'a'))
        visible = timing.snapshot(AGENTS, START + timedelta(seconds=10))
        timing.observe(event(3, 'MODEL_FAILED', 'a'))
        ended = timing.snapshot(AGENTS)
        self.assertEqual(visible['current']['a']['end'], 10)
        self.assertEqual((ended['rows'][0]['end'], ended['rows'][0]['outcome']), (3, 'failed'))

    def test_created_worker_is_scheduled_before_its_runner_starts(self):
        events = [event(0, 'TASK_STARTED'), event(1, 'AGENT_SPAWNED', 'b')]
        self.assertEqual(agent_timing(events, AGENTS, START + timedelta(seconds=2))['current']['b']['kind'], 'scheduled')
        t = agent_timing(events + [event(4, 'AGENT_RUNNING', 'b')], AGENTS)
        self.assertEqual((t['rows'][0]['end'], t['peak']), (4, 0))

    def test_saved_chart_keeps_tool_names_in_escaped_text(self):
        t = agent_timing([event(0, 'TASK_STARTED'), event(2, 'TOOL_CALLED', 'a', tool='"><script>'),
                          event(4, 'TOOL_COMPLETED', 'a')], AGENTS)
        html = timing_chart(t)
        self.assertIn('left:50.00000%;width:50.00000%', html)
        self.assertIn('&lt;script&gt;', html)
        self.assertNotIn('<script>', html)

    def test_counts_wall_time_once_and_distinguishes_reviewers_from_workers(self):
        events = [event(0, 'TASK_STARTED'), event(1, 'MODEL_REQUESTED', 'a'),
                  event(2, 'TOOL_CALLED', 'b', tool='run_tests'), event(3, 'MODEL_REQUESTED', 'r'),
                  event(5, 'MODEL_COMPLETED', 'a'), event(6, 'TOOL_FAILED', 'b'), event(7, 'MODEL_FAILED', 'r'),
                  event(7, 'MODEL_REQUESTED', 'l'), event(8, 'MODEL_COMPLETED', 'l'), event(9, 'TASK_COMPLETED')]
        t = agent_timing(events, AGENTS)
        self.assertEqual((t['overlap'], t['peak'], t['worker_overlap'], t['worker_peak']), (4, 3, 3, 2))
        self.assertEqual(t['roles'], {'worker': 2, 'lead': 1, 'verifier': 1})
        self.assertEqual(t['current'], {})
        self.assertIn('run_tests', '\n'.join(timing_markdown(t)))

    def test_waits_while_a_different_agent_works_do_not_count_as_parallel_work(self):
        events = [event(0, 'TASK_STARTED'), event(1, 'WAIT_STARTED', 'a', agent_ids=['b']),
                  event(1, 'MODEL_REQUESTED', 'b'), event(3, 'SOLVER_SLOT_WAIT', 'a'),
                  event(4, 'SOLVER_SLOT_ACQUIRED', 'a'), event(4, 'WAIT_RESUMED', 'a', wake_reason='message_received'),
                  event(4, 'MODEL_BUDGET_WAIT', 'a'), event(5, 'MODEL_BUDGET_READY', 'a'),
                  event(6, 'MODEL_COMPLETED', 'b')]
        t = agent_timing(events, AGENTS)
        a = [r for r in t['rows'] if r['agent_id'] == 'a']
        self.assertEqual([(r['kind'], r['start'], r['end']) for r in a],
                         [('peer', 1, 3), ('slot', 3, 4), ('budget', 4, 5)])
        self.assertEqual((a[0]['detail'], a[0]['outcome']), ('Worker 2', 'message received'))
        self.assertEqual(t['overlap'], 0)
        # Older traces first show a budget wake when another activity starts.
        t = agent_timing([event(0, 'TASK_STARTED'), event(1, 'MODEL_BUDGET_WAIT', 'a'),
                          event(3, 'MODEL_REQUESTED', 'a')], AGENTS)
        self.assertEqual((t['rows'][0]['end'], t['rows'][0]['outcome']), (3, 'next activity observed'))

    def test_pause_excludes_unpaired_work_and_resume_keeps_lifetime_identity(self):
        events = [event(0, 'TASK_STARTED'), event(1, 'MODEL_REQUESTED', 'a'),
                  event(2, 'MODEL_REQUESTED', 'b'), event(4, 'MODEL_COMPLETED', 'a'),
                  event(5, 'TASK_COMPLETED'), event(6, 'CHECKPOINT_SAVED'), event(3600, 'TASK_RESUMED'),
                  event(3601, 'MODEL_REQUESTED', 'a'), event(3602, 'MODEL_REQUESTED', 'b')]
        live = agent_timing(events, AGENTS, START + timedelta(seconds=3604))
        self.assertEqual((live['seconds'], live['segments'], live['worker_overlap']), (9, 2, 2))
        self.assertEqual(set(live['current']), {'a', 'b'})
        self.assertEqual(live['rows'][1]['outcome'], 'end unrecorded')
        settled = agent_timing(events + [event(3605, 'AGENT_PAUSED', 'a'), event(3605, 'TASK_COMPLETED')],
                               AGENTS, START + timedelta(days=2))
        self.assertEqual((settled['seconds'], settled['overlap'], settled['current']), (10, 0, {}))

    def test_touching_and_zero_duration_intervals_have_no_overlap(self):
        events = [event(0, 'TASK_STARTED'), event(0, 'MODEL_REQUESTED', 'a'), event(2, 'MODEL_REQUESTED', 'b'),
                  event(2, 'MODEL_COMPLETED', 'a'), event(2, 'MODEL_REQUESTED', 'l'),
                  event(2, 'MODEL_COMPLETED', 'l'), event(3, 'MODEL_COMPLETED', 'b')]
        self.assertEqual(agent_timing(events, AGENTS)['peak'], 1)
        self.assertEqual(agent_timing(events, AGENTS)['overlap'], 0)
        self.assertEqual(timing_markdown(agent_timing([], AGENTS)), [])
