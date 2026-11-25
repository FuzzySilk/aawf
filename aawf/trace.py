"""Offline trace export. Untrusted event contents never become executable HTML."""
import json
import re
from html import escape
from pathlib import Path
from .store import Store
from .report import report_html, report_markdown
from .programming_scorecard import programming_scorecard
from .agent_timing import agent_timing
from .run_manifest import run_manifest


def export_trace(store: Store, task_id: str, output: Path):
    events = store.events(task_id)
    if not events:
        raise ValueError(f"No events for task {task_id}")
    data = {"task_id": task_id, "events": events, "agents": store.records(task_id, "agent"),
            "artifacts": store.records(task_id, "artifact"), "claims": store.records(task_id, "claim"),
            "results": store.records(task_id, "result"), "verification": store.records(task_id, "verification"),
            "integrity": store.verify_integrity()}
    data['run_manifest'] = run_manifest(data)
    data['programming_scorecard'] = programming_scorecard(data, store.path.parent / 'files', store.path.parent.name)
    data['agent_timing'] = agent_timing(events if data['integrity'] else [], data['agents'])
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(render_trace(data), encoding="utf-8")
    # Companion deliverables are regenerated from the same selected task snapshot.
    output.with_name(output.stem + "-manifest.json").write_text(
        json.dumps(data['run_manifest'], ensure_ascii=False, indent=2), encoding="utf-8")
    output.with_name(output.stem + "-report.html").write_text(report_html(data), encoding="utf-8")
    output.with_name(output.stem + "-report.md").write_text(report_markdown(data), encoding="utf-8")
    from .collaboration_report import observations
    collaboration = observations(data)
    if collaboration['worker_count'] >= 2:
        output.with_name(output.stem + '-collaboration.json').write_text(
            json.dumps(collaboration, ensure_ascii=False, indent=2), encoding='utf-8')
    from .research_report import saved_sources, sources_html, sources_markdown
    if saved_sources(data):
        output.with_name(output.stem + '-sources.html').write_text(sources_html(data), encoding='utf-8')
        output.with_name(output.stem + '-sources.md').write_text(sources_markdown(data), encoding='utf-8')
    return output


def render_trace(data):
    encoded = json.dumps({**data, "report_markdown": report_markdown(data)}, ensure_ascii=True).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    template = Path(__file__).with_name("viewer.html").read_text(encoding="utf-8")
    replacements = {"__AAWF_REPORT__": escape(report_html(data), quote=True), "__AAWF_DATA__": encoded}
    return re.sub(r"__AAWF_REPORT__|__AAWF_DATA__", lambda match: replacements[match[0]], template)
