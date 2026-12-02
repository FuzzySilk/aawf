"""A lost lead response must be accounted before the next model call."""
from contextlib import closing
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from aawf import Decision, Usage
from aawf.gui import Dashboard
from aawf.store import Store


CRASH = """
import os,sys,time
from aawf import Usage
from aawf.gui import Dashboard
class Lost:
    def estimate(self,*args): return Usage(10,10,.01)
    async def next(self,*args): os._exit(74)
d=Dashboard(sys.argv[1],settings_loader=lambda:{},live_factory=lambda **_:Lost())
d.start(dict(objective='Recover the lead response',request_id='model-crash'))
time.sleep(10)
"""


class InterruptedModelTests(unittest.TestCase):
    def test_reported_or_uncertain_settlement_before_resume(self):
        for reported in (True, False):
            with self.subTest(reported=reported), tempfile.TemporaryDirectory() as tmp:
                child=subprocess.run([sys.executable,'-c',CRASH,tmp],timeout=20)
                self.assertEqual(child.returncode,74)
                directory,=Path(tmp).glob('gui_*')
                with closing(Store.readonly(directory/'trace.sqlite')) as db:
                    request=db.events()[-1]
                usage=dict(mode='reported',tokens=7,cost=.003,reference='fixture receipt') if reported else dict(mode='reservation')
                contexts=[]
                class Next:
                    def estimate(self,*args): return Usage(10,10,.01)
                    async def next(self,ctx,limit):
                        contexts.append(ctx)
                        return Decision('report_blocker',dict(reason='Stop the fixture'))
                with closing(Dashboard(tmp,settings_loader=lambda:{},live_factory=lambda **_:Next())) as d:
                    self.assertTrue(d.snapshot(directory.name)['can_settle'])
                    self.assertFalse(d.snapshot(directory.name)['can_resume'])
                    self.assertTrue(d.settle_request(directory.name,request['event_id'],usage))
                    self.assertFalse(d.settle_request(directory.name,request['event_id'],usage))
                with closing(Dashboard(tmp,settings_loader=lambda:{},live_factory=lambda **_:Next())) as d:
                    d.resume(directory.name,dict(request_id='resume-model'))
                    d.runs[directory.name].future.result(timeout=10)
                    self.assertEqual(d.snapshot(directory.name)['metrics']['tokens'],7 if reported else 20)
                self.assertEqual(len(contexts),1)
                self.assertTrue(contexts[0]['last_result']['previous_result']['lost_response'])
                self.assertEqual(contexts[0]['agent']['step'],1)
