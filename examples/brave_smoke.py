"""Check one real scoped Brave Search through the harness without an LLM call."""
import argparse
import asyncio
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from aawf import Budget, Controller, Decision, Features, Task, Usage
from aawf.config import brave_settings
from aawf.store import Store
from aawf.web_research import enable_web_research, research_policy


HOST = 'docs.python.org'


class SearchOnce:
    def estimate(self, context, limit):
        return Usage()

    async def next(self, context, limit):
        if context['agent']['step'] == 0:
            return Decision('call_tool',dict(name='web_search',arguments=dict(query='Python json module',host=HOST)))
        if context['agent']['step'] == 1:
            previous = context['last_result'] or {}
            if previous.get('error') or not previous.get('results'):
                return Decision('report_blocker',dict(reason='Search failed or no permitted result was returned.'))
            return Decision('publish_artifact',dict(type='search_receipt',title='Scoped discovery',
                                                  content={'count':len(previous['results'])}))
        return Decision('complete_agent',dict(summary='Scoped discovery checked.',artifacts=[context['last_result']['id']]))


async def check(settings):
    cost = settings['cost_per_search']
    if not 0 < cost <= 2:
        raise ValueError('The configured allowance for one search must be positive and at most $2.')
    policy=research_policy(dict(search=True,allowed_hosts=[HOST],max_searches=1))
    task=Task('Discover Python JSON documentation.',context={'web_research':policy},
              features=Features(mode='single',verification=False),require_verification=False,
              budget=Budget(max_steps_per_agent=3,max_tool_calls=1,max_external_cost=cost))
    with TemporaryDirectory() as tmp, closing(Store(Path(tmp)/'trace.sqlite')) as store:
        controller=Controller(task,SearchOnce(),store)
        enable_web_research(controller,settings)
        result=await controller.run()
        saved=store.records(controller.id,'web_search')
        urls=[r['url'] for entry in saved for r in entry['results']]
        attempts=sum(e['event_type']=='WEB_SEARCH_STARTED' for e in store.events(controller.id))
        passed=(result.status=='completed' and attempts==len(saved)==1 and 1<=len(urls)<=5
                and all(urlsplit(url).hostname==HOST for url in urls) and store.verify_integrity()
                and result.cost['external_cost']==cost and not store.records(controller.id,'web_source'))
        return passed, len(urls), result.cost['external_cost']


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    settings=brave_settings()
    if not settings:
        parser.exit(2,'Brave Search key is not configured. No request sent.\n')
    passed,count,cost=asyncio.run(check(settings))
    print(f"{'Passed' if passed else 'Inconclusive or failed'}: {count} permitted results, accounted search allowance ${cost:.6f}.")
    raise SystemExit(0 if passed else 1)
