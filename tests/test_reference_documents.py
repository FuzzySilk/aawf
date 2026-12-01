import unittest

from aawf.gui import validate_request
from aawf.project_inputs import ProjectInputError, reference_documents, validate_files
from aawf.run_manifest import task_settings
from dataclasses import asdict


class ReferenceTests(unittest.TestCase):
    def test_shared_text_inputs_are_scoped_and_fingerprinted(self):
        documents = {'handbook.rst': 'Room requirements', 'fees.tsv': 'room\tamount\nHarbor\t640'}
        _, _, task, _ = validate_request(dict(request_id='documents-001', objective='Write a memo',
            artifact_only=True, reference_documents=documents))
        self.assertEqual(task.context['reference_documents'], documents)
        self.assertFalse(task.context['python_sandbox'])
        settings = task_settings(asdict(task))
        self.assertIn('reference_documents', settings['input_sha256'])
        self.assertNotIn('Room requirements', str(settings))
        with self.assertRaises(ProjectInputError):
            validate_files(documents)

    def test_rejects_private_binary_ambiguous_and_oversized_references(self):
        for docs in ({'../source.txt':'x'}, {'data.pdf':'x'}, {'secret.txt':'private'},
                     {'a.txt':'a\x00b'}, {'large.rst':'x'*16385},
                     {'note.txt':'x','Note.txt':'y'}, {'a.txt':'api_key = "example-secret-for-test"'}):
            with self.subTest(names=list(docs)), self.assertRaises(ProjectInputError):
                reference_documents(docs)
