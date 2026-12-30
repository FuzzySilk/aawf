import argparse
import asyncio
import importlib
import json
import re
import sys
from dataclasses import asdict, replace
from pathlib import Path

from .benchmarks import ScriptedProvider, builtin_cases, load_cases
from .config import openai_settings, brave_settings
from .brave_search import configure_search
from .evaluation import make_task, run_evaluations
from .models import Budget, Features, Task
from .providers import OpenAIProvider, REASONING_EFFORTS
from .runtime import Controller
from .role_models import ROLES, RoleProvider, model_routes
from .smoke import smoke_controller
from .store import Store
from .tools import FileWorkspace, Registry, PolicyDenied
from .trace import export_trace
from .sandbox import DockerPython, sandbox_status, enable_program_workflow, validate_required_files
from .project_inputs import read_selected, preview as preview_project, seed_project, changes_zip, ProjectInputError
from .dependencies import PROFILES, prepare_profile
from .web_research import research_policy, enable_web_research
from .research import configure_research


def provider_factory(args):
    if args.provider == "scripted":
        return ScriptedProvider
    if args.provider == "openai":
        settings = openai_settings(args)
        return lambda: OpenAIProvider(**settings)
    if args.provider == "ollama":
        from .ollama import OllamaProvider
        if not getattr(args, 'model', None):
            raise ValueError('Select an installed local Ollama model with --model.')
        if any(getattr(args, key, None) is not None for key in ('input_price','output_price','reasoning_effort')):
            raise ValueError('Ollama uses local inference without OpenAI prices or reasoning settings.')
        return lambda: OllamaProvider(args.model, 90 if getattr(args, 'request_timeout', None) is None else args.request_timeout)
    module, separator, attribute = args.provider.partition(":")
    if not separator:
        raise ValueError("Provider must be openai, ollama, scripted, or a trusted module:factory")
    # Host-selected plugins are executable trusted Python, never model-selected.
    return getattr(importlib.import_module(module), attribute)


def add_provider(parser, default):
    parser.add_argument("--provider", default=default, help="openai, ollama, scripted, or trusted module:factory")
    add_openai_options(parser)


def add_openai_options(parser, *, reasoning_effort=None, request_timeout=None):
    parser.add_argument("--model")
    parser.add_argument("--input-price", type=float, help="USD per million input tokens")
    parser.add_argument("--output-price", type=float, help="USD per million output tokens")
    parser.add_argument("--env-file", type=Path, help="Settings file (default: .env in the current directory)")
    parser.add_argument("--reasoning-effort", choices=REASONING_EFFORTS, default=reasoning_effort,
                        help=f"Reasoning effort supported by the selected model. Default: {reasoning_effort or 'configured effort or model default'}")
    parser.add_argument('--request-timeout', type=float, default=request_timeout,
                        help=f"Socket timeout in seconds (0 < value <= 300). Default: {request_timeout or 'configured timeout or 30'}")


def add_budget(parser):
    parser.add_argument("--max-agents", type=int, default=5)
    parser.add_argument("--max-tokens", type=int, default=200_000)
    parser.add_argument("--max-cost", type=float, default=5)
    parser.add_argument("--timeout", type=float, default=120)
    parser.add_argument("--max-steps", type=int, default=60, help="Model turns per agent")
    parser.add_argument("--max-output-tokens", type=int, default=2048)
    parser.add_argument("--max-action-retries", type=int, default=2, help="Malformed-response retries (0..5); each consumes budget and an agent step")


def budget_from(args):
    return Budget(max_agents=args.max_agents, max_tokens=args.max_tokens, max_external_cost=args.max_cost,
                  max_wall_time=args.timeout, max_steps_per_agent=args.max_steps, max_output_tokens=args.max_output_tokens,
                  max_action_retries=args.max_action_retries)


