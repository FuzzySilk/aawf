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


def disposition_brief(prior, notes):
    return ('Write a decision memo of at most 220 words for the release manager. Include adopted '
            'release gates in the memo itself. Then append a separate section starting on a line '
            'with exactly "## Suggestion decisions". Account for every distinct worker suggestion, '
            'including ones from initial notes. Group duplicates and credit the workers. Mark each '
            'Adopted, Rejected (give the reason), or Still open. Choose the dispositions yourself. '
            'Prior position: '+prior+'\nWorker notes: '+canonical(notes))


def saved_brief(directory, source):
    design = json.loads((directory/'design.json').read_text(encoding='utf-8'))
    if design['packet'] != source or design['goal'] != GOAL:
        raise ValueError('Saved release case differs from this packet')
    with closing(Store.readonly(directory/'swarm.sqlite')) as store:
        events = store.events()
        if not store.verify_integrity():
            raise ValueError('Invalid saved swarm trace')
        task, = {e['task_id'] for e in events}
        agents = store.records(task, 'agent')
        lead, = [a['id'] for a in agents if a['role']=='lead']
        names = {a['id']:a['display_name'] for a in agents if a['role']=='worker'}
        read, = [e for e in events if e['event_type']=='ARTIFACTS_READ' and e['agent_id']==lead]
        rows = [store.get(task,'artifact',key) for key in read['payload']['artifact_ids']]
        prior = next(e['payload']['record']['content'] for e in events
                     if e['event_type']=='ARTIFACT_CREATED' and e['agent_id']==lead)
        return disposition_brief(prior, [(names[r['author']],r['content']) for r in rows])


class Protocol:
    def __init__(self, source, writer, review=None, dispositions=False, replay=None):
        self.source, self.writer, self.review = source, writer, review
        self.initial = {}
        self.posted = set()
        self.ready = asyncio.Event()
        self.inputs = {}
        self.calls = 0
        self.synthesized = False
        self.dispositions = dispositions
        self.replay = replay

    def brief(self, ctx):
        a = ctx['agent']
        actor, step = a['id'], a['step']
        if self.replay is not None:
            return self.replay if step == 0 else None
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
            if self.dispositions:
                names = {agent['id']: agent['display_name'] for agent in ctx['agents']}
                notes = [(names[r['author']], r['content']) for r in ctx['last_result']['artifacts']]
                return disposition_brief(self.initial[actor], notes)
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
                        Decision('publish_artifact',dict(type='finding', title='Control',content=(
                            'Offline memo\n## Suggestion decisions\nAdopted: offline control'
                            if self.dispositions and step and a['role']=='lead' else 'Offline fixture'))))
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


async def arm(directory, name, source, writer, swarm=False, review=None, dispositions=False, replay=None):
    mode = 'fixed' if swarm else 'single'
    org = OrganizationV3(population='fixed',workers=3,worker_slots=3,verifier_slots=0,
                         max_active_solvers=4,verification='disabled') if swarm else None
    task = Task(GOAL, fixed_subtasks=LENSES if swarm else (), organization=org,
                features=Features(mode=mode,verification=False),require_verification=False,
                budget=Budget(max_agents=4 if swarm else 1,max_external_cost=.15 if review is not None or replay else .85,
                              max_wall_time=360,max_tokens=400000,max_output_tokens=2400,max_action_retries=0))
    protocol = Protocol(source,writer,review,dispositions,replay)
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
    design = dict(packet=source, rubric=RUBRIC, goal=GOAL, suggestion_dispositions=args.dispositions)
    (args.output/'design.json').write_text(json.dumps(design,indent=2),encoding='utf-8')
    writer = Writer(**openai_settings(args)) if args.live else None
    if args.replay_from:
        memo = await arm(args.output,'lead-replay',source,writer,replay=saved_brief(args.replay_from,source))
        (args.output/'report.md').write_text(memo,encoding='utf-8')
        return
    for name in (('swarm',) if args.dispositions else ('single','swarm')):
        memo = await arm(args.output,name,source,writer,swarm=name=='swarm',dispositions=args.dispositions)
        if args.dispositions:
            memo, separator, decisions = memo.partition('\n## Suggestion decisions')
            if not separator or not decisions.strip():
                raise ValueError('Decision appendix missing; inspect the saved lead artifact')
        await arm(args.output,name+'-review',source,writer,review=memo)
    save_report(args.output, swarm_only=args.dispositions)


def save_report(directory, swarm_only=False):
    method = ('The three workers and lead received the original packet and host observations. '
              'The lead recorded its decisions on worker suggestions in a separate appendix. '
              'The fresh reviewer received only the release memo.' if swarm_only else
              'Both authors received the same fictional case and executed host observations. '
              'Each final memo was scored in a fresh model context using the same rubric, without the arm label.')
    lines = ['# Friday CSV release decision', '', GOAL, '', method, '',
             'The host scheduled one exchange of worker notes.', '']
    for name, title in [('single', 'Single agent'), ('swarm', 'Three-worker swarm')]:
        if swarm_only and name == 'single':
            continue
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
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--dispositions',action='store_true',help='Run the swarm only; append worker suggestion decisions and score the memo separately.')
    mode.add_argument('--replay-from',type=Path,help='Run just the disposition lead on an audited saved swarm handoff.')
    parser.set_defaults(model='gpt-5.4',reasoning_effort='medium',input_price=2.5,output_price=15,env_file=None,request_timeout=90)
    asyncio.run(main(parser.parse_args()))
