"""Typed review transport. Authority and evidence provenance stay in the controller."""
import re

from .models import positive


def obj(properties):
    return {'type': 'object', 'properties': properties, 'required': list(properties), 'additionalProperties': False}


def line_catalog(context):
    """Bound the repeated inline schema enums. Keep literal mode for large targets."""
    if not context.get('target_quote_policy'):
        return {}
    content = context.get('snapshot', {}).get('artifact', {}).get('content')
    if not isinstance(content, str):
        return {}
    lines = {f'L{i}': line for i, line in enumerate(content.splitlines(), 1) if line.strip()}
    if len(lines) > 200 or any(len(line) > 1000 for line in lines.values()):
        return {}
    return lines


def numbered_review(context):
    lines = line_catalog(context)
    if not lines:
        return context
    snapshot = context['snapshot']
    return {**context, 'snapshot': {**snapshot, 'artifact': {**snapshot['artifact'], 'content': lines}},
            'target_quote_policy': 'For every criterion select target_quotes by line ID from the numbered '
            'snapshot.artifact.content. Select 1-8 distinct supporting lines for a pass, covering every part. '
            'Explain relevance in rationale. Mark missing support failed or unverified with []. '
            'The host resolves labels verbatim. A matching phrase alone is insufficient.'}


def resolve_lines(report, context):
    lines = line_catalog(context)
    if not lines:
        return
    for row in report['criterion_checks']:
        ids = row.get('target_quotes')
        if not isinstance(ids, list) or any(not isinstance(i, str) or i not in lines for i in ids):
            raise ValueError('review_line_reference')
        row['target_quotes'] = [lines[i] for i in ids]


def review_schema(context):
    lines = line_catalog(context)
    agent = context.get('agent', {})
    own = [a['id'] for a in context.get('artifact_index', []) if a.get('author') == agent.get('id')]
    research = (context.get('research_workflow') or {}).get('submission')
    scoped_reviews = research.get('review_artifact_ids',[]) if isinstance(research,dict) else []
    if scoped_reviews:
        own = scoped_reviews
    criteria = [r['id'] for r in context.get('validation_requirements', [])]
    events = [r['event_id'] for r in context.get('execution_evidence', [])]
    def refs(prefix, choices):
        item = {'type': 'string', 'pattern': '^' + prefix + '[a-zA-Z0-9_]+$'}
        if choices: item['enum'] = choices
        return {'type': 'array', 'items': item, 'maxItems': 100}
    evidence = refs('artifact_', own)
    if scoped_reviews:
        evidence['maxItems'] = 1
    methods = []
    for method in ('inspection', 'execution', 'not_checked'):
        tool_refs = refs('event_', events)
        tool_refs.update({'minItems': 1} if method == 'execution' else {'maxItems': 0})
        methods.append(obj({
            'criterion_id': {'type': 'string', **({'enum': criteria} if criteria else {})},
            'status': {'type': 'string', 'enum': ['unverified'] if method == 'not_checked' else ['passed', 'failed', 'unverified']},
            'method': {'type': 'string', 'enum': [method]},
            'rationale': {'type': 'string', 'minLength': 1, 'maxLength': 4000},
            'evidence': evidence,
            'tool_event_ids': tool_refs,
            **({'target_quotes': {'type': 'array', 'maxItems': 8,
                'items': ({'type': 'string', 'enum': list(lines)} if lines else
                          {'type':'string', 'minLength':1, 'maxLength':1000}),
                'description': ('Select supporting line IDs from the assigned content.' if lines else
                                'Exact substrings of the assigned content. Required to pass.')}}
               if context.get('target_quote_policy') else {}),
        }))
    return obj({
        'verdict': {'type': 'string', 'enum': (['failed','unresolved'] if research is not None and not scoped_reviews
                                             else ['passed', 'failed', 'unresolved'])},
        'findings': {'type': 'array', 'items': {'type': 'string', 'minLength': 1}, 'minItems': 1},
        'evidence': {**evidence, 'minItems': 1, 'description': ('Select one of your structured research review IDs for the assigned candidate; candidate/source/note IDs do not qualify.'
                     if scoped_reviews else 'Your published artifact IDs. Never put event IDs here.')},
        'confidence': {'type': ['number', 'null'], 'minimum': 0, 'maximum': 1},
        'criterion_checks': {'type': 'array', 'items': {'anyOf': methods}, 'maxItems': len(criteria)},
    })


def validate_review_shape(value):
    """Reject malformed native responses before dispatch; never infer a verdict."""
    if not isinstance(value, dict) or set(value) != {'verdict', 'findings', 'evidence', 'confidence', 'criterion_checks'}:
        raise ValueError('review_fields')
    def refs(items, prefix, required=False):
        return (isinstance(items, list) and len(items) <= 100 and (bool(items) or not required)
                and all(isinstance(v, str) and re.fullmatch(prefix + r'[a-zA-Z0-9_]+', v) for v in items))
    if value['verdict'] not in ('passed', 'failed', 'unresolved'):
        raise ValueError('review_verdict')
    if not isinstance(value['findings'], list) or not value['findings'] or any(not isinstance(v, str) or not v.strip() for v in value['findings']):
        raise ValueError('review_findings')
    if not refs(value['evidence'], 'artifact_', True): raise ValueError('review_artifact_references')
    try:
        if value['confidence'] is not None:
            positive(value['confidence'], 'confidence', zero=True)
            if value['confidence'] > 1: raise ValueError('confidence')
    except (TypeError, ValueError): raise ValueError('review_confidence') from None
    if not isinstance(value['criterion_checks'], list): raise ValueError('review_criteria')
    for row in value['criterion_checks']:
        keys = {'criterion_id', 'status', 'method', 'rationale', 'evidence', 'tool_event_ids'}
        if not isinstance(row, dict) or set(row) not in (keys, keys | {'target_quotes'}):
            raise ValueError('review_criterion_fields')
        if (not isinstance(row['criterion_id'], str) or not row['criterion_id']
                or row['status'] not in ('passed', 'failed', 'unverified')
                or row['method'] not in ('inspection', 'execution', 'not_checked')
                or not isinstance(row['rationale'], str) or not row['rationale'].strip() or len(row['rationale']) > 4000):
            raise ValueError('review_criterion_values')
        if not refs(row['evidence'], 'artifact_') or not refs(row['tool_event_ids'], 'event_'):
            raise ValueError('review_criterion_references')
        if (row['method'] == 'execution') != bool(row['tool_event_ids']): raise ValueError('review_execution_references')
        if row['method'] == 'not_checked' and row['status'] != 'unverified': raise ValueError('review_unchecked_status')
