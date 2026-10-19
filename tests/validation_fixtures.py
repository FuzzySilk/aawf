from aawf.validation import requirements


def inspection_checks(task_or_rows, evidence, status='passed'):
    rows = task_or_rows if isinstance(task_or_rows, list) else requirements(task_or_rows)
    return [dict(criterion_id=r['id'], status=status, method='inspection',
                 rationale='Deterministic test fixture inspection of the candidate against this requirement.',
                 evidence=evidence, tool_event_ids=[]) for r in rows]
