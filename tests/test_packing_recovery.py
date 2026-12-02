import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock

from aawf import Decision, Usage
from examples.recover_packing import recover, report_saved
from examples.recruitment_replay import replay


class RecoveryTests(unittest.IsolatedAsyncioTestCase):
    async def test_saved_workers_remain_settled_on_success_and_rejected_synthesis(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            calls = [dict(role=role, cost=.01) for role in ('solver','solver','synthesis')]
            row = dict(capacity=17, proposals=[34,34], repeat=2, maximum_solvers=5, realized_solvers=2,
                       policy='isolated', recruitment='bounded majority', final=None, calls=calls)
            (directory/'assessment.json').write_text(json.dumps(dict(fixture='packing_v1',rows=[row])))
            entries = [dict(event='charged',condition=f"recruitment/1/5/isolated/True/{c['role']}/{i}",
                            usage=dict(cost=.01)) for i,c in enumerate(calls)]
            entries.append(dict(event='completed_condition',result=row))
            (directory/'decisions.jsonl').write_text('\n'.join(map(json.dumps,entries)))
            checkpoint = directory/'replay.sqlite'
            await replay(row,checkpoint)
            for value in (32,34):
                provider = Mock()
                provider.estimate.return_value = Usage(20,10,.02)
                provider.next = AsyncMock(return_value=Decision('publish_artifact',dict(content=value),Usage(10,5,.01)))
                destination = directory/str(value)
                result = await recover(directory,checkpoint,destination,provider,.3)
                self.assertEqual(result['status']=='completed',value==34)
                self.assertTrue(result['same_task'])
                self.assertEqual(result['worker_events'],0)
                self.assertAlmostEqual(result['cumulative_condition_cost'],.04)
                report_saved(directory,checkpoint,destination)
                self.assertIn('Additional worker calls, tokens and charges: zero.',(destination/'report.md').read_text())
                with self.assertRaises(FileExistsError):
                    await recover(directory,checkpoint,destination,provider,.3)
                provider.next.assert_awaited_once()
