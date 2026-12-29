import json
import unittest

from aawf.test_challenge import challenge, correct_expectations


class ChallengeTests(unittest.TestCase):
    source = ("class Checks:\n def test_bad(self):\n  self.assertEqual(convert(0), 0)\n"
              " def test_ok(self):\n  self.assertEqual(convert(3), 0)\n")
    rule = 'Use 125 * raw - 375.'
    item = dict(line=3, expected=-375, quote=rule, reason='125 times zero minus 375 is -375')

    def setUp(self):
        self.files = {'test_app.py': self.source}
        self.ctx = dict(agent=dict(role='lead'), host_workflow=dict(source_snapshot_sha256='abc'),
                        last_result=dict(snapshot_sha256='abc', exit_code=1, success=False,
                                         stderr='FAIL: test_bad (test_app.Checks.test_bad)\nAssertionError: private'))
        self.reply = [self.item]

    def judge(self, view):
        self.assertEqual(set(view), {'requirements', 'numbered_tests', 'failing_cases'})
        self.assertNotIn('private', str(view))
        yield from ()
        return json.dumps(self.reply)

    def start(self):
        return challenge(self.ctx, self.files, 'test_app.py', self.source, self.rule, self.judge)

    def test_audit_before_edit_then_retest(self):
        g = self.start()
        audit = next(g)
        self.assertEqual(audit.action, 'publish_artifact')
        record = json.loads(audit.arguments['content'])
        self.assertEqual(record['original'], self.source)
        self.assertEqual(record['failed_suite'], self.ctx['last_result'])
        self.assertEqual(record['corrections'], self.reply)
        ctx = dict(self.ctx, last_result={'id': 'audit'})
        write = g.send(ctx)
        self.assertEqual(write.arguments['arguments']['content'], self.source.replace('(0), 0', '(0), -375'))
        self.assertEqual(g.send(ctx).arguments['name'], 'run_tests')

    def test_reject_batch_if_any_invalid(self):
        for patch in [dict(line=5), dict(line=2), dict(expected='skip'), dict(expected=True),
                      dict(expected=0), dict(reason=''), dict(quote='Invented requirement'), {}, dict(code='pass')]:
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                correct_expectations(self.source, [('Checks', 'test_bad')],
                                     [self.item, dict(self.item, **patch)], self.rule)

    def test_multiple_expectations_and_no_input_changes(self):
        source = self.source.replace('def test_ok(self):', 'self.assertEqual(trips(data), [3, 8])')
        source = source.replace(' self.assertEqual(trips', '  self.assertEqual(trips')
        result = correct_expectations(source, [('Checks', 'test_bad')],
                                      [self.item, dict(self.item, line=4, expected=[2, 8])], self.rule)
        self.assertEqual(result, source.replace('[3, 8]', '[2, 8]').replace('(0), 0', '(0), -375'))

    def test_no_dynamic_expectation(self):
        with self.assertRaises(ValueError):
            correct_expectations(self.source.replace('(0), 0', '(0), expected()'),
                                 [('Checks', 'test_bad')], self.reply, self.rule)

    def test_no_authority_on_stale_or_passing_suite(self):
        for change in [dict(snapshot_sha256='old'), dict(success=True), dict(exit_code=2),
                       dict(stderr='ERROR: test_bad (test_app.Checks.test_bad)')]:
            self.ctx['last_result'] = dict(self.ctx['last_result'], **change)
            self.assertIsNone(next(self.start(), None))
            self.setUp()
        self.files['test_app.py'] += '# edited'
        self.assertIsNone(next(self.start(), None))

    def test_no_write_if_denied_or_stale(self):
        for reply in ([], [dict(self.item, quote='unrelated information')]):
            self.reply = reply
            g = self.start()
            self.assertEqual(next(g).action, 'publish_artifact')
            with self.assertRaises(StopIteration):
                g.send(dict(self.ctx, last_result={'id': 'audit'}))
        self.reply = [self.item]
        g = self.start()
        next(g)
        self.assertEqual(g.send(dict(self.ctx, host_workflow=dict(source_snapshot_sha256='other'))).action,
                         'report_blocker')