def run_task(args):
    from .presets import expand_request, validate_artifact_only, preset_record
    from .organization import Organization
    if args.single and args.preset not in (None, 'solo'):
        raise ValueError('--single conflicts with the chosen preset')
    if (args.project_dir is not None or args.project_file) and (not args.python_sandbox or args.project_dir is None):
        raise ProjectInputError('--project-dir and --project-file require --python-sandbox.')
    team = {key: value for key, value in {
        'delegation': getattr(args, 'delegation', None), 'review': getattr(args, 'review_policy', None),
        'worker_slots': getattr(args, 'worker_slots', None), 'approaches': args.approach or None, 'max_active_solvers': args.solver_limit,
        'verifier_slots': args.verifier_slots, 'final_review_slots': args.final_review_slots,
        'investigation_outcomes': True if args.investigation_outcomes else None,
        'work_ledger': True if args.work_ledger else None,
        'lead_recovery': True if args.lead_recovery else None,
        'simple_recovery': True if getattr(args, 'simple_recovery', False) else None,
        'strategy': args.strategy, 'communication': args.communication}.items()
        if value is not None}
    request = {'preset': args.preset, 'team': team, 'fixed_subtasks': args.worker}
    if args.single: request['mode'] = 'single'
    request = expand_request(request)
    if args.worker and not args.preset:
        raise ValueError('--worker requires a coordinated_team or controlled_experiment preset')
    mode = request.get('mode', 'adaptive')
    required_files = validate_required_files(args.required_file)
    if (required_files or args.worker_files) and not args.python_sandbox:
        raise ValueError('--required-file and --worker-files require --python-sandbox')
    if args.python_profile != 'stdlib' and not args.python_sandbox:
        raise ValueError('--python-profile requires --python-sandbox')
    web = research_policy({'seed_urls': args.web_url, 'allowed_hosts': args.web_host,
                           'max_requests': args.web_requests, 'search': args.web_search,
                           'max_searches': args.web_searches}) if args.web_url or args.web_host or args.web_search else None
    context = {'python_sandbox': args.python_sandbox, 'required_files': required_files,
               'python_profile': args.python_profile, 'web_research': web}
    routes = {}
    for role, model, input_price, output_price in getattr(args, 'role_model', []):
        if role in routes:
            raise ValueError('Duplicate role model selection')
        routes[role] = {'model': model, 'input_price': float(input_price), 'output_price': float(output_price)}
    for role, effort in getattr(args, 'role_effort', []):
        if role not in routes or 'reasoning_effort' in routes[role]:
            raise ValueError('--role-effort requires one matching --role-model')
        routes[role]['reasoning_effort'] = effort
    if routes:
        context['role_models'] = model_routes(routes)
    adapters = {}
    for role, adapter in getattr(args, 'role_provider', []):
        if role not in ROLES or role in adapters or role in routes or not re.fullmatch(r'[\w.]+:[\w]+', adapter):
            raise ValueError('Choose one trusted module:factory or one model for each known role')
        adapters[role] = adapter
    if adapters:
        context['role_providers'] = adapters
    reserve = getattr(args, 'completion_reserve_percent', 0)
    if not 0 <= reserve < 100:
        raise ValueError('Completion reserve must be from 0 to 99 percent')
    if reserve and request.get('mode') != 'single' and not args.single:
        context['completion_reserve_percent'] = reserve
    if args.artifact_only: context['artifact_only'] = True
    if getattr(args,'spawn_adviser',None):
        from .spawn_advice import validate
        if args.spawn_adviser.stat().st_size>4096:
            raise ValueError('Spawn adviser file exceeds 4 KiB')
        context['spawn_adviser']=validate(json.loads(args.spawn_adviser.read_text(encoding='utf-8')))
    private_paths = getattr(args, 'private_source_file', [])
    if private_paths:
        if (args.artifact_only or args.python_sandbox or web or args.project_dir or args.approve_file_changes
                or args.research_question):
            raise ValueError('Choose dedicated private sources without shared program, approval or web workflows')
        files = read_selected(Path.cwd(), private_paths)
        from .private_sources import validate_private_sources
        context['private_source_files'] = validate_private_sources(files)
    if getattr(args, 'private_tests', False) and not private_paths:
        raise ValueError('--private-tests requires --private-source-file')
    if getattr(args, 'approve_file_changes', False):
        if args.artifact_only or (not args.preview and not sys.stdin.isatty()):
            raise ValueError('--approve-file-changes requires file tools and an interactive terminal')
        context['operator_file_approval'] = True
    if args.preset: context['execution_preset'] = preset_record(request)
    configure_research(context, args.research_question, args.research_requirement)
    from .acceptance_profiles import contract as acceptance_contract
    selected = acceptance_contract(args.acceptance_profile, args.python_sandbox)
    if selected: context['host_acceptance'] = selected
    if args.worker_files:
        if mode != 'fixed': raise ValueError('--worker-files requires a fixed team')
        groups = [validate_required_files(json.loads(value)) for value in args.worker_files]
        validate_required_files([path for group in groups for path in group])
        context['fixed_file_assignments'] = groups
    validate_artifact_only(context)
    org = Organization.from_dict(request['organization']) if request.get('organization') else None
    if private_paths and (not org or org.version < 3):
        raise ValueError('Private sources require an explicit communication policy')
    if org and org.version >= 3 and org.communication != 'direct_peer' and not (args.artifact_only or private_paths):
        raise ValueError('Restricted communication requires --artifact-only or --private-source-file')
    review_briefs = set(args.review_brief)
    briefs = []
    for number, brief_text in args.worker_brief:
        worker = int(number)
        briefs.append({'worker': worker, 'text': brief_text, 'share_with_verifiers': worker in review_briefs})
    if review_briefs - {b['worker'] for b in briefs}:
        raise ValueError('--review-brief needs a corresponding --worker-brief for that worker')
    task = Task(args.objective, tuple(args.acceptance), budget=budget_from(args), context=context, worker_briefs=briefs,
                features=Features(mode=mode, verification=org.verification != 'disabled' if org else mode != 'single'),
                require_verification=org.verification == 'required' if org else mode != 'single',
                fixed_subtasks=tuple(request.get('fixed_subtasks', ())), organization=org)
    if args.worker_files and len(args.worker_files) != org.workers:
        raise ValueError('Provide one --worker-files JSON list per worker')
    return task


