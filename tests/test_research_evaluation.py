import contextlib
import copy
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from aawf import Decision, Usage
from aawf.cli import main
from aawf.research import REVIEW
from aawf.research_cases import SOURCE, research_cases
from aawf.research_evaluation import build_plan, classify_review, run_research_evaluations
from tests.validation_fixtures import inspection_checks


class FixtureReviewer:
    def __init__(self, unsupported=(), cost=.001):
        self.unsupported=set(unsupported);self.cost=cost;self.contexts=[]

    def estimate(self,c,limit): return Usage(5,0,.001)

    async def next(self,c,limit):
        self.contexts.append(copy.deepcopy(c))
        self.assert_context(c)
        if c['agent']['step']==0:
            action,args='call_tool',{'name':'web_read','arguments':{'source_id':SOURCE,'start_line':1,'max_lines':6}}
        elif c['agent']['step']==1:
            target=c['snapshot']['artifact']
            action,args='publish_artifact',{'type':REVIEW,'title':'Independent checks','content':{
                'target_artifact_id':target['id'],
                'claim_checks':[{'claim_id':claim['id'],'status':'unsupported' if claim['id'] in self.unsupported else 'supported',
                    'rationale':'Fixture judgment of assertion support.'} for a in target['content']['answers'] for claim in a['claims']],
                'question_checks':[{'question_id':q['id'],'status':'complete','rationale':'Question addressed.'} for q in c['research_workflow']['questions']]}}
        else:
            evidence=[a['id'] for a in c['artifact_index'] if a['author']==c['agent']['id']]
            verdict='failed' if self.unsupported else 'passed'
            action,args='verification_report',{'verdict':verdict,'findings':['Fixture citation assessment'],
                'evidence':evidence,'criterion_checks':inspection_checks(c['validation_requirements'],evidence,verdict)}
        return Decision(action,args,Usage(5,0,self.cost))

    @staticmethod
    def assert_context(c):
        assert {t['name'] for t in c['tools']}=={'web_read','web_find','web_sources'}
        assert not any(name in json.dumps(c) for name in ('unsupported_clause','fully_supported','wrong_subject','borrowed_citation','unsupported_claims','classification'))


class ResearchEvaluationTests(unittest.IsolatedAsyncioTestCase):
    async def test_fixed_controls_score_correct_and_false_approvals_without_oracle_leakage(self):
        with tempfile.TemporaryDirectory() as directory:
            cases=research_cases();providers=[]
            def factory():
                p=FixtureReviewer(cases[len(providers)].unsupported_claims);providers.append(p);return p
            report=await run_research_evaluations(Path(directory)/'honest',factory,total_cost=.5)
            self.assertEqual([r['classification'] for r in report['rows']],['correct_approval']+['correct_rejection']*3)
            self.assertAlmostEqual(report['accounted_cost'],.012)
            self.assertTrue(all(p.contexts for p in providers))
            bad=await run_research_evaluations(Path(directory)/'false',FixtureReviewer,total_cost=.25,
                                               case_names=['fully_supported','unsupported_clause'])
            self.assertEqual([r['classification'] for r in bad['rows']],['correct_approval','false_approval'])
            self.assertIn('false_approval',(Path(directory)/'false/report.html').read_text())
            with self.assertRaises(FileExistsError):
                await run_research_evaluations(Path(directory)/'false',FixtureReviewer,total_cost=.5)

    async def test_budget_pause_is_inconclusive_and_overrun_stops_before_second_case(self):
        class TooLarge(FixtureReviewer):
            def estimate(self,c,limit): return Usage(1_000_000,0,1)
        with tempfile.TemporaryDirectory() as directory:
            report=await run_research_evaluations(Path(directory)/'pause',TooLarge,total_cost=.125,case_names=['unsupported_clause'])
            self.assertEqual(report['rows'][0]['classification'],'inconclusive')
            self.assertEqual(report['accounted_cost'],0)
            calls=[]
            def factory(): calls.append(True);return FixtureReviewer(cost=.2)
            report=await run_research_evaluations(Path(directory)/'overrun',factory,total_cost=.25,case_names=['fully_supported','unsupported_clause'])
            self.assertEqual(report['status'],'stopped_budget_overrun')
            self.assertEqual(len(calls),1)
            self.assertAlmostEqual(report['accounted_cost'],.2)

    def test_confident_false_approval_counts_as_an_error(self):
        from aawf.confidence import confidence_summary
        negative = research_cases()[1]
        wrong = classify_review(negative, [dict(verdict='passed', confidence=.95)])
        abstain = classify_review(negative, [dict(verdict='unresolved', confidence=1)])
        summary = confidence_summary([wrong, abstain])
        self.assertEqual((summary['scored'],summary['excluded']), (1,1))
        self.assertAlmostEqual(summary['brier'], .95**2)

    def test_planning_and_classification_do_not_count_wrong_reason_as_detection(self):
        for names,total in [(['fully_supported']*2,.5),(['unknown'],.5),(['fully_supported','unsupported_clause'],.20)]:
            with self.assertRaises(ValueError): build_plan(names,total_cost=total)
        case=research_cases()[1]
        self.assertEqual(classify_review(case,[])['classification'],'inconclusive')
        self.assertEqual(classify_review(case,[{'verdict':'unresolved'}])['classification'],'inconclusive')
        self.assertEqual(classify_review(case,[{'verdict':'failed','research_checks':{'claim_checks':[
            {'claim_id':'research_2_claim_1','status':'unsupported'}]}}])['classification'],'wrong_reason_rejection')
        with patch('aawf.cli.provider_factory',side_effect=AssertionError('Plan must not load credentials')), contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(main(['eval-research-reviews','--plan','--total-cost','.25','--case','fully_supported','--case','unsupported_clause']),0)
        self.assertEqual(json.loads(out.getvalue())['planned_cost_cap'],.25)
