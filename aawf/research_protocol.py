"""Typed research publication transport; authority remains in research/runtime."""
from .research import ANSWER, REVIEW
from .review_protocol import obj

FUNCTIONS = {'aawf_publish_research_answer': ANSWER, 'aawf_publish_research_review': REVIEW}
COMPLETE = 'aawf_complete_research'


def completion_schema(choices=None):
    return obj({'artifact_id':{'type':'string','minLength':1,'maxLength':200,
                               **({'enum':choices} if choices else {})},
                'summary':{'type':'string','minLength':1,'maxLength':8000}})


def completion(parameters):
    if not isinstance(parameters,dict) or set(parameters) != {'artifact_id','summary'}:
        raise ValueError('research_completion_fields')
    for key,limit in (('artifact_id',200),('summary',8000)):
        if not isinstance(parameters[key],str) or not parameters[key].strip() or len(parameters[key])>limit:
            raise ValueError('research_completion_text')
    return {'summary':parameters['summary'], 'artifacts':[parameters['artifact_id']]}


def schema(kind, workflow=None):
    workflow = workflow or {}
    def text(limit=2000, choices=None, empty=False):
        return {'type':'string', 'minLength':0 if empty else 1, 'maxLength':limit,
                **({'enum':choices} if choices else {})}
    def array(item, limit, minimum=0):
        return {'type':'array', 'items':item, 'minItems':minimum, 'maxItems':limit}
    question = text(100, [q['id'] for q in workflow.get('questions',[])])
    if kind == ANSWER:
        citation = obj({'source_id':text(100), 'start_line':{'type':'integer','minimum':1},
                        'end_line':{'type':'integer','minimum':1}})
        claim = obj({'text':text(3000), 'citations':array(citation,3,1)})
        answer = obj({'question_id':question, 'status':text(20,['answered','unresolved']),
                      'claims':array(claim,10), 'limitations':text(empty=True)})
        return obj({'title':text(300), 'answers':array(answer,20,1)})
    def check(id_key, id_schema, statuses):
        return obj({id_key:id_schema, 'status':text(20,statuses), 'rationale':text()})
    target = workflow.get('content_format',{}).get('target_artifact_id')
    properties = {'title':text(300), 'target_artifact_id':text(100,[target] if target else None),
                'claim_checks':array(check('claim_id',text(100),['supported','unsupported','unverified']),40),
                'question_checks':array(check('question_id',question,['complete','incomplete','unverified']),20)}
    if workflow.get('part_mapping'):
        choices = {}
        for part in workflow['part_mapping']:
            claims = workflow['part_claims'].get(part['question_id'], {})
            choices[part['id']] = {**text(100,[*claims,'missing','unverified']),
                'description':part['text'] + ' Select the claim that answers this specific part, or missing or unverified.'}
        properties['part_checks'] = obj(choices)
    return obj(properties)


def advertised(context):
    workflow = context.get('research_workflow') or {}
    kind = workflow.get('artifact_type')
    verifier = context.get('agent',{}).get('role') == 'verifier'
    if kind not in (ANSWER,REVIEW) or (kind == REVIEW) != verifier:
        return []
    name = next(name for name,value in FUNCTIONS.items() if value == kind)
    functions = [{'type':'function', 'name':name, 'strict':True, 'parameters':schema(kind,workflow),
             'description':'Publish structured research evidence directly. Host validates citations, permissions and contract; publication does not approve or complete the task.'}]
    choices = workflow.get('delivery',{}).get('ready_artifact_ids',[])
    if kind == ANSWER and context.get('agent',{}).get('role') == 'lead' and choices:
        functions.append({'type':'function','name':COMPLETE,'strict':True,'parameters':completion_schema(choices),
                          'description':'Finish with your explicitly selected research answer and summary. Review evidence is not a deliverable. All host completion gates are rechecked.'})
    return functions


def publication(name, parameters, workflow=None):
    """Check transport shape even if a provider ignores strict mode. No execution."""
    def validate(value, spec):
        kind = spec['type']
        good = {'object':isinstance(value,dict), 'array':isinstance(value,list),
                'string':isinstance(value,str), 'integer':type(value) is int}[kind]
        if not good: raise ValueError('research_function_argument_type')
        if kind == 'object':
            if set(value) != set(spec['properties']): raise ValueError('research_function_keys')
            for key, child in spec['properties'].items(): validate(value[key],child)
        elif kind == 'array':
            if not spec['minItems'] <= len(value) <= spec['maxItems']: raise ValueError('research_function_array_length')
            for child in value: validate(child,spec['items'])
        elif kind == 'string':
            if not spec['minLength'] <= len(value) <= spec['maxLength']: raise ValueError('research_function_text_length')
            if 'enum' in spec and value not in spec['enum']: raise ValueError('research_function_enum')
        elif value < spec['minimum']: raise ValueError('research_function_line_range')
    kind = FUNCTIONS[name]
    validate(parameters,schema(kind,workflow))
    return {'type':kind,'title':parameters['title'],
            'content':{k:v for k,v in parameters.items() if k != 'title'}}