async def execute(args):
    if args.command == 'organization-check':
        from .organization import Organization, describe
        organization = Organization.from_dict(json.loads(args.file.read_text(encoding='utf-8')))
        description = describe(organization)
        print(json.dumps(description, indent=2))
        return 0 if description['runtime_dimensions_supported'] else 1
    if args.command == 'sandbox-prepare':
        print('Preparing the host-approved package image; setup may use the network. No model calls.')
        state = await prepare_profile(args.profile)
        print(state['message'])
        return 0
    if args.command == 'lessons':
        from .lessons import execute as lessons
        print(json.dumps(lessons(args), indent=2))
        return 0
    if args.command == 'project-apply':
        from .apply_change import review_change
        print(json.dumps(review_change(args.bundle, args.directory, args.file, args.confirm), indent=2))
        return 0
    if args.command == 'project-fetch':
        from .repo_inputs import fetch_selected
        print(json.dumps(fetch_selected(args.repository, args.commit, args.file, args.output), indent=2))
        return 0
    if args.command == 'project-preview':
        print(json.dumps(preview_project(read_selected(args.directory, args.file)), indent=2))
        return 0
    if args.command == 'changes':
        directory = Path(args.directory).absolute()
        for item in (directory, *directory.parents, directory / 'trace.sqlite'):
            FileWorkspace._reject_link(item)
        if not (directory / 'trace.sqlite').is_file():
            raise ProjectInputError('Choose an existing saved run directory.')
        store = Store.readonly(directory / 'trace.sqlite')
        try:
            events = store.events()
            task_id = args.task or next((e['task_id'] for e in reversed(events) if e['event_type'] == 'TASK_STARTED'), None)
            task_events = [e for e in events if e['task_id'] == task_id]
            if not task_events or task_events[-1]['event_type'] not in {'CHECKPOINT_SAVED', 'TASK_COMPLETED'}:
                raise ProjectInputError('Export only a settled saved run; pause it or wait for completion first.')
            data = changes_zip(store, task_id, directory / 'files')
            destination = FileWorkspace(args.output.absolute().parent).path(args.output.name)
            with destination.open('xb') as stream:
                stream.write(data)
            print(destination)
        finally:
            store.close()
        return 0
    if args.command in {'eval-reviews','eval-research-reviews'}:
        if args.command == 'eval-research-reviews':
            from .research_evaluation import build_plan, run_research_evaluations as run_review_evaluations
        else:
            from .review_evaluation import build_plan, run_review_evaluations
        options = dict(case_names=args.case, budget=budget_from(args), total_cost=args.total_cost)
        plan = build_plan(**options)
        if args.plan:
            print(json.dumps(plan, indent=2))
            return 0
        if not args.check_fixtures and args.provider == 'scripted':
            raise ValueError('Live review controls require a live/custom provider')
        if args.command == 'eval-reviews': options['check_only']=args.check_fixtures
        report = await run_review_evaluations(args.output,
            None if args.check_fixtures else provider_factory(args), **options)
        print(f"Review report: {(args.output / 'report.html').resolve()}")
        return 0 if report['status'] == 'fixtures_valid' or (report['status'] == 'finished' and all(
            r['classification'] in {'correct_approval', 'correct_rejection'} for r in report['rows'])) else 1
    if args.command == 'eval-programs':
        from .program_evaluation import build_plan, run_program_evaluations
        options = dict(case_names=args.case, modes=args.mode, repetitions=args.repetitions,
                       budget=budget_from(args), total_cost=args.total_cost)
        plan = build_plan(**options)
        if args.plan:
            print(json.dumps(plan, indent=2))
            return 0
        if args.provider == 'scripted':
            raise ValueError('eval-programs requires a live/custom provider; scripted fixtures use eval')
        report = await run_program_evaluations(args.output, provider_factory(args), **options)
        print(f"Comparison report: {(args.output / 'report.html').resolve()}")
        return 0 if report['status'] == 'finished' and all(r['automated_success'] for r in report['rows']) else 1
    if args.command == "sandbox-check":
        state = sandbox_status(args.profile)
        print(state["message"])
        return 0 if state["ready"] else 1
    if args.command == "smoke":
        limits = budget_from(args)
        provider = provider_factory(args)()
        if args.check_only:
            print(f"Configuration OK. Model: {provider.model}. API key: configured (hidden).")
            print(f"Reasoning effort: {provider.reasoning_effort or 'model default'}. Action retries: {limits.max_action_retries}. Model compatibility is checked by the API on live requests.")
            print(f"No API request sent. Smoke limits: {limits.max_steps_per_agent} turns, ${limits.max_external_cost:.2f}, {limits.max_wall_time:g}s.")
            return 0
        args.output.mkdir(parents=True, exist_ok=True)
        store = Store(args.output / "trace.sqlite")
        try:
            controller = smoke_controller(provider, store, limits)
            print(f"Running live smoke test with {provider.model} (up to {limits.max_steps_per_agent} turns; ${limits.max_external_cost:.2f} budget).", flush=True)
            result = await controller.run()
            (args.output / "result.json").write_text(json.dumps(result.to_dict(), indent=2), encoding="utf-8")
            export_trace(store, result.task_id, args.output / "trace.html")
            passed = result.status == "completed"
            print(f"Smoke test {'PASSED' if passed else 'FAILED'}: {result.answer_or_artifact['summary']}")
            print(f"Tokens: {result.cost['total_tokens']}; accounted cost: ${result.cost['external_cost']:.6f}; uncertain calls: {result.cost['uncertain_calls']}.")
            if result.cost["uncertain_calls"]:
                print("Accounting includes reserved tokens/cost for requests with unknown usage; these are not confirmed billed amounts.")
            print(f"Results: {args.output.resolve()}")
            if passed:
                print("Tool invocation, artifact creation, and host-checked completion passed. Independent multi-agent verification was not tested.")
            else:
                print("See result.json and trace.html for the failure. Check model access, API billing, and configured limits.")
            return 0 if passed else 1
        finally:
            store.close()
    if args.command == "eval":
        report = await run_evaluations(args.output, cases=load_cases(args.manifest) if args.manifest else None,
                                       provider_factory=provider_factory(args), repetitions=args.repetitions,
                                       ablations=args.ablations, scaling=args.scaling, budget=budget_from(args), provider_label=args.provider)
        rows = report["rows"]
        print(json.dumps({"runs": len(rows), "passed": sum(r["quality"] == 1 for r in rows), "output": str(args.output.resolve()), "provider": args.provider}, indent=2))
        return 0 if all(r["quality"] == 1 for r in rows) else 1
    if args.command == "trace":
        if not args.database.is_file():
            raise ValueError("Trace database does not exist")
        store = Store(args.database)
        try:
            task_id = args.task or next((e["task_id"] for e in reversed(store.events()) if e["event_type"] == "TASK_STARTED"), None)
            if not task_id:
                raise ValueError("No tasks in database")
            export_trace(store, task_id, args.output)
            print(args.output.resolve())
        finally:
            store.close()
        return 0
    input_files = None
    search_settings = None
    selected_task = run_task(args) if args.command == 'run' else None
    if args.command == 'run' and args.preview:
        view = asdict(selected_task)
        if args.private_source_file:
            view['context']['private_source_files'] = sorted(view['context']['private_source_files'])
        print(json.dumps({'task': view, 'tools': 'private text files and Docker unittest' if args.private_tests else
              'private text files' if args.private_source_file else 'none' if args.artifact_only else
              'file tools plus explicitly enabled Python/web tools',
              'note': 'Configuration preview only; no model calls, keys, Docker checks or output files. Execution readiness is checked when starting.'}, indent=2))
        return 0
    if args.command == 'run' and args.python_profile != 'stdlib' and not args.python_sandbox:
        raise ValueError('--python-profile requires --python-sandbox')
    if args.command == 'run' and (args.project_dir is not None or args.project_file):
        if not args.python_sandbox or args.project_dir is None:
            raise ProjectInputError('--project-dir and --project-file require --python-sandbox.')
        source_root, output_root = args.project_dir.absolute().resolve(), args.output.absolute().resolve()
        if output_root == source_root or output_root.is_relative_to(source_root):
            raise ProjectInputError('Use a run output directory outside the original project.')
        for item in (args.output.absolute(), *args.output.absolute().parents):
            FileWorkspace._reject_link(item)
        if args.output.exists() and any(args.output.iterdir()):
            raise ProjectInputError('Project import requires a new run output directory.')
        input_files = read_selected(args.project_dir, args.project_file)
    args.output.mkdir(parents=True, exist_ok=True)
    store = Store(args.output / "trace.sqlite")
    try:
        if args.command == "demo":
            case = next(c for c in builtin_cases() if c.name == args.case)
            features = Features(mode=args.mode, verification=args.mode != "single", peer_messaging=args.mode != "fixed")
            task = make_task(case, features, budget_from(args))
            provider = ScriptedProvider()
            tools = Registry(case.tools())
        else:
            if args.provider == "scripted":
                raise ValueError("The scripted provider only runs fixtures; use demo, eval, or choose a live/custom provider")
            task = selected_task
            search_settings = brave_settings(args.env_file) if args.web_search else None
            configure_search(task, search_settings)
            provider = provider_factory(args)()
            overrides = {}
            for role, spec in task.context.get('role_models', {}).items():
                route_args = argparse.Namespace(**{**vars(args), **spec})
                settings = {**openai_settings(route_args), **spec}
                overrides[role] = OpenAIProvider(**settings)
            for role, adapter in task.context.get('role_providers', {}).items():
                overrides[role] = provider_factory(argparse.Namespace(provider=adapter))()
            if overrides:
                provider = RoleProvider(provider, overrides)
            workspace = FileWorkspace(args.output / "files")
            capabilities = [] if task.context.get('artifact_only') or args.private_source_file else workspace.tools()
            if args.private_tests:
                state = sandbox_status()
                if not state['ready']:
                    raise ValueError(state['message'])
                task.context['private_test_environment'] = state['execution_environment']
            if args.python_sandbox:
                state = sandbox_status(args.python_profile)
                if not state["ready"]:
                    raise ValueError(state["message"])
                task.context['execution_environment'] = state['execution_environment']
                capabilities += DockerPython(workspace, state["image_id"], state['execution_environment']).tools()
            tools = Registry(capabilities)
        controller = Controller(task, provider, store, tools)
        if task.context.get('operator_file_approval'):
            from .operator_approval import TerminalApproval
            controller.approval = TerminalApproval(workspace)
        enable_web_research(controller, search_settings)
        if input_files is not None:
            seed_project(controller, workspace, input_files)
        if args.command == "run" and args.python_sandbox:
            enable_program_workflow(controller, workspace)
        result = await controller.run()
        (args.output / "result.json").write_text(json.dumps(result.to_dict(), indent=2), encoding="utf-8")
        export_trace(store, result.task_id, args.output / "trace.html")
        print(json.dumps(result.to_dict(), indent=2))
        print(f"\nTrace: {(args.output / 'trace.html').resolve()}")
        return 0 if result.status == "completed" else 1
    finally:
        store.close()


