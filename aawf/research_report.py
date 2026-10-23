"""Readable, inert exports of host-recorded web evidence."""
import re
from html import escape


def saved_sources(data):
    return [e['payload']['record'] for e in data.get('events', []) if e['event_type'] == 'WEB_SOURCE_SAVED']


def sources_markdown(data):
    out = ['# AAWF — Saved web sources', '',
           'Untrusted extracted page text, not agent conclusions. Line numbers match web_read/web_find. '
           'Snapshots reflect their retrieval time and may omit content rendered only by scripts.', '']
    for source in saved_sources(data):
        out += [f"## {source['id']}", '', f"URL: {source['url']}", '',
                f"Retrieved: {source['retrieved_at']}", '', f"Extracted-text SHA-256: {source['content_sha256']}", '']
        body = '\n'.join(f'{i}: {line}' for i, line in enumerate(source['lines'], 1))
        fence = '`' * max(3, 1 + max((len(m[0]) for m in re.finditer(r'`+', body)), default=0))
        out += [fence + 'text', body, fence, '']
    if not saved_sources(data): out += ['No web sources were saved.']
    return '\n'.join(out) + '\n'


def sources_html(data):
    return ('<!doctype html><meta charset="utf-8"><title>AAWF saved web sources</title>'
            '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'; base-uri \'none\'; form-action \'none\'">'
            '<style>body{font:15px system-ui;max-width:1100px;margin:40px auto;padding:20px}pre{white-space:pre-wrap;overflow-wrap:anywhere}</style>'
            '<pre>' + escape(sources_markdown(data)) + '</pre>')
