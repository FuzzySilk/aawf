from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from aawf.repo_inputs import fetch_selected


class FetchTests(unittest.TestCase):
    def test_selected_pinned_input_and_failed_batches(self):
        with TemporaryDirectory() as tmp, patch('aawf.repo_inputs.read_public_file') as reader:
            out = Path(tmp)/'source'
            sha = 'a'*40
            for repo, rev, paths in [('org/test','main',['a.py']),('org/..',sha,['a.py']),('org/test',sha,['.env'])]:
                with self.assertRaises(ValueError):
                    fetch_selected(repo, rev, paths, out)
            reader.assert_not_called()
            reader.side_effect = [b'ok', bytes([255])]
            with self.assertRaises(ValueError):
                fetch_selected('org/test', sha, ['a.py','b.py'], out)
            self.assertFalse(out.exists())
            reader.side_effect = [b'a\r\n']
            manifest = fetch_selected('org/test', sha, ['docs/a.md'], out)
            self.assertEqual(manifest['commit'], sha)
            self.assertEqual((out/'docs/a.md').read_bytes(), b'a\r\n')
            self.assertTrue((out/'.aawf-origin.json').is_file())