def dashboard_main():
    """Installed dashboard shortcut with the same flags as the GUI subcommand."""
    return main(['gui', *sys.argv[1:]])


def mcp_main():
    return main(['mcp', *sys.argv[1:]])


def service_main():
    return main(['serve', *sys.argv[1:]])


def main(argv=None):
    parser = argparse.ArgumentParser(prog="aawf", description="Bounded, observable adaptive agent collaboration")
    sub = parser.add_subparsers(dest="command", required=True)
    organization = sub.add_parser('organization-check', help='Validate versioned team settings and show unsupported dimensions; no API calls')
    organization.add_argument('file', type=Path, help='Organization JSON declaration')
    check = sub.add_parser("sandbox-check", help="Check the local Docker Python sandbox without running generated code")
    check.add_argument('--profile', choices=PROFILES, default='stdlib')
    prepare = sub.add_parser('sandbox-prepare', help='Prepare a host-approved package image; uses network, no API credits')
    prepare.add_argument('--profile', choices=PROFILES[1:], required=True)
    callbacks = sub.add_parser('callbacks', help='Configure local callbacks or show delivery counts')
    callbacks.add_argument('--service-dir', type=Path, default=Path('data/service'))
    callbacks.add_argument('--init', action='store_true', help='Create a private signing key and callback settings')
    callbacks.add_argument('--port', type=int, help='Receiver port for --init (default 8770)')
    teams = sub.add_parser('teams', help='Check and list reusable roles and team layouts without API calls')
    teams.add_argument('--service-dir', type=Path, default=Path('data/service'))
    teams.add_argument('--init', action='store_true', help='Create starter teams.json without replacing a library')
    mcp = sub.add_parser('mcp', help='Expose scoped AAWF tools to an MCP client over stdio')
    mcp.add_argument('--service-dir', type=Path, default=Path('data/service'))
    mode = mcp.add_mutually_exclusive_group()
    mode.add_argument('--allow-live', action='store_true', help='Enable live submissions and controls for a live grant')
    mode.add_argument('--read-only', action='store_true', help='Expose only monitoring and retrieval tools')
    from .service import add_arguments
    add_arguments(sub.add_parser('serve', help='Run the headless local SDK service'))
    gui = sub.add_parser("gui", help="Open the local goal-entry and live agent dashboard")
    gui.add_argument("--port", type=int, default=8765)
    gui.add_argument("--runs-dir", type=Path, default=Path("runs"))
    gui.add_argument("--env-file", type=Path)
    gui.add_argument("--no-browser", action="store_true", help="Print the local URL without opening a browser")
    demo = sub.add_parser("demo", help="Run a credential-free scripted fixture")
    demo.add_argument("--case", choices=[c.name for c in builtin_cases()], default="parallel_research")
    demo.add_argument("--mode", choices=["single", "fixed", "adaptive"], default="adaptive")
    demo.add_argument("--output", type=Path, default=Path("runs/demo"))
    add_budget(demo)
    run = sub.add_parser("run", help="Execute an objective using a live or host-installed provider")
    run.add_argument("objective")
    run.add_argument("--acceptance", action="append", default=[])
    run.add_argument("--single", action="store_true", help="Single-agent baseline; independent verification disabled")
    from .presets import NAMES
    run.add_argument('--delegation', choices=('disabled', 'adaptive', 'fixed'), help='Flexible harness worker policy')
    run.add_argument('--review-policy', choices=('disabled', 'optional', 'required'), help='Flexible harness independent review policy')
    run.add_argument('--worker-slots', type=int, help='Lifetime worker capacity for the flexible harness')
    run.add_argument('--preset', choices=NAMES, help='Explicit team strategy; omitted preserves legacy adaptive behavior')
    run.add_argument('--worker', action='append', default=[], help='Decomposed worker assignment, repeat once per worker')
    run.add_argument('--worker-brief', nargs=2, metavar=('N', 'TEXT'), action='append', default=[],
                     help='Give numbered worker N an initial brief in a fixed Python team (first worker is 1)')
    run.add_argument('--review-brief', metavar='N', type=int, action='append', default=[],
                     help='Also give independent verifiers the original brief assigned to worker N')
    run.add_argument('--approach', action='append', default=[], help='Full-problem exploration approach, repeat once per worker; default two approaches')
    run.add_argument('--solver-limit', type=int, help='Maximum active lead/worker turns for a team preset (default 2)')
    run.add_argument('--verifier-slots', type=int, help='Lifetime verifier pool for a team preset (default 2)')
    run.add_argument('--final-review-slots', type=int, help='Opt into V5: reserve this many verifier slots for completed exploration synthesis')
    run.add_argument('--investigation-outcomes', action='store_true', help='Opt into V6: account for varied worker outcomes; requires an exploration preset and --artifact-only; reserves one final review slot by default')
    run.add_argument('--work-ledger', action='store_true', help='Opt into V7 host progress cards, including V6 investigation outcomes; requires exploration and --artifact-only')
    run.add_argument('--lead-recovery', action='store_true', help='Opt into V8 lead decisions and bounded lead follow-ups, including progress cards; requires exploration and --artifact-only')
    run.add_argument('--simple-recovery', action='store_true', help='Opt into V9 typed recovery and repeated-action pause; automatic candidate checks require a host contract; requires exploration and --artifact-only')
    run.add_argument('--strategy', choices=['decomposition', 'independent_attempts', 'collaborative_exploration'], help='Controlled experiment strategy')
    run.add_argument('--communication', choices=['isolated', 'coordinator_mediated', 'direct_peer'], help='Controlled experiment communication policy')
    run.add_argument('--artifact-only', action='store_true', help='Use published artifacts without file, Python or web tools')
    run.add_argument('--private-source-file', action='append', default=[], metavar='PATH',
                     help='Seed one relative source or document into every agent private workspace (repeatable)')
    run.add_argument('--private-tests', action='store_true', help='Enable isolated Docker unittest on each private workspace')
    run.add_argument('--spawn-adviser',type=Path,help='Load a learned utility estimate for spawn decisions (advisory only)')
    run.add_argument('--worker-files', action='append', default=[], help='JSON list of writable paths, repeated for each worker in Python build mode')
    run.add_argument('--preview', action='store_true', help='Print resolved settings without credentials, model calls or creating a run')
    run.add_argument('--role-model', nargs=4, action='append', default=[], metavar=('ROLE','MODEL','INPUT_PRICE','OUTPUT_PRICE'),
                     help='OpenAI route with USD prices per million tokens; repeat for other roles')
    run.add_argument('--role-effort', nargs=2, action='append', default=[], metavar=('ROLE','EFFORT'))
    run.add_argument('--role-provider', nargs=2, action='append', default=[], metavar=('ROLE','MODULE:FACTORY'),
                     help='Trusted host Python provider for this role (CLI only)')
    run.add_argument("--python-sandbox", action="store_true", help="Build a Python program with saved source, README and executed unittest checks in local Docker")
    run.add_argument('--web-url', action='append', default=[], help='Starting public HTTPS URL; enables read-only research on its exact host (repeatable)')
    run.add_argument('--web-host', action='append', default=[], help='Additional exact public host approved for research (repeatable)')
    run.add_argument('--web-requests', type=int, default=16, help='Cumulative HTTP request cap, including robots.txt, redirects and failures (1..100)')
    run.add_argument('--web-search', action='store_true', help='Enable optional Brave Search on approved hosts; requires BRAVE_SEARCH_API_KEY')
    run.add_argument('--web-searches', type=int, default=5, help='Cumulative Brave search cap (1..20); also consumes web requests and dollar budget')
    run.add_argument('--research-question', action='append', default=[], help='Required research question (repeatable); enables structured cited answers and exact review coverage, separate from Python build mode')
    run.add_argument('--research-requirement', action='append', default=[], help='Required part of a research question: QUESTION_NUMBER: text (repeatable, e.g. "1: Explain locking")')
    run.add_argument('--python-profile', choices=PROFILES, default='stdlib', help='Host-approved packages, prepared before starting a run')
    from .acceptance_profiles import PROFILES as ACCEPTANCE_PROFILES
    run.add_argument('--completion-reserve-percent', type=int, default=0,
                     help='Protect this percentage of tokens and cost for integration and review')
    run.add_argument('--acceptance-profile', choices=['none', *ACCEPTANCE_PROFILES], default='none',
                     help='Optional host-owned executable acceptance profile; requires Python build mode and the matching program contract')
    run.add_argument("--required-file", action="append", default=[], help="Required output filename in Python build mode (repeat for each file)")
    run.add_argument('--project-dir', type=Path, help='Existing project directory; only explicitly selected files are copied')
    run.add_argument('--approve-file-changes', action='store_true', help='Require a fresh terminal approval for each agent write or edit')
    run.add_argument('--project-file', action='append', default=[], help='Relative source file to import; repeat for every selected file')
    run.add_argument("--output", type=Path, default=Path("runs/live"))
    add_provider(run, "openai")
    add_budget(run)
    smoke = sub.add_parser("smoke", help="Run a small live OpenAI task with a host-checked answer")
    add_provider(smoke, "openai")
    add_budget(smoke)
    smoke.set_defaults(max_agents=1, max_tokens=50_000, max_cost=.25, timeout=90, max_steps=6)
    # This probe specifically validates the shipped OpenAI adapter.
    smoke.add_argument("--check-only", action="store_true", help="Validate configuration without sending an API request")
    smoke.add_argument("--output", type=Path, default=Path("runs/smoke"))
    evaluation = sub.add_parser("eval", help="Compare modes on paired fixtures or a benchmark manifest")
    evaluation.add_argument("--output", type=Path, default=Path("runs/eval"))
    evaluation.add_argument("--manifest", type=Path)
    evaluation.add_argument("--repetitions", type=int, default=1)
    evaluation.add_argument("--ablations", action="store_true")
    evaluation.add_argument("--scaling", action="store_true")
    add_provider(evaluation, "scripted")
    add_budget(evaluation)
    from .program_cases import program_cases
    programs = sub.add_parser('eval-programs', help='Compare live programming modes using host-owned Docker acceptance checks')
    programs.add_argument('--case', action='append', choices=[c.name for c in program_cases()])
    programs.add_argument('--mode', action='append', choices=['single', 'fixed', 'adaptive'])
    programs.add_argument('--repetitions', type=int, default=1)
    programs.add_argument('--total-cost', type=float, required=True, help='Aggregate API cap; must cover every planned per-run cap')
    programs.add_argument('--plan', action='store_true', help='Show the matrix without credentials, Docker or API requests')
    programs.add_argument('--output', type=Path, default=Path('runs/program_eval'))
    add_provider(programs, 'openai')
    add_budget(programs)
    programs.set_defaults(max_cost=1, max_tokens=1_200_000, timeout=600, max_steps=80)
    from .review_cases import available_review_cases
    reviews = sub.add_parser('eval-reviews', help='Check false approvals using fixed repair candidates and independent reviewers')
    reviews.add_argument('--case', action='append', choices=[c.name for c in available_review_cases()])
    reviews.add_argument('--total-cost', type=float, required=True, help='Aggregate cap covering all selected per-case caps')
    reviews.add_argument('--plan', action='store_true', help='Show cases and limits without credentials, Docker or API calls')
    reviews.add_argument('--check-fixtures', action='store_true', help='Validate the host oracles in Docker without API calls')
    reviews.add_argument('--output', type=Path, default=Path('runs/review_eval'))
    add_provider(reviews, 'openai')
    add_budget(reviews)
    reviews.set_defaults(max_agents=2, max_cost=.125, max_tokens=500_000, timeout=300,
                         max_steps=30, max_output_tokens=4096)
    from .research_cases import research_cases
    research_reviews = sub.add_parser('eval-research-reviews', help='Measure research citation false approvals using synthetic fixed candidates')
    research_reviews.add_argument('--case', action='append', choices=[c.name for c in research_cases()])
    research_reviews.add_argument('--total-cost', type=float, required=True, help='Aggregate cap covering all selected per-case caps')
    research_reviews.add_argument('--plan', action='store_true', help='Show cases and limits without credentials or API calls')
    research_reviews.add_argument('--output', type=Path, default=Path('runs/research_review_eval'))
    add_provider(research_reviews, 'openai')
    add_budget(research_reviews)
    research_reviews.set_defaults(max_agents=2,max_cost=.125,max_tokens=500_000,timeout=180,
                                  max_steps=16,max_output_tokens=2048,check_fixtures=False)
    trace = sub.add_parser("trace", help="Export one task as a standalone HTML trace")
    trace.add_argument("database", type=Path)
    trace.add_argument("--task")
    trace.add_argument("--output", type=Path, default=Path("runs/trace.html"))
    from .lessons import add_parser as add_lessons
    add_lessons(sub)
    apply = sub.add_parser('project-apply', help='Preview one exported change and apply its exact reviewed bytes')
    apply.add_argument('bundle', type=Path)
    apply.add_argument('directory', type=Path)
    apply.add_argument('--file', required=True)
    apply.add_argument('--confirm', help='Fingerprint from the preview')
    fetch = sub.add_parser('project-fetch', help='Fetch selected public GitHub files at an immutable commit')
    fetch.add_argument('repository')
    fetch.add_argument('--commit', required=True)
    fetch.add_argument('--file', action='append', required=True)
    fetch.add_argument('--output', type=Path, required=True)
    project = sub.add_parser('project-preview', help='Preview selected source files without API calls')
    project.add_argument('directory', type=Path)
    project.add_argument('--file', action='append', required=True)
    changes = sub.add_parser('changes', help='Export reviewable changes from an imported project run')
    changes.add_argument('directory', type=Path)
    changes.add_argument('--task', help='Task ID when selecting a specific saved task')
    changes.add_argument('--output', type=Path, required=True, help='New ZIP path; existing files are not overwritten')
    args = parser.parse_args(argv)
    try:
        if args.command == 'callbacks':
            from .callbacks import manage
            return manage(args)
        if args.command == 'teams':
            from .team_templates import manage
            return manage(args)
        if args.command == 'mcp':
            try:
                from .mcp_server import create_server
            except ImportError:
                raise ValueError('Install the MCP extra with python -m pip install ".[mcp]"') from None
            server = create_server(args.service_dir, allow_live=args.allow_live, read_only=args.read_only)
            server.run(transport='stdio')
            return 0
        if args.command == 'serve':
            from .service import execute_service
            return execute_service(args)
        if args.command == "gui":
            from .gui import serve
            if not 0 <= args.port <= 65535:
                raise ValueError("Port must be between 0 and 65535")
            return serve(args.runs_dir, args.env_file, args.port, not args.no_browser)
        if args.command == "smoke" and args.provider != "openai":
            raise ValueError("smoke requires --provider openai; use demo for scripted checks")
        return asyncio.run(execute(args))
    except KeyboardInterrupt:
        print("Interrupted", file=sys.stderr)
        return 130
    except (ValueError, OSError, ImportError, AttributeError, PolicyDenied) as exc:
        print(f"aawf: {exc}", file=sys.stderr)
        return 2
