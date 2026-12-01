import argparse
from pathlib import Path
import tempfile
import unittest
from aawf.lessons import add_parser, execute


class LessonTests(unittest.TestCase):
    def test_scoped_promotion_and_selected_export(self):
        parser = argparse.ArgumentParser()
        add_parser(parser.add_subparsers())
        with tempfile.TemporaryDirectory() as tmp:
            def call(scope,*args):
                return execute(parser.parse_args(['lessons','--library',str(Path(tmp)/scope),*args]))
            key = call('one','add','incident','--title','Restart','--evidence','Replay test','--observation',
                       'File already changed','--advice','Compare bytes')['id']
            self.assertEqual(call('two','search','restart'),[])
            target = Path(tmp)/'restart.md'
            with self.assertRaises(ValueError):
                call('one','export',key,'--output',str(target))
            call('one','review',key,'--finding','Reproduced with a process kill')
            call('one','export',key,'--output',str(target))
            self.assertIn('Reproduced',target.read_text())
            self.assertTrue(call('one','search','BYTES')[0]['reviewed'])
            with self.assertRaises(FileExistsError):
                call('one','export',key,'--output',str(target))
