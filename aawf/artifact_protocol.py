"""Typed ordinary-artifact transport. Publication authority stays in the host."""
from .review_protocol import obj
from .store import canonical

NAME = 'aawf_publish_artifact'
READ_NAME = 'aawf_read_artifacts'


def read_function():
    return {'type': 'function', 'name': READ_NAME, 'strict': True,
        'description': 'Read one or more exact artifact IDs in a single call. Returns only artifacts you may see; unavailable IDs do not reveal whether hidden records exist. Use this instead of putting multiple IDs into a search string.',
        'parameters': obj({'artifact_ids': {'type': 'array', 'items': {'type': 'string', 'minLength': 1, 'maxLength': 100},
                                         'minItems': 1, 'maxItems': 20}})}


def read_arguments(args):
    if not isinstance(args, dict) or set(args) != {'artifact_ids'}:
        raise ValueError('artifact_read_fields')
    ids = args['artifact_ids']
    if (not isinstance(ids, list) or not 1 <= len(ids) <= 20
            or any(not isinstance(ref, str) or not ref.strip() or len(ref) > 100 for ref in ids)
            or len(set(ids)) != len(ids)):
        raise ValueError('artifact_read_ids')
    return args


def schema():
    text = {'type': 'string', 'minLength': 1, 'maxLength': 50000}
    return obj({'type': {**text, 'description': 'Artifact type required by the task, e.g. finding or design.'},
                'title': {**text, 'description': 'Required human-readable title.'},
                'content_format': {'type': 'string', 'enum': ['text', 'json']},
                'content': {'type': 'string', 'description': 'Plain prose for text; one valid JSON value for json. Match the task content contract.'},
                'evidence': {'type': 'array', 'items': text, 'maxItems': 100,
                             'description': 'Actual artifact IDs only. No message IDs, filenames or invented IDs. Use [] when none.'},
                'confidence': {'type': ['number', 'null'], 'minimum': 0, 'maximum': 1},
                'objective': {'type': ['string', 'null'], 'minLength': 1, 'maxLength': 50000}})


def function(source=None):
    parameters = schema()
    if source:
        parameters['properties']['evidence_refs'] = {
            'type': 'array', 'items': {'type': 'string', 'enum': [source['id']]}, 'maxItems': 1,
            'description': 'Attach the host copy of your assigned source or use [] for no attachment.'}
        parameters['required'].append('evidence_refs')
    return {'type': 'function', 'name': NAME, 'strict': True, 'parameters': parameters,
            'description': 'Publish one ordinary artifact with required type, title, content and evidence. '
                'The host assigns ID/author and validates references. Does not approve or complete work. '
                'Use dedicated program/research publication functions for their structured deliverables when advertised.'}


def publication(parameters, decode, source=None):
    attached = {}
    if source and isinstance(parameters, dict) and 'evidence_refs' in parameters:
        parameters = dict(parameters)
        refs = parameters.pop('evidence_refs')
        if refs not in ([], [source['id']]):
            raise ValueError('artifact_publication_source')
        attached['evidence_refs'] = refs
    if not isinstance(parameters, dict) or set(parameters) != set(schema()['properties']):
        raise ValueError('artifact_publication_fields')
    for key in ('type', 'title'):
        if not isinstance(parameters[key], str) or not parameters[key].strip() or len(parameters[key]) > 50000:
            raise ValueError('artifact_publication_text')
    objective = parameters['objective']
    if objective is not None and (not isinstance(objective, str) or not objective.strip() or len(objective) > 50000):
        raise ValueError('artifact_publication_objective')
    confidence = parameters['confidence']
    if confidence is not None and (type(confidence) not in (int, float) or not 0 <= confidence <= 1):
        raise ValueError('artifact_publication_confidence')
    refs = parameters['evidence']
    if not isinstance(refs, list) or len(refs) > 100 or any(not isinstance(ref, str) or not ref.strip() or len(ref) > 50000 for ref in refs):
        raise ValueError('artifact_publication_evidence')
    if parameters['content_format'] not in ('text', 'json') or not isinstance(parameters['content'], str):
        raise ValueError('artifact_publication_content')
    content = decode(parameters['content'], 'artifact_content') if parameters['content_format'] == 'json' else parameters['content']
    if len(canonical(content).encode('utf-8')) > 64000:
        raise ValueError('artifact_publication_size')
    return {key: parameters[key] for key in ('type', 'title', 'evidence', 'confidence', 'objective')} | {'content': content} | attached


def history_parameters(arguments):
    """Represent an already executed host action, never replay or repair it."""
    if not {'type', 'title', 'content'}.issubset(arguments) or set(arguments) - {'type', 'title', 'content', 'evidence', 'confidence', 'objective', 'evidence_refs'}:
        return None
    content = arguments['content']
    return {'type': arguments['type'], 'title': arguments['title'],
            'content_format': 'text' if isinstance(content, str) else 'json',
            'content': content if isinstance(content, str) else canonical(content),
            'evidence': arguments.get('evidence') or [], 'confidence': arguments.get('confidence'),
            'objective': arguments.get('objective'),
            **({'evidence_refs': arguments['evidence_refs']} if 'evidence_refs' in arguments else {})}
