import copy
from html.parser import HTMLParser
from pathlib import Path
import tempfile
import unittest

from aawf.report import markdown_html, report_html, report_markdown
from aawf.store import Store
from aawf.trace import export_trace, render_trace


class Tags(HTMLParser):
    def __init__(self, text):
        super().__init__()
        self.tags = []
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))


class ReportTests(unittest.TestCase):
    def setUp(self):
        self.artifact = dict(id="final", author="lead", title="Decision", content="Recommend rollback.\n\n| Rate | Value |\n|---|---|\n| Drain | 30 |")
        self.data = dict(task_id="task", integrity=True,
            events=[dict(event_type="TASK_STARTED", payload=dict(objective="Investigate an incident"))],
            agents=[dict(id="lead", role="lead", status="completed", summary="Integrated the findings"),
                    dict(id="worker", role="worker", status="completed", summary="Calculated capacity"),
                    dict(id="reviewer", role="verifier", status="completed", summary="Reviewed arithmetic")],
            artifacts=[self.artifact, dict(id="work", author="worker", title="Calculation", content={"drain_rate": 30, "assumptions": ["Capacity returns"]})],
            results=[dict(status="completed", verified=True, answer_or_artifact=dict(summary="Approval needed before rollback", artifacts=[self.artifact]),
                          cost=dict(total_tokens=3000, external_cost=.12, uncertain_calls=1, tool_calls=0), elapsed_time=12.5,
                          verification_summary=[dict(author="reviewer", verdict="passed", artifact_id="final", findings=["Arithmetic matches"])] )])

    def test_research_recovery_requires_exact_cited_answer(self):
        from copy import deepcopy
        from aawf.research_report import recovery_markdown
        answer = dict(question_id='research_1', claims=[dict(text='Nine crates',citations=[dict(start_line=2)])])
        finding = dict(id='finding', author='worker', type='research_answer',content=dict(answers=[answer]))
        draft = dict(id='final',author='lead',type='research_answer',content=deepcopy(finding['content']),evidence=['finding'])
        data = dict(events=[dict(event_type='BLOCKED_ASSIGNMENT_REPLACED',payload=dict(
            question_id='research_2', blocked_worker='old', replacement='new'))], artifacts=[finding])
        names = dict(worker='Worker 1', old='Worker 2', new='Worker 3')
        rows = recovery_markdown(data, names, [draft])
        self.assertIn("Worker 3 took over research_2 from Worker 2.", rows)
        self.assertIn("The final answer retained Worker 1's exact finding and citations for research_1.", rows)
        draft['content']['answers'][0]['claims'][0]['citations'][0]['start_line']=3
        self.assertFalse(any('retained' in row for row in recovery_markdown(data, names, [draft])))

    def test_replacement_names_and_scope(self):
        self.assertNotIn('Reassigned programming work', report_markdown(self.data))
        self.data['agents'].append(dict(id='other', role='worker', status='completed'))
        self.data['events'].append(dict(event_type='BLOCKED_ASSIGNMENT_REPLACED',
            payload=dict(blocked_worker='worker', replacement='other', files=['display.py'])))
        self.assertIn('Worker 2 took over from Worker 1. Assigned files: display.py', report_markdown(self.data))

    def test_all_contributions_final_decision_cost_and_verification(self):
        markdown = report_markdown(self.data)
        for phrase in ["Approval needed", "Recommend rollback", "Calculated capacity", "Reviewed arithmetic", "Arithmetic matches", "**Drain rate**", "$0.120000", "3,000", "Capacity returns"]:
            self.assertIn(phrase, markdown)
        self.assertEqual(markdown.count("Recommend rollback"), 1)
        self.assertIn("<table>", report_html(self.data))
        self.assertIn("<strong>Drain rate</strong>", report_html(self.data))
        self.assertNotIn('"drain_rate":', markdown)
        self.assertIn("not proof that an action was executed", markdown)

    def test_paused_failed_and_absent_results_are_not_finished(self):
        for state in ["paused", "blocked", "failed"]:
            data = copy.deepcopy(self.data)
            data["results"][0].update(status=state, verified=False, open_questions=["Resolve the blocker"])
            report = report_markdown(data)
            self.assertIn("Partial results", report)
            self.assertIn("Resolve the blocker", report)
            self.assertNotIn("## Final deliverable", report)
            self.assertIn("Not recorded as passed", report)
        self.data["results"] = []
        self.assertIn("No final summary was recorded", report_markdown(self.data))
        self.assertIn("Calculated capacity", report_markdown(self.data))

    def test_paused_report_names_only_artifacts_with_passing_verdicts(self):
        self.data['results'][0].update(status='paused', verified=False)
        self.data['verification'] = [{'artifact_id':'final', 'verdict':'passed'},
                                     {'artifact_id':'work', 'verdict':'passed'},
                                     {'artifact_id':'work', 'verdict':'unresolved'}]
        report = report_markdown(self.data)
        self.assertIn('Passing review on saved artifact** Decision (final)', report)
        self.assertNotIn('Passing review on saved artifact** Calculation', report)
        self.assertIn('Run completion is pending', report)

    def test_no_active_model_html_and_template_tokens_are_not_replaced(self):
        attack = '<script>alert(1)</script><img src=x onerror=alert(1)> __AAWF_DATA__ __AAWF_REPORT__'
        self.artifact["content"] = attack + '\n\n[click](javascript:alert(1))\n\n```html\n</code><script>bad</script>\n```'
        html = report_html(self.data)
        self.assertNotIn('<script>', html)
        self.assertNotIn('<img', html)
        self.assertFalse(any(tag in {"img", "script", "iframe"} for tag, _ in Tags(html).tags))
        self.assertTrue(all(attrs.get("href", "").startswith("#") for tag, attrs in Tags(html).tags if tag == "a"))
        trace = render_trace(self.data)
        frames = [attrs for tag, attrs in Tags(trace).tags if tag == "iframe"]
        self.assertEqual(len(frames), 1)
        self.assertEqual(frames[0]["sandbox"], "")
        self.assertEqual(frames[0]["srcdoc"], html)
        self.assertIn('__AAWF_DATA__ __AAWF_REPORT__', html)

    def test_export_companions_task_isolation_and_unchanged_audit(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "trace.sqlite")
            try:
                store.event("a", "TASK_STARTED", {"objective": "First task"})
                store.event("b", "TASK_STARTED", {"objective": "Other task secret"})
                before = store.events()
                export_trace(store, "a", Path(tmp) / "trace.html")
                for filename in ["trace.html", "trace-report.html", "trace-report.md"]:
                    text = (Path(tmp) / filename).read_text(encoding="utf-8")
                    self.assertIn("First task", text)
                    self.assertNotIn("Other task secret", text)
                self.assertEqual(before, store.events())
                self.assertTrue(store.verify_integrity())
            finally:
                store.close()

    def test_markdown_lists_quotes_code_and_hostile_attributes(self):
        html = markdown_html('# Title\n\n1. First\n2. Second\n\n- **Point**\n\n> Quote\n\n```\nprint("hi")\n```\n\n<img src=x>')
        for tag in ['<h1 id="title">', '<ol>', '<ul>', '<strong>', '<blockquote>', '<pre><code>']:
            self.assertIn(tag, html)
        self.assertIn('&lt;img src=x&gt;', html)
