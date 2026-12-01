"""Reconstruct host-visible agent activity from one task's ordered audit events."""
from collections import Counter
from datetime import datetime
from html import escape

from .identity import agent_names


STARTS = {'AGENT_STARTED': 'scheduled', 'AGENT_SPAWNED': 'scheduled', 'AGENT_RESUMED': 'scheduled',
          'MODEL_REQUESTED': 'model', 'TOOL_CALLED': 'tool', 'WAIT_STARTED': 'peer',
          'SOLVER_SLOT_WAIT': 'slot', 'MODEL_BUDGET_WAIT': 'budget'}
ENDS = {'AGENT_RUNNING': 'scheduled', 'MODEL_COMPLETED': 'model', 'MODEL_FAILED': 'model', 'TOOL_COMPLETED': 'tool',
        'TOOL_FAILED': 'tool', 'WAIT_RESUMED': 'peer', 'MODEL_BUDGET_READY': 'budget'}
LABELS = {'scheduled': 'Scheduled to run', 'model': 'Model call', 'tool': 'Tool execution', 'peer': 'Waiting for agents',
          'slot': 'Waiting for a solver slot', 'budget': 'Waiting for budget settlement'}
WORK = {'model', 'tool'}
STOPS = {'AGENT_COMPLETED', 'AGENT_PAUSED', 'AGENT_FAILED', 'AGENT_CANCELLED', 'AGENT_BLOCKED',
         'AGENT_STALLED', 'BUDGET_EXHAUSTED'}


def concurrency(rows, workers):
    # Group equal timestamps. Adjacent intervals sharing an endpoint never overlap.
    changes = {}
    for row in rows:
        if row['kind'] not in WORK or row['outcome'] == 'end unrecorded' or row['end'] <= row['start']:
            continue
        for when, delta in ((row['start'], 1), (row['end'], -1)):
            change = changes.setdefault(when, [0, 0])
            change[0] += delta
            if row['agent_id'] in workers:
                change[1] += delta
    active = worker_count = peak = worker_peak = 0
    previous = overlap = worker_overlap = 0.
    for when, (total_delta, worker_delta) in sorted(changes.items()):
        if active >= 2:
            overlap += when - previous
        if worker_count >= 2:
            worker_overlap += when - previous
        active += total_delta
        worker_count += worker_delta
        peak = max(peak, active)
        worker_peak = max(worker_peak, worker_count)
        previous = when
    return dict(peak=peak, worker_peak=worker_peak, overlap=overlap, worker_overlap=worker_overlap)


class AgentTiming:
    """Accumulate recorded intervals. Rendering an open interval never closes it."""
    def __init__(self, names):
        self.names = names
        self.rows = []
        self.opened = {}
        self.peer_waits = {}
        self.origin = None
        self.offset = self.elapsed = 0.
        self.segment = 0

    def finish(self, actor, end, outcome):
        self.opened.pop(actor).update(end=end, outcome=outcome)

    def observe(self, event):
        kind = event['event_type']
        if (kind not in STARTS and kind not in ENDS and kind not in STOPS and
                kind not in ('TASK_STARTED', 'TASK_RESUMED', 'TASK_COMPLETED', 'SOLVER_SLOT_ACQUIRED',
                             'MODEL_BUDGET_BLOCKED', 'CHECKPOINT_SAVED')):
            return
        try:
            timestamp = datetime.fromisoformat(event['timestamp'].replace('Z', '+00:00'))
        except (AttributeError, KeyError, ValueError):
            return
        if timestamp.tzinfo is None:
            return
        if kind in ('TASK_STARTED', 'TASK_RESUMED'):
            for actor in list(self.opened):
                self.finish(actor, self.elapsed, 'end unrecorded')
            self.origin, self.offset = timestamp, self.elapsed
            self.peer_waits.clear()
            self.segment += 1
            return
        if self.origin is None:
            return
        self.elapsed = max(self.elapsed, self.offset + (timestamp - self.origin).total_seconds())
        actor = event.get('agent_id')
        p = event.get('payload', {})
        if kind in ('TASK_COMPLETED', 'CHECKPOINT_SAVED'):
            for other in list(self.opened):
                self.finish(other, self.elapsed, 'end unrecorded')
            self.origin = None
        elif actor in self.names:
            old = self.opened.get(actor)
            if kind in STARTS:
                if old:
                    # A peer/budget wake may immediately enter the solver queue.
                    self.finish(actor, self.elapsed, 'next activity observed' if old['kind'] not in WORK else 'end unrecorded')
                detail = ''
                if kind == 'TOOL_CALLED':
                    detail = p.get('tool', '')
                elif kind == 'WAIT_STARTED':
                    detail = ', '.join(self.names.get(target, target) for target in p.get('agent_ids', []))
                row = dict(agent_id=actor, name=self.names[actor], kind=STARTS[kind], detail=detail,
                           segment=self.segment, start=self.elapsed)
                self.rows.append(row)
                self.opened[actor] = row
                if kind == 'WAIT_STARTED':
                    self.peer_waits[actor] = row
            elif old:
                if ENDS.get(kind) == old['kind']:
                    outcome = 'failed' if kind in ('MODEL_FAILED', 'TOOL_FAILED') else 'finished'
                    self.finish(actor, self.elapsed, outcome)
                elif kind == 'SOLVER_SLOT_ACQUIRED' and old['kind'] in ('slot', 'budget', 'peer'):
                    self.finish(actor, self.elapsed, 'solver slot acquired')
                elif kind in STOPS or (kind == 'MODEL_BUDGET_BLOCKED' and old['kind'] == 'budget'):
                    self.finish(actor, self.elapsed, 'end unrecorded')
            # WAIT_RESUMED follows reacquiring a solver slot. Its reason belongs
            # to the peer interval, even if a separate slot wait intervened.
            if kind == 'WAIT_RESUMED' and actor in self.peer_waits:
                self.peer_waits.pop(actor)['outcome'] = p.get('wake_reason', 'resumed').replace('_', ' ')
            elif kind in STOPS:
                self.peer_waits.pop(actor, None)

    def snapshot(self, agents, now=None):
        live = self.origin is not None and now is not None
        elapsed = max(self.elapsed, self.offset + (now - self.origin).total_seconds()) if live else self.elapsed
        rows, current = [], {}
        for saved in self.rows:
            row = saved.copy()
            if 'end' not in row:
                row.update(end=elapsed, outcome='in progress' if live else 'end unrecorded')
                if live:
                    current[row['agent_id']] = row
            rows.append(row)
        workers = {a['id'] for a in agents if a['role'] == 'worker'}
        return dict(rows=rows, current=current, seconds=elapsed, segments=self.segment,
                    roles=dict(Counter(a['role'] for a in agents)), **concurrency(rows, workers))


