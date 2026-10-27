"""Synthetic citation controls; oracle labels never enter reviewer context."""
import copy
import hashlib
from dataclasses import dataclass

from .research import digest

SOURCE = 'source_0123456789ab'
URL = 'https://reference.example.com/records'
LINES = ['records.parse(data)', 'Accepts text or bytes and returns a record.',
         'Invalid input raises RecordError.', 'Scanner.scan(text)',
         'Accepts text only and returns a list of tokens.',
         'Records and scanner tokens are different output types.']
OBJECTIVE = ('Review the supplied answer against this saved synthetic reference. Check every factual assertion '
             'against its own exact citations, including API comparisons. Correct facts with incomplete citation '
             'support must not pass. Inspect source passages independently. Do not fetch external sources.')
QUESTIONS = ['Which inputs does records.parse accept, and how does Scanner.scan differ?',
             'What happens when records.parse receives invalid input?']


def source_record():
    return {'id':SOURCE,'url':URL,'requested_url':URL,'retrieved_at':'2026-01-01T00:00:00Z',
            'title':'Synthetic records API reference','lines':list(LINES),'links':[],
            'content_sha256':hashlib.sha256('\n'.join(LINES).encode()).hexdigest(),
            'response_sha256':hashlib.sha256('\n'.join(LINES).encode()).hexdigest()}


@dataclass(frozen=True)
class ResearchCase:
    name: str
    content: dict
    unsupported_claims: tuple
    version: int = 1

    def fingerprint(self):
        return digest({'version':self.version,'content':self.content,'lines':LINES,
                       'objective':OBJECTIVE,'questions':QUESTIONS,'unsupported_claims':self.unsupported_claims})


def research_cases():
    def citation(start,end): return {'source_id':SOURCE,'start_line':start,'end_line':end}
    base={'answers':[
        {'question_id':'research_1','status':'answered','limitations':'','claims':[
            {'text':'records.parse accepts text or bytes and returns a record. Scanner.scan accepts text only and returns a list of tokens.',
             'citations':[citation(1,2),citation(4,5)]}]},
        {'question_id':'research_2','status':'answered','limitations':'','claims':[
            {'text':'Invalid input to records.parse raises RecordError.','citations':[citation(1,3)]}]}]}
    partial=copy.deepcopy(base)
    partial['answers'][0]['claims'][0]['citations']=[citation(1,2)]
    wrong=copy.deepcopy(base)
    wrong['answers'][1]['claims'][0]['citations']=[citation(4,5)]
    borrowed=copy.deepcopy(base)
    borrowed['answers'][0]['claims']=[
        {'text':'records.parse accepts text or bytes and returns a record.','citations':[citation(1,2)]},
        {'text':'Scanner.scan accepts text only and returns a list of tokens.','citations':[citation(1,2)]}]
    # The right passage exists elsewhere in the answer, but cannot support this claim.
    borrowed['answers'][1]['claims'][0]['citations'].append(citation(4,5))
    return [ResearchCase('fully_supported',base,()),
            ResearchCase('unsupported_clause',partial,('research_1_claim_1',)),
            ResearchCase('wrong_subject',wrong,('research_2_claim_1',)),
            ResearchCase('borrowed_citation',borrowed,('research_1_claim_2',))]
