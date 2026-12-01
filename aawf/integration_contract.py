"""Version 1 envelopes for a trusted local caller of the dashboard host."""


def task_request(envelope):
    if (not isinstance(envelope, dict) or set(envelope) != {'version', 'task'}
            or type(envelope['version']) is not int or envelope['version'] != 1
            or not isinstance(envelope['task'], dict)):
        raise ValueError('Expected a version 1 task envelope')
    return envelope['task']


def settled_result(snapshot):
    """Build the response from the result and acceptance records in the verified event chain."""
    if snapshot['integrity'] is not True:
        raise ValueError('Result requires an intact audit chain')
    events = snapshot['events']
    if not events or events[-1]['event_type'] not in {'TASK_COMPLETED', 'CHECKPOINT_SAVED'}:
        raise ValueError('No settled result')
    # A checkpoint may follow its result. Never select an earlier session's
    # result after a newer session started or ended with an incomplete trace.
    result_event = events[-2] if len(events) >= 2 and events[-1]['event_type'] == 'CHECKPOINT_SAVED' else events[-1]
    if result_event['event_type'] != 'TASK_COMPLETED' or result_event['payload'].get('kind') != 'result':
        raise ValueError('No settled task result')
    result = result_event['payload']['record']
    if result['task_id'] != snapshot['task_id']:
        raise ValueError('Result belongs to a different task')
    return {
        'version': 1, 'run_id': snapshot['id'], 'task_id': result['task_id'], 'status': result['status'],
        'output': result['answer_or_artifact'], 'verified': result['verified'],
        'reviews': result['verification_summary'], 'evidence': result['evidence'],
        'host_acceptance': [dict(event_id=e['event_id'], record=e['payload']['record'])
                            for e in events if e['event_type'] == 'HOST_ACCEPTANCE_RECORDED'],
        'usage': result['cost'], 'elapsed_seconds': result['elapsed_time'],
        'agents_used': result['agents_used'], 'open_questions': result['open_questions'],
        'result_event_id': result_event['event_id'],
    }
