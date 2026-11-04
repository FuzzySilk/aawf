"""Typed ordinary-artifact transport. Publication authority stays in the host."""
from .review_protocol import obj
from .store import canonical

NAME = 'aawf_publish_artifact'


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


def function():
    return {'type': 'function', 'name': NAME, 'strict': True, 'parameters': schema(),
            'description': 'Publish one ordinary artifact with required type, title, content and evidence. '
                'The host assigns ID/author and validates references. Does not approve or complete work. '
                'Use dedicated program/research publication functions for their structured deliverables when advertised.'}


def publication(parameters, decode):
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
    return {key: parameters[key] for key in ('type', 'title', 'evidence', 'confidence', 'objective')} | {'content': content}


def history_parameters(arguments):
    """Represent an already executed host action, never replay or repair it."""
    if not {'type', 'title', 'content'}.issubset(arguments) or set(arguments) - {'type', 'title', 'content', 'evidence', 'confidence', 'objective'}:
        return None
    content = arguments['content']
    return {'type': arguments['type'], 'title': arguments['title'],
            'content_format': 'text' if isinstance(content, str) else 'json',
            'content': content if isinstance(content, str) else canonical(content),
            'evidence': arguments.get('evidence') or [], 'confidence': arguments.get('confidence'),
            'objective': arguments.get('objective')}
