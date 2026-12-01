import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile
from aawf.apply_change import review_change


class ApplyTests(unittest.TestCase):
    def test_preview_apply_retry_and_local_drift(self):
        for kind, old, new in [('added', None,b''), ('deleted',b'abc',None), ('modified',b'abc',b'new\r\n')]:
            with self.subTest(kind=kind), TemporaryDirectory() as tmp:
                root = Path(tmp)
                target = root/'a.py'
                digest = lambda data: hashlib.sha256(data).hexdigest() if data is not None else None
                row = dict(path='a.py', change=kind, before_sha256=digest(old), after_sha256=digest(new))
                bundle = root/'export.zip'
                with ZipFile(bundle,'w') as archive:
                    archive.writestr('changes.json',json.dumps({'files':[row]}))
                    if new is not None:
                        archive.writestr('files/a.py',new)
                if old is not None:
                    target.write_bytes(old)
                token = review_change(bundle, root, 'a.py')['confirm']
                with self.assertRaises(ValueError):
                    review_change(bundle, root, 'a.py','wrong')
                target.write_bytes(b'local work')
                with self.assertRaisesRegex(ValueError,'baseline'):
                    review_change(bundle,root,'a.py',token)
                self.assertEqual(target.read_bytes(),b'local work')
                if old is None:
                    target.unlink()
                else:
                    target.write_bytes(old)
                self.assertEqual(review_change(bundle,root,'a.py',token)['status'],'applied')
                self.assertEqual(target.read_bytes() if target.exists() else None,new)
                self.assertEqual(review_change(bundle,root,'a.py',token)['status'],'already applied')
