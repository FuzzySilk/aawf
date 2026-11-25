"""Opt-in provenance checks for final deliverables after bounded recovery."""
from .diagnostics import CompletionDenied


def validate(value):
    if value is not None and (not isinstance(value, dict) or set(value) != {'version'}
                              or type(value['version']) is not int or value['version'] != 1):
        raise ValueError('recovery_finalization requires exactly {"version": 1}')
    return value


def requirements(controller):
    if validate(controller.task.context.get('recovery_finalization')) is None:
        return None
    if not controller.lead_recovery.config:
        raise ValueError('Recovery finalization requires bounded lead recovery')
    results = [a for a in controller.lead_recovery.records() if a['type'] == 'recovery_result']
    return {'version': 1, 'required_closure_ids': [a['id'] for a in results],
            'instruction': 'After a follow-up closes, publish a separate final deliverable retaining every '
                'recovery result through evidence references. Request independent review of that new exact '
                'artifact. A follow-up draft or its earlier review cannot serve as this final. '
                'Ordinary reuse without a follow-up does not require a duplicate artifact.'}


def require(controller, agent, artifact_ids):
    if agent.id != controller.root_id:
        return
    policy = requirements(controller)
    if policy is None or not policy['required_closure_ids']:
        return
    artifacts = controller.store.records(controller.id, 'artifact')
    by_id = {a['id']: a for a in artifacts}
    positions = {e['payload']['record']['id']: i for i, e in enumerate(controller.store.events(controller.id))
                 if e['event_type'] == 'ARTIFACT_CREATED'}
    required = set(policy['required_closure_ids'])
    latest = max(positions[r] for r in required)
    for ref in artifact_ids:
        artifact = by_id[ref]
        seen, pending = set(), [ref]
        while pending:
            item = pending.pop()
            if item not in seen:
                seen.add(item); pending.extend(by_id[item]['evidence'])
        if artifact['author'] != controller.root_id or positions[ref] <= latest or not required.issubset(seen):
            raise CompletionDenied('recovery_finalization_required',
                'Publish a separate lead final after the closed follow-up, citing its recovery_result '
                'and all required evidence; then review that exact new artifact. Earlier drafts and '
                'reviews do not satisfy finalization.', required_closure_ids=sorted(required), artifact_id=ref)
