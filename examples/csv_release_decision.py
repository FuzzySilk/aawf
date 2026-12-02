"""Matched release-decision study. Run with --live only after the offline replay."""
import argparse
import asyncio
from contextlib import closing
import json
from pathlib import Path

from aawf import Budget, Controller, Decision, Features, OrganizationV3, Task, Usage
from aawf.config import openai_settings
from aawf.store import Store, canonical
from examples.csv_release_packet import GOAL, RUBRIC, packet
from examples.partitioned_scale import Focused

LENSES = ('Trace code and test coverage', 'Investigate customer reports', 'Assess operational recovery')


class Writer(Focused):
    def _payload(self, ctx, limit):
        payload = super()._payload(ctx, limit)
        payload['instructions'] = ('Publish your answer as a single text artifact. Use type finding, '
                                   'content_format text, evidence [], objective null. Follow the brief.')
        return payload


class Protocol:
    def __init__(self, source, writer, review=None):
        self.source, self.writer, self.review = source, writer, review
        self.initial = {}
        self.posted = set()
        self.ready = asyncio.Event()
        self.inputs = {}
        self.calls = 0
        self.synthesized = False

    def brief(self, ctx):
        a = ctx['agent']
        actor, step = a['id'], a['step']
        if self.review is not None:
            if step == 0:
                return RUBRIC + '\nIndependently score the anonymous memo out of seven, giving a reason per point.\n' + self.review
            return None
        if step == 0:
            lens = a['objective'] if a['role'] == 'worker' else 'Take the overall release decision.'
            return lens + ' Give an independent provisional decision and your strongest evidence in under 100 words.'
        if a['role'] == 'worker' and step == 3:
            peers = {m['from_display_name']:m['message'] for m in ctx['recent_messages']}
            self.inputs[actor] = peers
            return ('Original position: ' + self.initial[actor] + '\nDelivered peer notes: ' + canonical(peers)
                    + '\nGive your revised recommendation. Specify exactly which new evidence or action a peer contributed, '
                      'and whether it changed your verdict. Distinguish confirmation from change. Under 150 words.')
        if a['role'] == 'lead' and (ctx['last_result'] or {}).get('artifacts') is not None:
            notes = [r['content'] for r in ctx['last_result']['artifacts']]
            return ('Draft the final decision memo in 220 words or less, ready for the release manager. '
                    'Prior position: ' + self.initial[actor] + '\nCollected findings: ' + canonical(notes))
        if a['role'] == 'lead' and step == 1 and ctx['features']['mode'] != 'fixed':
            return ('Recheck the evidence and deliver the final release-manager memo in 220 words or less. '
                    'Your provisional position: ' + self.initial[actor])
        return None

    def prompt(self, brief):
        return dict(agent=dict(role='worker'), tools=[], task=dict(objective=GOAL+'\n'+canonical(self.source)+'\n'+brief))

    def estimate(self, ctx, limit):
        brief = self.brief(ctx)
        return self.writer.estimate(self.prompt(brief), limit) if self.writer and brief else Usage()

    async def next(self, ctx, limit):
        a, last = ctx['agent'], ctx['last_result'] or {}
        actor, step = a['id'], a['step']
        brief = self.brief(ctx)
        if brief:
            self.calls += 1
            response = (await self.writer.next(self.prompt(brief), limit) if self.writer else
                        Decision('publish_artifact',dict(type='finding', title='Control',content='Offline fixture')))
            if response.action != 'publish_artifact' or not isinstance(response.arguments['content'], str):
                raise ValueError('Expected text publication')
            if step == 0:
                self.initial[actor] = response.arguments['content']
            elif a['role'] == 'lead':
                self.synthesized = True
            return response
        if self.review is None and a['role']=='worker':
            if step == 1:
                return Decision('broadcast',dict(message=self.initial[actor],category='finding'))
            if step == 2:
                self.posted.add(actor)
                if len(self.posted)==3:
                    self.ready.set()
                await asyncio.wait_for(self.ready.wait(),120)
                return Decision('query_agents',{})
        if self.review is None and a['role']=='lead' and ctx['features']['mode']=='fixed':
            workers = [w for w in ctx['agents'] if w['role']=='worker']
            active = [w['id'] for w in workers if w['status']!='completed']
            if active:
                return Decision('wait',dict(agent_ids=active))
            if not self.synthesized:
                ids = [r['id'] for r in ctx['artifact_index'] if r['author']!=actor]
                return Decision('read_artifacts',dict(artifact_ids=ids))
        return Decision('complete_agent',dict(summary='Filed the requested assessment.',artifacts=[last['id']]))


