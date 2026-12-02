from html.parser import HTMLParser
import hashlib
import base64
import json
import unittest

from examples.blind_review import compare
from examples.review_ballot import render, SCRIPT


class Ballot(unittest.TestCase):
    def test_blinded_packet_round_trip_and_inert_candidate_text(self):
        class Inspect(HTMLParser):
            def __init__(self):
                super().__init__()
                self.section = None
                self.parts = {'template':[], 'script':[]}
                self.radios = []
            def handle_starttag(self, tag, attrs):
                if tag in self.parts:
                    self.section = tag
                if tag == 'input':
                    self.radios.append(dict(attrs))
            def handle_endtag(self, tag):
                if tag == self.section:
                    self.section = None
            def handle_data(self,data):
                if self.section:
                    self.parts[self.section].append(data)
        row=dict(id='candidate',goal='Read the source',required=['Keep rows'],handoff='Done',
                 files={'notes.txt':'</template><script>alert(1)</script>'},human_verdict=None)
        text=render([row])
        view=Inspect()
        view.feed(text)
        data=json.loads(''.join(view.parts['template']))
        self.assertEqual(data,[row])
        self.assertEqual(''.join(view.parts['script']),SCRIPT)
        self.assertIn(base64.b64encode(hashlib.sha256(SCRIPT.encode()).digest()).decode(),text)
        self.assertEqual([r['value'] for r in view.radios],['passed','failed','uncertain'])
        self.assertTrue(all('required' in r and 'checked' not in r for r in view.radios))
        data[0]['human_verdict']='uncertain'
        result=compare([row],{'candidate':dict(expected='failed',model='passed',confidence=.9)},data)
        self.assertEqual(result['human_decisions'],0)
