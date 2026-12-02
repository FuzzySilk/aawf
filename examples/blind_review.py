"""Prepare a local blinded assessment of saved programming review controls."""
import argparse
import hashlib
import json
from contextlib import closing
from pathlib import Path

from aawf.review_cases import available_review_cases
from aawf.review_evaluation import confidence_summary
from aawf.sandbox import source_snapshot
from aawf.store import Store, canonical


def packet(directory):
    known = {case.name: case for case in available_review_cases()}
    entries, answers = {}, {}
    plan = json.loads((directory / 'plan.json').read_text(encoding='utf-8'))
    for item in plan['cases']:
        case = known[item['name']]
        if case.fingerprint() != item['sha256']:
            raise ValueError('Saved fixture version differs from this checkout')
        with closing(Store.readonly(directory / case.name / 'trace.sqlite')) as store:
            if not store.verify_integrity():
                raise ValueError('Saved trace failed its integrity check')
            events = store.events()
            tasks = {event['task_id'] for event in events}
            if len(tasks) != 1:
                raise ValueError('Expected one saved task per fixture')
            task_id = tasks.pop()
            reviews = store.records(task_id, 'verification')
            files, _, digest = source_snapshot(directory / case.name / 'files')
            if files != case.files():
                raise ValueError('Saved files differ from the known candidate')
            for review in reviews:
                target = store.get(task_id, 'artifact', review['artifact_id'])
                content = target['content']
                if target['type'] != 'program' or content.get('source_snapshot_sha256') != digest or content.get('summary') != case.claim:
                    raise ValueError('Reviewer verdict belongs to a different candidate')
        document = dict(goal=case.objective, required=list(case.criteria), handoff=case.claim, files=case.files())
        key = hashlib.sha256(canonical(document).encode()).hexdigest()
        if key in entries:
            raise ValueError('Duplicate blinded candidate')
        entries[key] = dict(id=key, **document, human_verdict=None)
        review = reviews[0] if len(reviews) == 1 else {}
        answers[key] = dict(model=review.get('verdict'), confidence=review.get('confidence'),
                            expected='failed' if case.failing_criteria else 'passed')
    return [entries[key] for key in sorted(entries)], answers


def compare(entries, answers, submitted):
    if not isinstance(submitted, list) or len(entries) != len(submitted):
        raise ValueError('Return one assessment per candidate')
    expected = {row['id']: row for row in entries}
    observed, scored = [], []
    for entry in submitted:
        if not isinstance(entry, dict):
            raise ValueError('Invalid assessment')
        key, verdict = entry.get('id'), entry.get('human_verdict')
        if not isinstance(key, str) or key not in expected or verdict not in ('passed', 'failed', 'uncertain'):
            raise ValueError('Unknown or repeated candidate, or missing human verdict')
        if dict(entry, human_verdict=None) != expected.pop(key):
            raise ValueError('Blinded evidence changed after export')
        answer = answers[key]
        if verdict != 'uncertain':
            observed.append(answer['expected'] == verdict)
        label = 'inconclusive'
        if verdict != 'uncertain' and answer['model'] in ('passed', 'failed'):
            label = 'correct_approval' if answer['model'] == verdict else 'false_approval'
        scored.append(dict(classification=label, confidence=answer['confidence']))
    return dict(candidates=len(entries), human_decisions=len(observed), human_oracle_agreements=sum(observed),
                model_confidence_against_human_agreement=confidence_summary(scored))


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('review_directory', type=Path)
    modes = p.add_mutually_exclusive_group(required=True)
    modes.add_argument('--prepare', type=Path, help='Create a new blinded JSON file for a human assessor')
    modes.add_argument('--prepare-html', type=Path, help='Create an offline browser ballot that saves completed assessment JSON')
    modes.add_argument('--score', type=Path, help='Read the returned packet with passed, failed or uncertain verdicts')
    args = p.parse_args()
    rows, key = packet(args.review_directory)
    if args.prepare_html:
        from examples.review_ballot import render
        with args.prepare_html.open('x',encoding='utf-8',newline='\n') as stream:
            stream.write(render(rows))
    elif args.prepare:
        with args.prepare.open('x', encoding='utf-8') as stream:
            json.dump(rows, stream, indent=2)
    else:
        submitted = json.loads(args.score.read_text(encoding='utf-8'))
        print(json.dumps(compare(rows, key, submitted), indent=2))
