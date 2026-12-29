"""Narrow, opt-in challenges to lead-generated unittest expectations."""
import ast
import json
import re

from .providers import Decision
from .store import canonical


def _literal(value):
    return (type(value) is int or value is None or
            isinstance(value, list) and all(type(x) is int for x in value))


def correct_expectations(source, failures, ruling, requirements):
    """Only replace integer, integer-list or None expectations. Never splice model text."""
    if not isinstance(ruling, list) or not 1 <= len(ruling) <= 20:
        raise ValueError('No bounded independent correction')
    targets = {}
    for cls in ast.parse(source).body:
        if not isinstance(cls, ast.ClassDef):
            continue
        for method in cls.body:
            if not isinstance(method, ast.FunctionDef) or (cls.name, method.name) not in failures:
                continue
            for stmt in method.body:
                call = getattr(stmt, 'value', None)
                if (isinstance(stmt, ast.Expr) and isinstance(call, ast.Call)
                        and isinstance(call.func, ast.Attribute) and call.func.attr == 'assertEqual'
                        and isinstance(call.func.value, ast.Name) and call.func.value.id == 'self'
                        and len(call.args) == 2 and not call.keywords
                        and not isinstance(call.args[0], (ast.Constant, ast.List))):
                    targets.setdefault(call.lineno, []).append(call.args[1])
    lines = source.encode().splitlines(keepends=True)
    for item in ruling:
        if not isinstance(item, dict) or set(item) != {'line', 'expected', 'quote', 'reason'}:
            raise ValueError('Incomplete correction')
        line, value, quote, reason = (item[k] for k in ('line', 'expected', 'quote', 'reason'))
        if (type(line) is not int or len(targets.get(line, [])) != 1 or not _literal(value)
                or not isinstance(quote, str) or len(quote.strip()) < 10 or quote not in requirements
                or not isinstance(reason, str) or len(reason.strip()) < 10):
            raise ValueError('Unsubstantiated or ambiguous change')
        node, = targets.pop(line)
        old = ast.literal_eval(node)
        if (not _literal(old) or old == value or node.lineno != line or node.end_lineno != line
                or node.col_offset >= node.end_col_offset):
            raise ValueError('Unsupported expectation')
        row = lines[line-1]
        lines[line-1] = row[:node.col_offset] + repr(value).encode() + row[node.end_col_offset:]
    revised = b''.join(lines).decode()
    ast.parse(revised)
    return revised


def challenge(context, files, path, original, requirements, judge):
    """Trusted adapter supplies immutable lead creation bytes and an isolated metered judge."""
    result = context['last_result']
    snapshot = context['host_workflow']['source_snapshot_sha256']
    if (context['agent']['role'] != 'lead' or not re.fullmatch(r'test_\w+\.py', path)
            or files.get(path) != original or result.get('success') is not False
            or result.get('stopped_reason') or result.get('exit_code') != 1
            or result.get('snapshot_sha256') != snapshot):
        return context
    failures = re.findall(r'^FAIL: (test\w*) \(' + re.escape(path[:-3]) +
                          r'\.(\w+)\.\1\)$', result.get('stderr', ''), re.M)
    if not failures:
        return context
    cases = [(cls, method) for method, cls in failures]
    raw = yield from judge(dict(requirements=requirements, failing_cases=cases,
                               numbered_tests=list(enumerate(original.splitlines(), 1))))
    try:
        ruling = json.loads(raw)
        revised = correct_expectations(original, cases, ruling, requirements)
    except (TypeError, ValueError, SyntaxError, RecursionError):
        ruling = []
    record = canonical(dict(path=path, original=original, failed_suite=result, snapshot=snapshot,
                            corrections=ruling, failing_cases=cases))
    if len(record.encode()) > 90000:
        return (yield Decision('report_blocker', {'reason': 'Test challenge too large to audit'}))
    c = yield Decision('publish_artifact', dict(type='test_challenge', title='Independent expectation review',
                                                content=record))
    if (c['last_result'].get('error') or not c['last_result'].get('id')
            or c['host_workflow']['source_snapshot_sha256'] != snapshot):
        return (yield Decision('report_blocker', {'reason': 'Test review unavailable or stale'}))
    if not ruling:
        return dict(c, last_result=result)
    c = yield Decision('call_tool', dict(name='write_file', arguments=dict(path=path, content=revised)))
    if c['last_result'].get('error'):
        return (yield Decision('report_blocker', {'reason': 'Correction refused'}))
    files[path] = revised
    return (yield Decision('call_tool', dict(name='run_tests', arguments={})))
