"""Typed repair notes; the repair workflow still checks authority and provenance."""
from .review_protocol import obj


def repair_schema(context):
    checklist = (context.get('host_workflow') or {}).get('repair_checklist') or {}
    criteria = [r['criterion_id'] for r in checklist.get('items', []) if not r.get('repair_notes')]
    evidence = [r['id'] for r in checklist.get('producer_evidence', [])]
    candidate, review = checklist.get('current_candidate_id'), checklist.get('verification_id')
    if not (criteria and evidence and candidate and review):
        return None  # Publish a current candidate and producer evidence first.

    def refs(choices, description):
        item = {'type': 'string'}
        if choices:
            item['enum'] = choices
        # None means a historical run has no saved comparison baseline.
        return {'type': 'array', 'items': item, 'maxItems': 0 if choices == [] else 200,
                'description': description}

    return obj({
        'artifact_id': {'type': 'string', 'enum': [candidate]},
        'verification_id': {'type': 'string', 'enum': [review]},
        'repairs': {'type': 'array', 'minItems': 1, 'maxItems': len(criteria), 'items': obj({
            'criterion_id': {'type': 'string', 'enum': criteria},
            'change_summary': {'type': 'string', 'minLength': 1, 'maxLength': 4000},
            'files': refs(checklist.get('changed_files'),
                          'Only relevant files changed SINCE this rejected candidate, not earlier repairs. '
                          'Use [] for a new check or explanation without a file change.'),
            'evidence': {**refs(evidence, 'Relevant producer artifacts published after this review; never the manifest.'),
                         'minItems': 1},
            'tool_event_ids': refs([r['event_id'] for r in checklist.get('successful_producer_checks', [])],
                                   'Relevant successful producer executions on current source after this review; '
                                   'use [] for inspection-only claims.'),
        })},
    })


def validate_repair_shape(value):
    """Validate transport only. Never fill in claims or accept them as verification."""
    if not isinstance(value, dict) or set(value) != {'artifact_id', 'verification_id', 'repairs'}:
        raise ValueError('repair_fields')
    if any(not isinstance(value[k], str) or not value[k].strip() for k in ('artifact_id', 'verification_id')):
        raise ValueError('repair_target_ids')
    if not isinstance(value['repairs'], list) or not value['repairs']:
        raise ValueError('repair_items')
    seen = set()
    for row in value['repairs']:
        if not isinstance(row, dict) or set(row) != {'criterion_id', 'change_summary', 'files', 'evidence', 'tool_event_ids'}:
            raise ValueError('repair_item_fields')
        criterion = row['criterion_id']
        if not isinstance(criterion, str) or not criterion.strip() or criterion in seen:
            raise ValueError('repair_criterion_id')
        seen.add(criterion)
        if not isinstance(row['change_summary'], str) or not 1 <= len(row['change_summary'].strip()) <= 4000:
            raise ValueError('repair_summary')
        for key in ('files', 'evidence', 'tool_event_ids'):
            refs = row[key]
            if (not isinstance(refs, list) or len(refs) > 200 or any(not isinstance(r, str) for r in refs)
                    or len(set(refs)) != len(refs) or (key == 'evidence' and not refs)):
                raise ValueError('repair_' + key)
