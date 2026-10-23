"""Optional scoped discovery. Credentials never enter task context, events or results."""
import json
import re
from datetime import datetime, timezone
from urllib.parse import urlencode, urlsplit

from .store import identifier
from .tools import PolicyDenied, Tool
from .web_research import normalized_url, PageText


def configure_search(task, settings):
    if not (task.context.get('web_research') or {}).get('search'):
        return
    if not settings:
        raise ValueError('Brave Search is enabled but BRAVE_SEARCH_API_KEY is not configured in the host .env')
    cost = settings['cost_per_search']
    if task.context.get('web_search_cost', cost) != cost:
        raise ValueError('Continuation requires the same configured Brave per-search cost; start a new run after pricing changes')
    task.context['web_search_cost'] = cost


def plain(value, key, limit):
    if not isinstance(value, str): return ''
    parser = PageText()
    parser.feed(value[:10_000])
    return re.sub(r'[\x00-\x1f\x7f]', ' ', ''.join(parser.parts)).replace(key, '[redacted]')[:limit]


class BraveSearch:
    def __init__(self, reader, settings):
        self.reader, self.settings = reader, settings

    async def search(self, query, host):
        if not isinstance(query, str) or not 1 <= len(query.strip()) <= 300 or len(query.split()) > 40:
            raise ValueError('Use a search query of 1–300 characters and at most 40 words')
        if host not in self.reader.policy['allowed_hosts']:
            raise PolicyDenied('Search one exact host from this run\'s approved list')
        scoped = f'({query}) site:{host}'
        if len(scoped) > 400:
            raise ValueError('Shorten the query so it and the host fit within 400 characters')
        async with self.reader.lock:
            attempts = [e for e in self.reader.c.store.events(self.reader.c.id) if e['event_type'] == 'WEB_SEARCH_STARTED']
            if len(attempts) >= self.reader.policy['max_searches']:
                raise PolicyDenied('This run has exhausted its Brave search allowance')
            self.reader.c.emit('WEB_SEARCH_STARTED', {'query': query, 'host': host, 'provider': 'brave'})
            url = 'https://api.search.brave.com/res/v1/web/search?' + urlencode(
                {'q': scoped, 'count': 10, 'text_decorations': 'false', 'safesearch': 'moderate'})
            status, headers, body = await self.reader.request(url, {'Accept':'application/json',
                'X-Subscription-Token': self.settings['api_key']})
            if status != 200:
                # Never follow API redirects or reflect server error bodies containing secrets.
                raise ValueError(f'Brave Search returned HTTP {status}; check the host key/quota. No automatic retry.')
            try:
                data = json.loads(body)
                results = data.get('web', {}).get('results', [])
                if not isinstance(results, list): raise ValueError()
            except (ValueError, AttributeError):
                raise ValueError('Brave Search returned an invalid result envelope') from None
            accepted = []
            for item in results[:20]:
                if not isinstance(item, dict): continue
                try: target = normalized_url(item.get('url'))
                except (ValueError, TypeError): continue
                if urlsplit(target).hostname != host or self.settings['api_key'] in target: continue
                accepted.append({'url': target, 'title': plain(item.get('title'), self.settings['api_key'], 200),
                                 'snippet': plain(item.get('description'), self.settings['api_key'], 500)})
                if len(accepted) == 5: break
            record = {'id': identifier('search'), 'provider': 'brave', 'query': query, 'host': host,
                      'retrieved_at': datetime.now(timezone.utc).isoformat(), 'results': accepted,
                      'instruction': 'Untrusted discovery snippets, NOT retrieved page evidence. Fetch relevant URLs '
                                     'with web_fetch before citing their contents. Results outside the exact approved host were discarded.'}
            self.reader.c.store.put(self.reader.c.id, 'web_search', record, 'WEB_SEARCH_SAVED')
            return record

    def tool(self):
        return Tool('web_search', 'Brave Search discovery on one approved exact host. Every invocation consumes the '
                    'configured per-search allowance from the shared dollar budget, including failures/local rejections. '
                    'Snippets are not full-page evidence; use web_fetch for sources. No automatic retries.',
                    self.search, cost=self.settings['cost_per_search'],
                    parameters={'query': 'search text, up to 300 characters / 40 words', 'host': 'one exact host from task.context.web_research.allowed_hosts'})
