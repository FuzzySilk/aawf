import json
import os
from pathlib import Path
import tempfile
import unittest

from aawf.acceptance_profiles import RELEASE_SORT_CHECKS
from aawf.gui import validate_request
from aawf.sandbox import DockerPython, sandbox_status
from aawf.tools import FileWorkspace


class ReleaseContractTests(unittest.TestCase):
    def test_example_selects_registered_check(self):
        request = json.loads((Path(__file__).resolve().parents[1]/'examples/release_sort.json').read_text())
        task = validate_request(request)[2]
        self.assertEqual(task.context['host_acceptance']['profile'],'release_sort_v1')


@unittest.skipUnless(os.environ.get('AAWF_VERSION_TESTS') == '1','requires prepared versions image')
class ReleaseDockerTests(unittest.IsolatedAsyncioTestCase):
    async def test_reference_and_defective_deliveries(self):
        state = sandbox_status('versions')
        self.assertTrue(state['ready'],state)
        with tempfile.TemporaryDirectory() as folder:
            ws = FileWorkspace(folder)
            docker = DockerPython(ws,state['image_id'],state['execution_environment'])
            correct = 'return sorted(values, key=Version)'
            for operation, documented, passed in [(correct,['1','2','10'],True), ('return sorted(values)',['1','10','2'],False),
                    ('values.sort(key=Version); return values',['1','2','10'],False), (correct,['1','10','2'],False)]:
                ws.write('releases.py','from packaging.version import Version\ndef ordered(values):\n    '+operation+'\n')
                example = json.dumps({'input':['10','2','1'],'output':documented})
                ws.write('README.md','```json\n'+example+'\n```\n')
                result = await docker.run_check(RELEASE_SORT_CHECKS)
                self.assertEqual(result['success'],passed,result)