def agent_timing(events, agents, now=None):
    timing = AgentTiming(agent_names(agents))
    for event in events:
        timing.observe(event)
    return timing.snapshot(agents, now)


def timing_markdown(timing):
    if not timing or not timing['rows']:
        return []
    roles = ', '.join(f"{count} {role}" for role, count in timing['roles'].items())
    lines = ['## Agent timing', f"Lifetime agents by role — {roles}.",
             f"At least two agents had model calls or tools in flight together for **{timing['overlap']:.2f} s** "
             f"(peak {timing['peak']}). Worker-to-worker overlap was **{timing['worker_overlap']:.2f} s** "
             f"(peak {timing['worker_peak']} workers).",
             'Times are seconds of recorded run time across sessions, excluding time between runs and continuations. '
             'Waits and intervals missing an end event are excluded from overlap. Gaps are unclassified.',
             '| Session | Start (s) | End (s) | Agent | Activity | Outcome |',
             '| ---: | ---: | ---: | --- | --- | --- |']
    for row in timing['rows']:
        activity = LABELS[row['kind']] + (' · ' + row['detail'] if row['detail'] else '')
        lines.append(f"| {row['segment']} | {row['start']:.3f} | {row['end']:.3f} | {row['name']} | "
                     f"{activity} | {row['outcome']} |")
    return ['\n\n'.join(lines[:4]), '\n'.join(lines[4:])]


def timing_chart(timing):
    """Static lanes for the downloadable HTML; the adjacent table is the text equivalent."""
    lanes = {}
    kinds = set()
    scale = timing['seconds'] or 1
    for row in timing['rows']:
        kind = row['kind']
        kinds.add(kind)
        left = 100 * row['start'] / scale
        width = 100 * (row['end'] - row['start']) / scale
        label = ' · '.join(filter(None, [LABELS[kind], row['detail'], row['outcome']]))
        stripe = ' incomplete' if row['outcome'] == 'end unrecorded' else ''
        lanes.setdefault(row['agent_id'], (row['name'], []))[1].append(
            f'<i class="bar {kind}{stripe}" style="left:{left:.5f}%;width:{width:.5f}%" title="{escape(label)}"></i>')
    legend = ' '.join(f'<span><i class="{kind}"></i>{label}</span>' for kind, label in LABELS.items() if kind in kinds)
    tracks = ''.join(f'<div class="lane"><b>{escape(name)}</b><div class="track">{"".join(bars)}</div></div>'
                     for name, bars in lanes.values())
    return (f'<figure class="timing"><figcaption>Agent activity from 0 to {timing["seconds"]:.1f} seconds of run time'
            f'</figcaption><div class="legend">{legend}</div>{tracks}</figure>')
