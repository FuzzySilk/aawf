"""Bounded review loop for program adapters. All effects go through Controller.dispatch."""
import json
from pathlib import PurePosixPath

from .providers import Decision
from .store import canonical


def repair_plan(text, files, editable, issues, new_test):
    """Check the entire proposed batch before issuing the first write."""
    def unique(pairs):
        if len(dict(pairs)) != len(pairs):
            raise ValueError('Duplicate repair key')
        return dict(pairs)

    if not isinstance(text, str):
        raise ValueError('Expected a JSON repair plan')
    plan = json.loads(text, object_pairs_hook=unique)
    if not isinstance(plan, dict) or set(plan) != {'changes', 'notes'}:
        raise ValueError('Supply changes and notes')
    changes, notes = plan['changes'], plan['notes']
    if not isinstance(changes, dict) or not changes:
        raise ValueError('A rejected snapshot needs an actual change')
    allowed = set(editable).intersection(files)
    allowed = {p for p in allowed if not PurePosixPath(p).name.lower().startswith('test')}
    if new_test.casefold() not in {p.casefold() for p in files}:
        allowed.add(new_test)
    for path, content in changes.items():
        if (path not in allowed or not isinstance(content, str) or not content.strip()
                or content.strip() == 'KEEP' or content == files.get(path)
                or len(canonical({'path': path, 'content': content}).encode()) > 99000):
            raise ValueError('Invalid, protected or unchanged replacement')
    if not isinstance(notes, dict) or set(notes) != {row['criterion_id'] for row in issues}:
        raise ValueError('Explain each open review item exactly once')
    for item in notes.values():
        if (not isinstance(item, dict) or set(item) != {'summary', 'files'}
                or not isinstance(item['summary'], str) or not 1 <= len(item['summary'].strip()) <= 4000
                or not isinstance(item['files'], list) or not item['files']
                or any(not isinstance(f, str) or f not in changes for f in item['files'])
                or len(set(item['files'])) != len(item['files'])):
            raise ValueError('Link each repair to actual changes')
    if len(canonical(notes).encode()) > 40000:
        raise ValueError('Repair notes too long')
    return changes, notes


def review_program(context, *, title, summary, files, editable, propose, max_repairs=2, test_review=None):
    """Run after a passing producer suite. Yield normal AAWF decisions.

    The adapter drives this generator with the next lead context after each
    dispatch. propose is a generator returning a JSON plan via the adapter's
    metered model path. Supply only authorized lead inputs and editable paths.
    """
    if type(max_repairs) is not int or not 0 <= max_repairs <= 5:
        raise ValueError('Choose zero through five repair attempts')
    if context['agent']['role'] != 'lead':
        raise ValueError('Only the lead can integrate repairs')
    files = dict(files)
    editable = tuple(editable)
    if test_review:
        from .test_challenge import challenge
        path_test, original, requirements, judge = test_review
        if path_test in editable or files.get(path_test) != original:
            raise ValueError("Expected a separately protected generated test")
    used = 0
    pending = None
    seen = set()
    c = context

    def stop(reason):
        return Decision('report_blocker', {'reason': reason})

    def failed(ctx):
        return (ctx.get('last_result') or {}).get('error')

    while True:
        digest = c['host_workflow']['source_snapshot_sha256']
        if digest in seen:
            yield stop('This snapshot has already been reviewed')
            return
        seen.add(digest)
        c = yield Decision('publish_program', dict(title=title, summary=summary))
        if failed(c):
            yield stop(failed(c))
            return
        key = c['last_result']['id']
        if pending:
            review_id, notes = pending
            checklist = c['host_workflow']['repair_checklist']
            checks = [r['event_id'] for r in checklist['successful_producer_checks'] if r['tool'] == 'run_tests']
            if (checklist['verification_id'] != review_id or checklist['current_candidate_id'] != key
                    or not checks or not checklist['changed_files']):
                yield stop('No current tested revision for this rejection')
                return
            c = yield Decision('publish_artifact', dict(type='repair_evidence', title='Changes after review',
                content=canonical(dict(notes=notes, suite_event=checks[-1], snapshot=digest))))
            if failed(c):
                yield stop(failed(c))
                return
            evidence = c['last_result']['id']
            repairs = [dict(criterion_id=k, change_summary=v['summary'], files=v['files'],
                            evidence=[evidence], tool_event_ids=[checks[-1]]) for k, v in notes.items()]
            c = yield Decision('record_repairs', dict(artifact_id=key, verification_id=review_id, repairs=repairs))
            if failed(c):
                yield stop(failed(c))
                return
        c = yield Decision('request_verification', {'artifact_id': key})
        while True:
            if failed(c):
                yield stop(failed(c))
                return
            status = next((s for s in c['verification_status'] if s['artifact_id'] == key), None)
            if not status or status['status'] != 'pending':
                break
            c = yield Decision('wait', {'agent_ids': status['active_verifier_ids']})
        if status and status['status'] == 'passed':
            c = yield Decision('complete_program', dict(artifact_id=key, summary=summary))
            if failed(c):
                yield stop(failed(c))
            return
        workflow = c['host_workflow']
        checklist = workflow['repair_checklist']
        if (not status or status['status'] not in ('failed', 'unresolved')
                or checklist['rejected_artifact_id'] != key or not checklist['items']
                or workflow['source_snapshot_sha256'] != digest):
            yield stop('No actionable independent report on the current snapshot')
            return
        if used >= max_repairs:
            yield stop('Automatic repair limit reached without an approved revision')
            return
        if not workflow['review_planning']['suggested_review_slots']:
            yield stop('No independent reviewer slot remains for a revision')
            return
        feedback = None
        while used < max_repairs:
            used += 1
            new_test = f'test_repair_{used}.py'
            source_before = c['host_workflow']['source_snapshot_sha256']
            raw = yield from propose(dict(attempt=used, files=dict(files), editable=list(editable),
                new_test=new_test, reports=status['reports'], issues=checklist['items'], feedback=feedback))
            try:
                changes, notes = repair_plan(raw, files, editable, checklist['items'], new_test)
            except (ValueError, RecursionError) as exc:
                feedback = 'Plan rejected before writing: ' + str(exc)[:200]
                if used < max_repairs:
                    # Dispatch a new turn before the adapter reserves another model call.
                    c = yield Decision('call_tool', dict(name='list_files', arguments={}))
                    if failed(c) or c['host_workflow']['source_snapshot_sha256'] != source_before:
                        yield stop('Workspace unavailable or changed while replanning')
                        return
                continue
            for path, content in changes.items():
                c = yield Decision('call_tool', dict(name='write_file', arguments=dict(path=path, content=content)))
                if failed(c):
                    yield stop(failed(c))
                    return
                files[path] = content
            c = yield Decision('call_tool', dict(name='run_tests', arguments={}))
            if failed(c):
                yield stop(failed(c))
                return
            if test_review and c['last_result'].get('success') is False:
                test_review = None
                c = yield from challenge(c, files, path_test, original, requirements, judge)
                if failed(c):
                    yield stop(failed(c))
                    return
            if c['last_result'].get('success') is True:
                pending = (checklist['verification_id'], notes)
                break
            feedback = c['last_result']
        else:
            yield stop('Automatic repair limit reached without an approved revision')
            return