async def arm(directory, name, source, writer, swarm=False, review=None):
    mode = 'fixed' if swarm else 'single'
    org = OrganizationV3(population='fixed',workers=3,worker_slots=3,verifier_slots=0,
                         max_active_solvers=4,verification='disabled') if swarm else None
    task = Task(GOAL, fixed_subtasks=LENSES if swarm else (), organization=org,
                features=Features(mode=mode,verification=False),require_verification=False,
                budget=Budget(max_agents=4 if swarm else 1,max_external_cost=.15 if review is not None else .85,
                              max_wall_time=360,max_tokens=400000,max_output_tokens=2400,max_action_retries=0))
    protocol = Protocol(source,writer,review)
    with closing(Store(directory/(name+'.sqlite'))) as store:
        controller = Controller(task,protocol,store)
        result = await controller.run()
        rows = store.records(controller.id,'artifact')
        by_actor = {a.id: [r['content'] for r in rows if r['author']==a.id] for a in controller.agents.values()}
        summary = dict(status=result.status, audit=store.verify_integrity(), cost=result.cost, calls=protocol.calls,
                       positions={controller.agent_names()[a.id]:by_actor[a.id] for a in controller.agents.values()},
                       delivered={controller.agent_names()[k]:v for k,v in protocol.inputs.items()})
        (directory/(name+'.json')).write_text(json.dumps(summary,indent=2),encoding='utf-8')
        print(name,result.status,protocol.calls,result.cost['external_cost'],flush=True)
        if result.status!='completed' or not summary['audit'] or result.cost['uncertain_calls']:
            raise ValueError('Inspect saved run: '+name)
        if swarm and sorted(map(len,protocol.inputs.values()))!=[2,2,2]:
            raise ValueError('Peer delivery not confirmed')
        return by_actor[controller.root_id][-1]


async def main(args):
    args.output.mkdir(parents=True,exist_ok=False)
    source = packet()
    (args.output/'design.json').write_text(json.dumps(dict(packet=source,rubric=RUBRIC,goal=GOAL),indent=2),encoding='utf-8')
    writer = Writer(**openai_settings(args)) if args.live else None
    for name in ('single','swarm'):
        memo = await arm(args.output,name,source,writer,swarm=name=='swarm')
        await arm(args.output,name+'-review',source,writer,review=memo)
    save_report(args.output)


def save_report(directory):
    lines = ['# Friday CSV release decision', '', GOAL, '',
             'Both authors received the same fictional case and executed host observations. '
             'The host scheduled one exchange of worker notes. Each final memo was scored in '
             'a fresh model context using the same rubric, without the arm label.', '']
    for name, title in [('single', 'Single agent'), ('swarm', 'Three-worker swarm')]:
        def read(suffix):
            return json.loads((directory / (name + suffix + '.json')).read_text(encoding='utf-8'))
        result, review = read(''), read('-review')
        lines.extend(['## ' + title, '', result['positions']['Lead'][-1], '',
                      '### Independent assessment', '', review['positions']['Lead'][-1], ''])
        for actor, notes in result['delivered'].items():
            original, revised = result['positions'][actor]
            lines.extend(['### ' + actor, '', 'Initial position', '', original, '', 'Messages received', ''])
            lines.extend('- ' + sender + ' — ' + body for sender, body in notes.items())
            lines.extend(['', 'Position after exchange', '', revised, ''])
    (directory / 'report.md').write_text('\n'.join(lines), encoding='utf-8')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',required=True,type=Path)
    parser.add_argument('--live',action='store_true')
    parser.set_defaults(model='gpt-5.4',reasoning_effort='medium',input_price=2.5,output_price=15,env_file=None,request_timeout=90)
    asyncio.run(main(parser.parse_args()))
