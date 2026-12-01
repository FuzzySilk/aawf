"""Operator guidance derived from the current run snapshot."""


def replan_note(snapshot):
    """A draft the operator can edit. Continuation notes reach the full team."""
    if not snapshot['can_resume'] or snapshot['integrity'] is not True:
        return ''
    names = {a['id']:a.get('display_name') or a['id'] for a in snapshot['agents']}
    lines = []
    for a in snapshot['agents']:
        if a.get('status') not in ('blocked','budget_exhausted','paused'):
            continue
        parent = names.get(a.get('parent_id'))
        if not parent:
            continue
        who = names[a['id']]
        if a.get('role')=='verifier':
            lines.append(f'{who}: inspect the current candidate independently and record a verdict against the original criteria.')
        else:
            lines.append(f'{parent}: check what {who} already delivered and whether its remaining assignment still needs work. '
                         f'Give {who} one bounded follow-up or record why the branch can stop.')
    if snapshot.get('events') and snapshot['events'][-1]['payload'].get('record',{}).get('reconciled_write'):
        lines.insert(0,'Use the recovered file observation and settled usage. Inspect the saved bytes before making another change.')
    if not lines:
        lines.append('Lead: identify the unmet criterion and choose one next step using the saved artifacts and remaining budget.')
    return '\n'.join(lines)[:4000]


def guidance(snapshot):
    state = snapshot['state']
    if state not in {'paused', 'blocked', 'failed', 'interrupted', 'cancelled', 'budget_exhausted'}:
        return ''
    if snapshot['integrity'] is False:
        return 'The audit chain failed verification. Preserve the run for inspection.'
    if state == 'interrupted':
        if snapshot['metrics']['requests_in_flight']:
            rows = [f"{r['display_name']} ({r['reserved_tokens']} tokens, ${r['reserved_cost']:.5f} reserved)"
                    for r in snapshot.get('pending_requests', [])]
            detail = ', '.join(rows) or 'A model request'
            return f'{detail}: no recorded outcome. Check the reservation and provider usage before retrying.'
        return 'Inspect the last recorded action and its workspace evidence before starting new work.'
    if not snapshot['can_resume']:
        return 'Inspect the final events and saved artifacts. This run has no available continuation.'
    agents = {agent['id']: agent for agent in snapshot['agents']}
    for agent in reversed(list(agents.values())):
        if agent.get('status') not in {'blocked', 'budget_exhausted'}:
            continue
        name = agent.get('display_name') or agent['id']
        parent = agents.get(agent.get('parent_id'), {})
        owner = parent.get('display_name') or parent.get('id')
        reason = (agent.get('summary') or 'See the last agent event.')[:400]
        if agent['status'] == 'budget_exhausted':
            return f'{name} reached a limit. {reason} Review cumulative limits before continuing this run.'
        action = f'Give {owner} a continuation note to resolve or reassign that work.' if owner else 'Supply the missing input or a revised approach in the continuation note.'
        return f'{name} reported a blocker. {reason} {action}'
    return 'Continue this run to reuse its files, agents and remaining budget. You can add a note for the lead.'
