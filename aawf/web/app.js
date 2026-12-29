'use strict';
const $ = id => document.getElementById(id);
const token = document.querySelector('meta[name="aawf-session"]').content;
const activeStates = new Set(['starting', 'running', 'stopping']);
let selectedRun = null, selectedAgent = null, current = null, tab = 'timeline';
let timelinePage = null, pageRequest = 0;
let liveReady = false, submitting = false, polling = false, runs = [], ticks = 0;
let renderKey = '', historyKey = '';
const pendingRequests = new Map();
let historyCursors = [''], nextHistory = null, activeRunId = null, historyRequest = 0, historyTimer;
let projectFiles = null, filesLoading = false;
let projectChanges = null, changesLoading = false;
let inputFiles = {}, inputReviewed = false, inputLoading = false, inputVersion = 0, inputError = false;
let sandboxReady = false;
let pythonProfiles = [];
let briefRows = [];
const preferenceIds = ['goal', 'acceptance', 'completion-reserve', 'max-cost', 'max-agents', 'python-sandbox', 'python-profile', 'acceptance-profile', 'required-files', 'mode', 'fixed-subtasks', 'explicit-files', 'fixed-files-json', 'timeout', 'max-tokens', 'max-output', 'max-steps', 'effort', 'retries'];
preferenceIds.push('swarm-completion', 'swarm-exchange', 'flex-delegation', 'flex-review', 'flex-workers', 'flex-channel', 'team-preset', 'solver-limit', 'verifier-slots', 'experiment-strategy', 'experiment-communication', 'team-approaches', 'artifact-only', 'reserve-final-review');
preferenceIds.push('investigation-outcomes');
preferenceIds.push('work-ledger');
preferenceIds.push('lead-recovery');
preferenceIds.push('simple-recovery');
const modelRoles = ['lead', 'worker', 'synthesizer', 'verifier'];
for (const role of modelRoles) {
  const group = document.createElement('fieldset');
  const legend = document.createElement('legend');
  legend.textContent = role[0].toUpperCase() + role.slice(1);
  group.append(legend);
  for (const [key, title] of [['model', 'Model ID'], ['input_price', 'Input price'], ['output_price', 'Output price'], ['reasoning_effort', 'Reasoning effort']]) {
    const id = 'route-' + role + '-' + key;
    const label = document.createElement('label');
    label.htmlFor = id;
    label.textContent = title;
    const input = key === 'reasoning_effort' ? $('effort').cloneNode(true) : document.createElement('input');
    input.id = id;
    if (key === 'reasoning_effort') input.options[0].textContent = 'Model default';
    if (key.endsWith('_price')) { input.type = 'number'; input.step = 'any'; input.min = '0'; }
    group.append(label, input);
    preferenceIds.push(id);
  }
  $('role-model-fields').append(group);
}

function roleModels() {
  const routes = {};
  for (const role of modelRoles) {
    const value = key => $('route-' + role + '-' + key).value.trim();
    const model = value('model');
    if (!model && !value('input_price') && !value('output_price') && !value('reasoning_effort')) continue;
    if (!model || !(Number(value('input_price')) > 0 && Number(value('output_price')) > 0)) {
      throw new Error('Set a model ID and both positive prices for the ' + role + ' override.');
    }
    routes[role] = {model, input_price: Number(value('input_price')), output_price: Number(value('output_price')),
      reasoning_effort: value('reasoning_effort') || null};
  }
  return routes;
}
function savePreferences() {
  try { localStorage.setItem('aawf-form', JSON.stringify(Object.fromEntries(preferenceIds.map(id => [id, $(id).type === 'checkbox' ? $(id).checked : $(id).value])))); } catch (_) {}
}
function capabilityNote() {
  $('capability-note').textContent = $('artifact-only').checked ? 'Artifacts only · no file, Python or web tools' : ($('python-sandbox').checked ? 'Python build mode · isolated tests' + (effectiveMode() === 'single' ? ' · no independent review' : ' + independent review') : 'File tools · cannot execute tests') +
    ($('web-urls').value.trim() || $('web-search').checked ? ' · read-only web research' : '');
  $('file-assignment-options').hidden = !$('python-sandbox').checked;
}
function effectiveMode() {
  const preset = $('team-preset').value;
  if (!preset) return $('mode').value;
  if (preset === 'flexible') return $('flex-delegation').value === 'fixed' ? 'fixed' : 'adaptive';
  return preset === 'solo' ? 'single' : 'fixed';
}
function explorationPreset() { return $('team-preset').value === 'collaborative_swarm' || ($('team-preset').value === 'controlled_experiment' && $('experiment-strategy').value !== 'decomposition'); }
function workerObjectives() { return $(explorationPreset() ? 'team-approaches' : 'fixed-subtasks').value.split('\n').map(s => s.trim()).filter(Boolean); }
function workerRow(number) {
  const row = $('worker-route').content.firstElementChild.cloneNode(true);
  row.querySelector('legend').textContent = 'Worker ' + number;
  const [provider, model, input, output, effort] = row.querySelectorAll('[data-field]');
  for (const option of $('effort').options) effort.add(option.cloneNode(true));
  effort.options[0].textContent = 'Model default';
  const scan = row.querySelector('button'), status = row.querySelector('[role=status]');
  const list = row.querySelector('select[aria-label]');
  model.parentElement.before(list);
  let revision = 0;
  function resetPrices() {
    input.value = output.value = effort.value = '';
    list.value = model.value;
  }
  model.oninput = resetPrices;
  list.onchange = () => { model.value = list.value; resetPrices(); };
  provider.onchange = () => {
    revision++;
    scan.disabled = false;
    list.hidden = true;
    list.replaceChildren();
    model.value = status.textContent = '';
    resetPrices();
    row.querySelector('div').hidden = !provider.value;
    input.closest('div').hidden = provider.value === 'ollama';
    effort.closest('label').hidden = provider.value !== 'openai';
  };
  scan.onclick = async () => {
    const version = ++revision;
    status.textContent = 'Checking available models...';
    scan.disabled = true;
    try {
      const {models} = await api('/api/models', 'POST', {provider:provider.value});
      if (version !== revision) return;
      list.replaceChildren(new Option('Select a model', ''), ...models.map(id => new Option(id, id)));
      list.hidden = !models.length;
      if (models.includes(model.value)) list.value = model.value;
      status.textContent = models.length ? models.length + ' candidates found' : 'No matching models found.';
    } catch (e) {
      if (version === revision) status.textContent = e.message;
    } finally {
      if (version === revision) scan.disabled = false;
    }
  };
  return row;
}
function syncWorkerRows() {
  const parent = $('worker-routes');
  const tasks = effectiveMode() === 'fixed' ? workerObjectives().slice(0, 32) : [];
  $('worker-hint').hidden = tasks.length > 0;
  while (parent.children.length > tasks.length) parent.lastElementChild.remove();
  tasks.forEach((task, i) => {
    if (!parent.children[i]) parent.append(workerRow(i + 1));
    parent.children[i].querySelector('p').textContent = task;
    const packet = parent.children[i].querySelector('.source-packet');
    packet.hidden = $('team-preset').value !== 'collaborative_swarm';
    if (packet.hidden) packet.querySelector('textarea').value = '';
  });
}
function workerModels() {
  const routes = {};
  Array.from($('worker-routes').children).forEach((row, i) => {
    const [provider, model, input, output, effort] = Array.from(row.querySelectorAll('[data-field]'), el => el.value.trim());
    if (!provider) return;
    if (!model || (provider !== 'ollama' && !(Number(input) > 0 && Number(output) > 0))) {
      $('worker-picker').open = true;
      throw new Error('Check model ID and paid rates for Worker ' + (i+1));
    }
    const spec = routes[i+1] = {provider, model};
    if (provider !== 'ollama') Object.assign(spec, {input_price:Number(input), output_price:Number(output)});
    if (provider === 'openai' && effort) spec.reasoning_effort = effort;
  });
  return routes;
}
$('key-provider').onchange = () => { $('provider-secret').value = $('key-status').textContent = ''; };
$('save-provider-key').onclick = async () => {
  const button = $('save-provider-key'), provider = $('key-provider').value;
  const key = $('provider-secret').value.trim();
  $('provider-secret').value = '';
  button.disabled = $('key-provider').disabled = true;
  try {
    await api('/api/provider-key', 'POST', {provider, key});
    $('key-status').textContent = 'Key saved. Scan models to check access.';
    if (provider === 'openai') await config();
  } catch (e) { $('key-status').textContent = e.message; }
  finally { button.disabled = $('key-provider').disabled = false; }
};
function syncTeam() {
  syncWorkerRows();
  const preset = $('team-preset').value, exploration = explorationPreset();
  $('exchange-options').hidden = preset !== 'collaborative_swarm';
  $('completion-options').hidden = $('exchange-options').hidden || $('swarm-exchange').value !== 'autonomous';
  $('swarm-completion').disabled = $('completion-options').hidden ||
    ($('python-sandbox').checked && $('explicit-files').checked) ||
    ['investigation-outcomes', 'work-ledger', 'lead-recovery', 'simple-recovery'].some(id => $(id).checked);
  if ($('swarm-completion').disabled && !$('completion-options').hidden) $('swarm-completion').value = 'strict';
  $('mode').disabled = !!preset;
  $('mode').hidden = !!preset;
  $('mode-label').hidden = !!preset;
  $('team-options').hidden = !preset || preset === 'solo';
  $('experiment-options').hidden = preset !== 'controlled_experiment';
  $('approach-options').hidden = !exploration;
  $('final-review-option').hidden = !exploration;
  $('reserve-final-review').disabled = !exploration;
  for (const id of ['solver-limit', 'verifier-slots']) $(id).disabled = !preset || preset === 'solo';
  $('fixed-team-fields').hidden = effectiveMode() !== 'fixed';
  $('worker-brief-options').hidden = exploration || !workerObjectives().length;
  for (const id of ['subtasks-label', 'fixed-subtasks', 'fixed-count-note']) $(id).hidden = exploration;
  const flexible = preset === 'flexible';
  $('subtasks-label').textContent = flexible ? 'Worker assignments or approaches · one per line' : 'Worker assignments · one per line';
  $('flex-options').hidden = !flexible;
  $('flex-workers').disabled = !flexible || $('flex-delegation').value !== 'adaptive';
  if (flexible) $('verifier-slots').disabled = $('flex-review').value === 'disabled';
  const workers = flexible && $('flex-delegation').value === 'adaptive' ? Number($('flex-workers').value) : effectiveMode() === 'fixed' ? workerObjectives().length : 0;
  const reviewers = preset === 'solo' || (flexible && $('flex-review').value === 'disabled') ? 0 : Number($('verifier-slots').value);
  const descriptions = {
    flexible: 'Delegation and independent review use separate policies.',
    solo: 'One solver. Independent verification is disabled explicitly.',
    coordinated_team: 'Workers have separate assignments and use lead relays. Shared files are not isolated. Strict independent final review.',
    collaborative_swarm: 'Workers explore the full goal and can exchange findings directly. Strict independent final review.',
    controlled_experiment: 'One run under the selected conditions, not an automatic comparison. Independent attempts require isolated communication. Restricted communication requires artifacts only.'
  };
  const needed = preset === 'solo' ? 1 : 1 + workers + reviewers;
  $('team-note').textContent = preset ? descriptions[preset] + ` Requires ${needed} lifetime slots (${workers} workers, ${reviewers} verifiers, one lead). Current allowance: ${$('max-agents').value}. Budget stays unchanged.` +
    (exploration && ($('reserve-final-review').checked || $('investigation-outcomes').checked || $('work-ledger').checked || $('lead-recovery').checked || $('simple-recovery').checked) ? ' One of those verifier slots is protected until all workers meet the completion policy and the lead combines their results.' : '') :
    'Preserves the existing execution mode below. Choose a preset to configure a team explicitly.';
  if (effectiveMode() !== 'single' && !(flexible && $('flex-review').value === 'disabled')) {
    const available = Math.max(0, Number($('max-agents').value) - 1 - workers);
    const attempts = preset ? Math.min(reviewers, available) : available;
    $('team-note').textContent += ` With the current assignments, up to ${attempts} fresh reviews fit: ${Math.min(1, attempts)} first review and ${Math.max(0, attempts - 1)} rechecks. Each early review uses one attempt.`;
    if (attempts < 2) $('team-note').textContent += ` To allow a first review and a recheck, plan at least ${workers + 3} total slots${preset ? ' and two verifier slots' : ''}.`;
  }
  const reserve = Number($('completion-reserve').value);
  $('completion-reserve').disabled = effectiveMode() === 'single';
  if (!$('completion-reserve').disabled && reserve > 0 && reserve < 100) {
    const cost = Number($('max-cost').value);
    const pool = cost * (100 - reserve) / 100;
    $('team-note').textContent += ` Workers together may spend up to $${pool.toFixed(3)}. $${(cost - pool).toFixed(3)} is protected from worker spending. The same percentage applies to tokens.` +
      (workers ? ` An equal starting share is $${(pool / workers).toFixed(3)} per worker.` : '');
  }
}
function syncFileAssignments() {
  syncWorkerBriefs();
  let saved = [];
  try { saved = JSON.parse($('fixed-files-json').value); } catch (_) {}
  if (!Array.isArray(saved)) saved = [];
  const rows = workerObjectives().map(objective => {
    const index = saved.findIndex(r => r?.objective === objective);
    const previous = index < 0 ? null : saved.splice(index, 1)[0];
    return {objective, files: typeof previous?.files === 'string' ? previous.files : ''};
  });
  $('fixed-files-json').value = JSON.stringify(rows);
  $('worker-file-inputs').replaceChildren();
  $('worker-file-inputs').hidden = !$('explicit-files').checked;
  rows.forEach((row, index) => {
    const box = el('div', undefined, 'worker-file-assignment');
    const label = el('label', `Worker ${index + 1} · writable files`); label.htmlFor = 'worker-files-' + index;
    const input = el('textarea'); input.id = label.htmlFor; input.rows = 3;
    input.value = typeof row.files === 'string' ? row.files : ''; input.placeholder = 'module.py\ntest_module.py';
    input.addEventListener('input', () => {
      rows[index].files = input.value; $('fixed-files-json').value = JSON.stringify(rows); savePreferences();
    });
    box.append(label, el('p', row.objective, 'field-note'), input); $('worker-file-inputs').append(box);
  });
}
function syncWorkerBriefs() {
  const objectives = $('fixed-subtasks').value.split('\n').map(s => s.trim()).filter(Boolean);
  if (objectives.length === briefRows.length && objectives.every((value, i) => value === briefRows[i].objective)) return;
  briefRows = objectives.map((objective, i) => briefRows[i]?.objective === objective
    ? briefRows[i] : {objective, text: '', review: false});
  const panel = $('worker-brief-inputs');
  panel.replaceChildren();
  briefRows.forEach((row, i) => {
    const box = el('div', undefined, 'worker-file-assignment');
    const input = el('textarea');
    input.id = 'worker-brief-' + (i + 1); input.rows = 3; input.maxLength = 8000; input.value = row.text;
    const label = el('label', `Worker ${i + 1} · ${row.objective}`); label.htmlFor = input.id;
    const review = el('input'); review.type = 'checkbox'; review.checked = row.review;
    const share = el('label', undefined, 'sandbox-toggle');
    share.append(review, document.createTextNode(' Give independent verifiers a copy'));
    input.addEventListener('input', () => { row.text = input.value; });
    review.addEventListener('change', () => { row.review = review.checked; });
    box.append(label, input, share); panel.append(box);
  });
}
try {
  const saved = JSON.parse(localStorage.getItem('aawf-form') || '{}');
  for (const id of preferenceIds) if (id in saved) {
    if ($(id).type === 'checkbox') $(id).checked = saved[id] === true;
    else if (typeof saved[id] === 'string') $(id).value = saved[id];
  }
} catch (_) {}
capabilityNote();
syncTeam();
syncFileAssignments();
const welcome = $('content-panel').cloneNode(true);
const labels = {
  DASHBOARD_RUN_CREATED: 'Run created in dashboard',
  TASK_RESUMED: 'Continuing saved work', CHECKPOINT_SAVED: 'Continuation checkpoint saved',
  TASK_PAUSE_REQUESTED: 'Pause requested', AGENT_PAUSED: 'Agent paused',
  TASK_STARTED: 'Task started', AGENT_STARTED: 'Lead created', AGENT_SPAWNED: 'Agent joined',
  AGENT_RUNNING: 'Agent started work', MODEL_REQUESTED: 'Requesting next action',
  MODEL_BUDGET_WAIT: 'Waiting for in-flight budget to settle',
  MODEL_COMPLETED: 'Action received', MODEL_FAILED: 'Model response rejected or interrupted',
  MODEL_RECOVERY_SCHEDULED: 'Recovery scheduled', ACTION_REQUESTED: 'Executing action',
  ACTION_REJECTED: 'Action needs correction', POLICY_BLOCKED: 'Guardrail blocked an action',
  ARTIFACT_CREATED: 'Artifact published', MESSAGE_SENT: 'Message sent', MESSAGES_DELIVERED: 'Messages delivered',
  TOOL_CALLED: 'Tool called', TOOL_COMPLETED: 'Tool returned', VERIFICATION_STARTED: 'Independent review started',
  VERIFICATION_PASSED: 'Independent review passed', VERIFICATION_FAILED: 'Review found an issue',
  AGENT_COMPLETED: 'Agent finished', AGENT_CANCELLED: 'Agent stopped', AGENT_FAILED: 'Agent failed',
  AGENT_BLOCKED: 'Agent reported a blocker', TASK_COMPLETED: 'Run finished', TASK_STOP_REQUESTED: 'Stop requested',
  AGENT_STALLED: 'Repeated actions stopped to preserve budget', PROGRESS_UPDATED: 'Work progress recorded',
  FILES_ASSIGNED: 'Writable files assigned', FILE_CLAIMED: 'File claimed by an agent',
  FILES_HANDED_OFF: 'Files returned to parent', FILE_HANDOFF_RECORDED: 'Completed work handed off',
  SPAWN_DECISION: 'Delegation evaluated', DUPLICATE_PREVENTED: 'Existing work reused',
  BUDGET_EXHAUSTED: 'Budget boundary reached', BROADCAST_NO_RECIPIENTS: 'Broadcast had no recipients'
};
Object.assign(labels, {EXPLORATION_ASSIGNED: 'Exploration approach assigned', EXPLORATION_ATTEMPT_COMPLETED: 'Exploration result submitted',
  WAIT_STARTED: 'Waiting for peer progress', WAIT_RESUMED: 'Resuming after peer progress', WAIT_CYCLE_PREVENTED: 'Circular wait prevented',
  SOLVER_SLOT_WAIT: 'Waiting for solver capacity', NOTIFICATION_SUPPRESSED: 'Notification withheld by communication policy'});
function el(tag, value, className) {
  const node = document.createElement(tag);
  if (value !== undefined) node.textContent = value;
  if (className) node.className = className;
  return node;
}
const human = value => String(value || '').replaceAll('_', ' ');
const money = value => '$' + Number(value || 0).toFixed(4);
function clock(value) {
  const seconds = Math.floor(value || 0);
  return String(Math.floor(seconds / 60)).padStart(2, '0') + ':' + String(seconds % 60).padStart(2, '0');
}
function status(value) { return el('span', human(value), 'status-pill ' + (value || '')); }
function error(message) { $('form-error').hidden = !message; $('form-error').textContent = message || ''; }
function connection(ok) {
  $('connection-dot').classList.toggle('offline', !ok);
  $('connection-label').textContent = ok ? 'Connected to your computer' : 'Connection lost · retrying';
}
async function api(path, method = 'GET', body) {
  const response = await fetch(path, {method, headers: {'X-AAWF-Token': token, ...(body === undefined ? {} : {'Content-Type': 'application/json'})},
    body: body === undefined ? undefined : JSON.stringify(body), cache: 'no-store'});
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || 'Request failed');
  return data;
}
function controls() {
  const active = activeRunId || (current && activeStates.has(current.state));
  const profile = pythonProfiles.find(p => p.id === $('python-profile').value);
  $('python-profile').disabled = !$('python-sandbox').checked;
  $('acceptance-profile').disabled = !$('python-sandbox').checked;
  $('profile-note').textContent = profile?.message || 'Checking approved package profiles…';
  $('start').disabled = submitting || active || !liveReady || ($('python-sandbox').checked && !profile?.ready) || inputLoading || inputError || (Object.keys(inputFiles).length > 0 && !inputReviewed);
  $('demo').disabled = submitting || active;
  $('stop').hidden = !current || !activeStates.has(current.state);
  $('stop').disabled = current?.state === 'stopping';
  $('stop').textContent = current?.state === 'stopping' ? 'Pausing…' : 'Pause run';
  $('continue').hidden = !current?.can_resume;
  $('settle').hidden = !current?.can_settle;
  $('continue').disabled = submitting || active || !liveReady;
  $('resume-submit').disabled = submitting || active || !liveReady;
  $('export').hidden = !current || activeStates.has(current.state) || !current.task_id;
  $('project-zip').hidden = !current || activeStates.has(current.state) || !current.task_id;
  $('changes-zip').hidden = !current?.task_context?.project_input || activeStates.has(current.state);
}
async function config() {
  const data = await api('/api/config');
  $('web-search').disabled = !data.brave?.ready;
  if (!data.brave?.ready) $('web-search').checked = false;
  $('brave-note').textContent = data.brave?.ready ? `Brave configured · $${data.brave.cost_per_search} allowance per search invocation, from the run budget.` : 'Optional: add BRAVE_SEARCH_API_KEY to .env, then refresh. URL reading needs no Brave key.';
  liveReady = data.live.ready;
  pythonProfiles = data.python_profiles || [];
  sandboxReady = pythonProfiles.some(p => p.ready);
  $('python-sandbox').disabled = !sandboxReady;
  if (!sandboxReady) $('python-sandbox').checked = false;
  $('sandbox-note').textContent = sandboxReady ? 'Docker is ready. Programs and tests run offline in disposable containers.' : data.sandbox.message;
  capabilityNote();
  $('model-note').textContent = liveReady ? `${data.live.model} · Uses your .env key · Live runs use API credits` : data.live.message;
  controls();
}
async function history() {
  const request = ++historyRequest;
  const goal = $('history-goal').value;
  const data = await api('/api/history?' + new URLSearchParams({goal, before: historyCursors.at(-1)}));
  if (request !== historyRequest) return;
  runs = data.runs;
  activeRunId = data.active_id;
  nextHistory = data.next;
  $('history-next').disabled = !nextHistory;
  $('history-prev').disabled = historyCursors.length === 1;
  $('history-range').textContent = runs.length ? `${data.start + 1}–${data.start + runs.length} of ${data.total}` : '0 results';
  const key = JSON.stringify(runs) + selectedRun + goal;
  if (key !== historyKey) {
    historyKey = key;
    $('history').replaceChildren();
    if (!runs.length) $('history').append(el('p', goal ? 'No goals match this search.' : 'Your saved runs will appear here.', 'quiet'));
    for (const run of runs) {
      const button = el('button', undefined, 'history-item' + (run.id === selectedRun ? ' selected' : ''));
      button.type = 'button';
      button.append(el('strong', run.objective));
      const meta = el('div', undefined, 'history-meta');
      meta.append(el('span', human(run.state), 'history-state'), el('span', '·'),
        el('span', new Date(run.created).toLocaleDateString(undefined, {month: 'short', day: 'numeric'})),
        el('span', run.kind === 'demo' ? 'scripted demo' : ''));
      button.append(meta); button.onclick = () => selectRun(run.id); $('history').append(button);
    }
  }
  controls();
}
function refreshHistoryPage() {
  $('history-next').disabled = $('history-prev').disabled = true;
  history().catch(e => error(e.message));
}
$('history-goal').oninput = () => {
  historyRequest++;
  historyCursors = [''];
  nextHistory = null;
  $('history-next').disabled = $('history-prev').disabled = true;
  clearTimeout(historyTimer);
  historyTimer = setTimeout(refreshHistoryPage, 200);
};
$('history-next').onclick = () => {
  if (nextHistory) { historyCursors.push(nextHistory); refreshHistoryPage(); }
};
$('history-prev').onclick = () => {
  if (historyCursors.length > 1) { historyCursors.pop(); refreshHistoryPage(); }
};
async function selectRun(id) {
  resetTimeline();
  selectedRun = id; selectedAgent = null; renderKey = ''; current = null;
  $('resume-form').hidden = true;
  $('settlement-form').hidden = true;
  projectFiles = null; projectChanges = null;
  $('run-title').textContent = 'Loading run…';
  try { await loadSnapshot(); await history(); } catch (e) { error(e.message); }
}
function resetTimeline() {
  timelinePage = null;
  pageRequest++;
  $('older-events').disabled = false;
  $('older-events').hidden = $('latest-events').hidden = true;
}
$('older-events').onclick = async () => {
  const cursor = (timelinePage || current)?.older_before;
  if (!cursor) return;
  const request = ++pageRequest;
  $('older-events').disabled = true;
  try {
    const page = await api('/api/runs/' + selectedRun + '/events?before=' + cursor);
    if (request !== pageRequest) return;
    timelinePage = page;
    renderPanel();
    $('content-panel').scrollTop = 0;
  } catch (e) {
    if (request === pageRequest) error(e.message);
  } finally {
    if (request === pageRequest) $('older-events').disabled = false;
  }
};
$('latest-events').onclick = () => {
  resetTimeline();
  renderPanel();
  $('content-panel').scrollTop = $('content-panel').scrollHeight;
};
async function loadSnapshot() {
  if (!selectedRun) return;
  const id = selectedRun;
  const data = await api('/api/runs/' + id);
  if (id !== selectedRun) return;
  if (activeStates.has(data.state) || (current && current.state !== data.state)) projectChanges = null;
  current = data;
  render();
}
function nameOf(id) {
  if (!id) return 'Controller';
  const agent = current?.agents.find(a => a.id === id);
  if (!agent) return 'Agent';
  if (agent.display_name) return agent.display_name;
  const sameRole = current.agents.filter(a => a.role === agent.role);
  return human(agent.role).replace(/^./, c => c.toUpperCase()) + (agent.role === 'lead' ? '' : ' ' + (sameRole.findIndex(a => a.id === id) + 1));
}
const timingNames = {scheduled: 'Scheduled to run', model: 'Model call', tool: 'Tool execution', peer: 'Waiting for agents',
  slot: 'Waiting for a solver slot', budget: 'Waiting for budget settlement'};
function activityLabel(row) {
  return timingNames[row.kind] + (row.detail ? ' · ' + row.detail : '');
}
function renderTiming(panel, query) {
  const timing = current.agent_timing;
  if (!timing?.rows.length) {
    panel.append(el('p', current.integrity === false ? 'Timing is unavailable because the audit integrity check failed.'
      : 'No timed activity recorded yet.', 'quiet'));
    return;
  }
  const roles = Object.entries(timing.roles).map(([role, n]) => `${human(role)} ${n}`).join(' · ');
  panel.append(el('h3', 'Parallel activity'),
    el('p', `${timing.overlap.toFixed(2)} s with two or more agents working · Peak ${timing.peak} · Worker-to-worker overlap ${timing.worker_overlap.toFixed(2)} s`),
    el('p', 'Lifetime roster · ' + roles, 'quiet'));
  const rows = timing.rows.filter(row => (!selectedAgent || row.agent_id === selectedAgent) &&
    (!query || [row.name, activityLabel(row), row.outcome].join(' ').toLowerCase().includes(query)));
  if (!rows.length) { panel.append(el('p', 'No intervals match this filter.', 'quiet')); return; }
  const legend = el('div', undefined, 'timing-legend');
  for (const kind of new Set(rows.map(row => row.kind))) {
    const item = el('span'); item.append(el('i', undefined, 'timing-color timing-' + kind), document.createTextNode(timingNames[kind]));
    legend.append(item);
  }
  panel.append(legend, el('p', `0 to ${timing.seconds.toFixed(1)} seconds of run time · Pauses between sessions excluded`, 'quiet'));
  for (const agent of current.agents) {
    const own = rows.filter(row => row.agent_id === agent.id);
    if (!own.length) continue;
    const lane = el('div', undefined, 'timing-lane'), track = el('div', undefined, 'timing-track');
    for (const row of own) {
      const bar = el('span', undefined, 'timing-bar timing-' + row.kind);
      const scale = timing.seconds || 1;
      bar.style.left = 100 * row.start / scale + '%';
      bar.style.width = 100 * (row.end - row.start) / scale + '%';
      if (row.outcome === 'end unrecorded') bar.classList.add('timing-incomplete');
      bar.title = `${activityLabel(row)} · ${row.start.toFixed(3)}–${row.end.toFixed(3)} s · ${row.outcome}`;
      track.append(bar);
    }
    lane.append(el('strong', nameOf(agent.id)), track); panel.append(lane);
  }
  panel.append(el('p', 'Overlap counts simultaneous model calls and tools. Blank spans have no classified activity. Striped spans have no recorded end and are excluded from overlap.', 'quiet'));
  const table = el('table', undefined, 'timing-table');
  const head = table.createTHead().insertRow();
  for (const label of ['Session', 'Run time (s)', 'Agent', 'Activity', 'Outcome']) head.append(el('th', label));
  const body = table.createTBody();
  for (const row of rows) {
    const tr = body.insertRow();
    for (const value of [row.segment, `${row.start.toFixed(3)}–${row.end.toFixed(3)}`, row.name, activityLabel(row), row.outcome])
      tr.append(el('td', String(value)));
  }
  const scroll = el('div', undefined, 'timing-scroll'); scroll.append(table); panel.append(scroll);
}
function renderAgents() {
  $('agents').replaceChildren();
  if (!current.agents.length) $('agents').append(el('div', 'Preparing the lead agent…', 'agent-placeholder'));
  for (const agent of current.agents) {
    const button = el('button', undefined, `agent-card ${agent.role} ${agent.status}${selectedAgent === agent.id ? ' selected' : ''}`);
    const top = el('div', undefined, 'agent-top');
    top.append(el('span', agent.role === 'verifier' ? '✓' : agent.role === 'lead' ? 'L' : 'W', 'agent-avatar'), el('span', human(agent.status), 'agent-state'));
    button.append(top, el('strong', nameOf(agent.id)), el('p', agent.objective, 'agent-objective'));
    const latest = current.events.filter(e => e.agent_id === agent.id).at(-1);
    const activity = agent.status === 'completed' ? 'Agent finished' : latest ? latest.event_type === 'MODEL_COMPLETED' || latest.event_type === 'ACTION_REQUESTED'
      ? human(latest.payload.action) : labels[latest.event_type] || human(latest.event_type) : 'Waiting to start';
    const liveActivity = current.agent_timing?.current[agent.id];
    const between = activeStates.has(current.state) && agent.status === 'running' && current.agent_timing;
    button.append(el('div', liveActivity ? activityLabel(liveActivity) : between ? 'Between recorded activities' : activity, 'agent-action'));
    const owned = Object.entries(current.file_ownership?.owners || {}).filter(([, owner]) => owner === agent.id);
    if (current.task_context?.python_sandbox) button.append(el('div', agent.role === 'verifier' ? 'Read-only review' : `${owned.length} writable file${owned.length === 1 ? '' : 's'}`, 'agent-action'));
    button.title = agent.objective + (agent.parent_id ? '\nReports to ' + nameOf(agent.parent_id) : '');
    button.setAttribute('aria-pressed', selectedAgent === agent.id ? 'true' : 'false');
    button.onclick = () => { selectedAgent = selectedAgent === agent.id ? null : agent.id; renderKey = ''; render(); };
    $('agents').append(button);
  }
}
function render() {
  if (!current) return;
  const m = current.metrics, budget = current.budget;
  const firstLine = current.objective.split('\n')[0];
  const title = firstLine.length > 180 ? firstLine.slice(0, 177) + '…' : firstLine;
  $('run-title').textContent = title;
  $('full-goal').hidden = title === current.objective;
  $('full-goal-text').textContent = current.objective;
  $('run-status').textContent = human(current.state);
  $('run-status').className = 'status-pill ' + current.state;
  $('cost').textContent = money(m.cost);
  $('cost-detail').textContent = `${money(budget.max_external_cost)} limit · ${money(m.reserved_cost)} reserved`;
  $('cost-meter').style.width = Math.min(100, budget.max_external_cost ? 100 * (m.cost + m.reserved_cost) / budget.max_external_cost : 0) + '%';
  $('tokens').textContent = m.tokens.toLocaleString();
  $('token-detail').textContent = `${Number(budget.max_tokens || 0).toLocaleString()} limit · ${m.reserved_tokens.toLocaleString()} reserved`;
  $('agent-count').textContent = current.agents.length;
  const states = Object.values(current.agent_timing?.current || {});
  const working = states.filter(row => ['model', 'tool'].includes(row.kind)).length;
  const scheduled = states.filter(row => row.kind === 'scheduled').length;
  $('agent-detail').textContent = `${working} in model/tools · ${states.length - working - scheduled} waiting · ${scheduled} scheduled · ${budget.max_agents || '—'} lifetime slots`;
  $('elapsed').textContent = clock(m.elapsed);
  $('elapsed-detail').textContent = m.requests_in_flight ? `${m.requests_in_flight} model request${m.requests_in_flight === 1 ? '' : 's'} in flight` : `${m.tool_calls} tool calls`;
  $('audit').textContent = current.integrity === true ? 'Audit chain intact · Verification reviews evidence; it does not guarantee correctness.' : current.integrity === false ? 'Audit integrity check failed.' : 'Recording actions in the audit log · Refreshes every second';
  $('run-directory').textContent = human(current.task_context?.execution_preset?.name || current.execution_mode) + ' · ' + (current.task_context?.artifact_only ? 'Artifacts only' : current.task_context?.python_sandbox ? 'Python build mode' : 'File tools') + (current.task_context?.web_research ? ' + web research' : '') + ' · Saved locally: ' + current.directory;
  $('notice').hidden = !(current.error || m.uncertain_calls || current.kind === 'demo' || ['cancelled','paused'].includes(current.state));
  $('notice').textContent = current.error || (m.uncertain_calls ? `${m.uncertain_calls} request(s) had unknown usage. Their full reservations were charged conservatively.` :
    current.kind === 'demo' ? 'SCRIPTED DEMO · This illustrates coordination with a deterministic provider. No API calls or charges.' :
    current.state === 'paused' ? 'Paused with work and accounting saved. Choose Continue run to adjust total limits and carry on.' :
    current.state === 'cancelled' ? 'Stopped. Saved artifacts and accounting are preserved. A request already accepted by the provider may still finish remotely.' : '');
  controls();
  if (current.continuation_guidance) {
    $('notice').hidden = false;
    $('notice').textContent = [$('notice').textContent, current.continuation_guidance].filter(Boolean).join(' ');
  }
  const key = JSON.stringify([current.event_count, current.state, current.agents, current.artifacts.length, selectedAgent, tab, $('search').value,
    tab === 'timing' && activeStates.has(current.state) ? Math.floor(current.agent_timing?.seconds || 0) : null]);
  if (key === renderKey) return;
  renderKey = key;
  renderAgents(); renderPanel();
}
function detailsPayload(parent, payload, id) {
  const details = el('details'); details.dataset.detailId = id;
  details.append(el('summary', 'Inspect details'), el('pre', JSON.stringify(payload, null, 2), 'json'));
  parent.append(details);
}
function eventDescription(event) {
  const p = event.payload;
  if (event.event_type.startsWith('WAIT_')) return `${nameOf(event.agent_id)} · ${(p.agent_ids || []).map(nameOf).join(', ')} · ${human(p.wake_reason || p.reason || 'waiting for new information or completion')}`;
  if (p.message) return p.message;
  if (p.error) return p.error;
  if (p.action) return human(p.action);
  if (p.tool) return p.tool;
  if (p.record) return p.record.title || p.record.summary || p.record.message || p.record.objective || '';
  if (event.event_type === 'MODEL_REQUESTED') return `${p.reserved_tokens.toLocaleString()} tokens reserved${p.recovery_attempt ? ' · recovery attempt ' + p.recovery_attempt : ''}`;
  return '';
}
function renderPanel() {
  const panel = $('content-panel');
  const open = new Set([...panel.querySelectorAll('details[open]')].map(n => n.dataset.detailId));
  const position = panel.scrollTop;
  const follow = panel.scrollHeight - position - panel.clientHeight < 70;
  panel.replaceChildren();
  $('timeline-count').textContent = current.event_count;
  for (const type of ['messages', 'artifacts', 'verification']) $(type + '-count').textContent = current[type].length;
  $('clear-filter').hidden = !selectedAgent || ['result','files','changes','report'].includes(tab);
  const timeline = timelinePage || current;
  $('older-events').hidden = tab !== 'timeline' || !timeline.older_before;
  $('latest-events').hidden = tab !== 'timeline' || !timelinePage;
  $('view-note').textContent = tab === 'timeline' && timelinePage ? 'Earlier events · filters apply to this page' :
    selectedAgent ? nameOf(selectedAgent) : tab === 'timeline' && current.older_before ? 'Latest 200 events' : 'Updates automatically';
  const query = $('search').value.toLowerCase();
  const matches = item => (!query || JSON.stringify(item).toLowerCase().includes(query)) && (!selectedAgent ||
    (item.agent_id || item.author || item.from) === selectedAgent || item.to === selectedAgent);
  if (tab === 'timeline') {
    const started = new Date(current.created).getTime();
    for (const e of timeline.events.filter(matches)) {
      const item = el('details', undefined, 'event' + (/FAILED|BLOCKED|REJECTED|EXHAUSTED/.test(e.event_type) ? ' warn' : ''));
      item.dataset.detailId = e.event_id;
      const summary = el('summary'); const title = el('span', labels[e.event_type] || human(e.event_type), 'event-title');
      title.append(el('span', String(eventDescription(e)).slice(0, 250), 'event-description'));
      summary.append(el('span', clock(Math.max(0, (new Date(e.timestamp).getTime() - started) / 1000)), 'event-time'),
        el('span', undefined, 'event-dot'), title, el('span', nameOf(e.agent_id), 'event-who'));
      item.append(summary, el('pre', JSON.stringify(e.payload, null, 2), 'json')); panel.append(item);
    }
  } else if (tab === 'timing') {
    renderTiming(panel, query);
  } else if (tab === 'progress') {
    panel.append(el('p', 'Host-observed work, not a quality verdict. Activity and new artifacts do not prove useful progress. Cards do not restart agents or raise budgets.', 'field-note'));
    const cards = (current.work_items || []).filter(item => matches({...item, agent_id: item.owner_id}));
    if (!cards.length) panel.append(el('p', 'No progress cards for this selection. New artifacts-only exploration runs can enable host progress tracking.', 'field-note'));
    for (const card of cards) {
      const item = el('article', undefined, 'record');
      item.append(el('h3', `${card.display_name} · ${human(card.state)}`),
        el('div', `Revision ${card.revision} · agent ${human(card.agent_status)}`, 'record-meta'),
        el('p', card.next_step, 'record-content'));
      if (card.assignment?.approach) item.append(el('p', card.assignment.approach));
      for (const obligation of card.obligations) item.append(el('div', `${obligation.satisfied ? 'Recorded' : 'Outstanding'}: ${human(obligation.name)}`));
      for (const dependency of card.dependencies) item.append(el('div', `${dependency.display_name}: ${human(dependency.status)} · ${human(dependency.relation)}`));
      if (card.submission) item.append(el('p', `Investigation outcome: ${human(card.submission.outcome)}. This is not solution acceptance.`));
      item.append(el('p', `${card.artifact_count} saved artifacts · ${card.check_count} recorded checks`));
      for (const check of card.recent_checks) item.append(el('div', `${check.passed ? 'Check passed' : 'Needs correction'}: ${check.artifact_id} · ${check.violation_count} violations`));
      if (card.last_activity) item.append(el('div', `Last recorded activity: ${human(card.last_activity.kind)} · ${card.last_activity.timestamp}`, 'record-meta'));
      if (card.last_evidence_change) item.append(el('div', `Last evidence change: ${human(card.last_evidence_change.kind)} · ${card.last_evidence_change.timestamp}`, 'record-meta'));
      if (card.last_denial) item.append(el('div', `Last recorded denial: ${human(card.last_denial.category)} (historical)`, 'record-meta'));
      if (card.correction) item.append(el('div', `Correction checks: ${card.correction.used} of ${card.correction.limit} used; ${card.correction.remaining} remaining. This allowance does not imply success.`, 'record-meta'));
      panel.append(item);
    }
  } else if (tab === 'messages') {
    for (const message of current.messages.filter(matches)) {
      const item = el('article', undefined, 'record');
      item.append(el('h3', `${nameOf(message.from)} → ${nameOf(message.to)}`), el('div', `${message.type} · ${message.priority} priority`, 'record-meta'),
        el('div', message.message, 'record-content')); detailsPayload(item, message, message.id); panel.append(item);
    }
  } else if (tab === 'artifacts') {
    for (const artifact of current.artifacts.filter(matches)) panel.append(artifactCard(artifact));
  } else if (tab === 'verification') {
    panel.append(el('p', 'Review history: each verdict applies only to the named artifact and ID. An earlier failed draft does not invalidate a different passing candidate; a passing candidate does not approve a newer revision or complete the run.', 'quiet'));
    for (const report of current.verification.filter(matches)) {
      const item = el('article', undefined, 'record'); const target = current.artifacts.find(a => a.id === report.artifact_id);
      item.append(status(report.verdict), el('h3', target?.title || 'Artifact review'), el('div', `${nameOf(report.author)} · ${report.artifact_id} · ${report.evidence.length} evidence reference(s)`, 'record-meta'));
      const findings = el('ul'); for (const finding of report.findings) findings.append(el('li', finding)); item.append(findings);
      item.append(el('h4', 'Acceptance checklist'));
      if (!report.criterion_checks?.length) item.append(el('p', 'Unverified: no requirement checklist was recorded for this review.', 'quiet'));
      for (const check of report.criterion_checks || []) {
        const row = el('div', undefined, 'record');
        row.append(status(check.status), el('strong', check.criterion_id), el('p', check.criterion),
          el('p', check.rationale), el('p', check.method === 'execution' ? 'Executed sandbox check' : check.method === 'inspection' ? 'Inspection · reviewer judgment' : 'Not checked', 'quiet'),
          el('p', 'Evidence: ' + (check.evidence.join(', ') || 'None'), 'quiet'));
        if (check.tool_event_ids.length) row.append(el('p', 'Execution events: ' + check.tool_event_ids.join(', '), 'quiet'));
        item.append(row);
      }
      detailsPayload(item, report, report.id); panel.append(item);
    }
  } else if (tab === 'changes') {
    if (activeStates.has(current.state)) {
      projectChanges = null;
      panel.append(el('p', 'Pause the run or wait for completion to compare its working copy with the original import.', 'quiet'));
    } else if (!projectChanges) {
      panel.append(el('p', 'Loading changes…', 'quiet')); loadProjectChanges();
    } else if (projectChanges.error || !projectChanges.available) {
      panel.append(el('p', projectChanges.error || projectChanges.message, 'quiet'));
    } else {
      panel.append(el('h3', `${projectChanges.files.length} changed files · ${projectChanges.status}`));
      panel.append(el('p', projectChanges.note, 'quiet'));
      for (const row of projectChanges.files.filter(r => !query || r.path.toLowerCase().includes(query))) {
        panel.append(el('p', `${row.change.toUpperCase()} · ${row.path}`));
      }
      if (!projectChanges.files.length) panel.append(el('p', 'No changes from the selected original files.'));
      panel.append(el('pre', projectChanges.patch || 'No textual diff. Empty-file changes are listed above.', 'json'));
      panel.append(el('p', 'Download changes ZIP for the patch, change list and changed files. Nothing is applied to your original project.', 'quiet'));
    }
  } else if (tab === 'files') {
    panel.append(el('h3', 'File ownership'));
    panel.append(el('p', 'Current editing rights, including reserved files not yet created. Worker completion returns files to its parent; a handoff is not a correctness guarantee.', 'quiet'));
    const owners = Object.entries(current.file_ownership?.owners || {}).filter(([path]) => !query || path.toLowerCase().includes(query));
    if (!owners.length) panel.append(el('p', 'No matching files have been assigned or claimed yet.', 'quiet'));
    for (const [path, owner] of owners) {
      const row = el('article', undefined, 'record');
      row.append(el('strong', path), el('p', `Writable by ${nameOf(owner)}`, 'record-meta')); panel.append(row);
    }
    const scopes = current.file_ownership?.scopes || {};
    for (const [id, files] of Object.entries(scopes)) if (!files.length) panel.append(el('p', `${nameOf(id)} · investigation only (no assigned writable files)`, 'quiet'));
    for (const handoff of current.file_handoffs || []) {
      const row = el('article', undefined, 'record');
      row.append(el('h4', `${nameOf(handoff.from)} → ${nameOf(handoff.to)} · handoff`), el('p', handoff.summary));
      for (const [path, hash] of Object.entries(handoff.files || {})) row.append(el('p', path + (hash ? ' · saved at handoff' : ' · missing at handoff'), 'quiet'));
      panel.append(row);
    }
    panel.append(el('h3', 'Saved source'));
    if (activeStates.has(current.state)) {
      panel.append(el('p', 'Source files will be available here when the run stops.', 'quiet'));
    } else if (!projectFiles) {
      panel.append(el('p', 'Loading project files…', 'quiet'));
      loadProjectFiles();
    } else if (projectFiles.error) {
      panel.append(el('p', projectFiles.error, 'quiet'));
    } else {
      panel.append(el('p', 'Download project ZIP to copy the saved source, tests and README. Files created only during sandbox execution are discarded.', 'quiet'));
      panel.append(el('p', projectFiles.directory, 'workspace-note'));
      panel.append(el('p', projectFiles.note, 'quiet'));
      if (!projectFiles.files.length) panel.append(el('p', 'No source files were saved. Published artifacts are shown in the Artifacts tab.', 'quiet'));
      for (const file of projectFiles.files.filter(f => !query || f.path.toLowerCase().includes(query))) {
        const item = el('article', undefined, 'record');
        item.append(el('h3', file.path), el('div', file.bytes.toLocaleString() + ' bytes', 'record-meta'));
        detailsPayload(item, file, file.path); panel.append(item);
      }
      detailsPayload(panel, {snapshot_sha256: projectFiles.snapshot_sha256}, 'source-hash');
    }
  } else if (tab === 'report') {
    $('view-note').textContent = 'Full run · all agents · saved findings';
    if (activeStates.has(current.state)) {
      panel.append(el('p', 'The readable report will be available when the run stops, including any partial results.', 'quiet'));
    } else {
      const runId = selectedRun;
      const actions = el('div', undefined, 'report-actions');
      const frame = el('iframe'); frame.title = 'Readable run report'; frame.className = 'readable-report'; frame.setAttribute('sandbox', '');
      for (const [label, format] of [['Save HTML report', 'html'], ['Save Markdown', 'md'], ['Open report in new tab', 'open']]) {
        const button = el('button', label, 'button demo'); button.type = 'button';
        button.onclick = () => downloadReport(runId, format);
        actions.append(button);
      }
      panel.append(actions, frame);
      const settings = el('button', 'Save run settings (JSON)', 'button demo'); settings.type = 'button';
      settings.onclick = () => downloadReport(runId, 'json', 'manifest'); actions.append(settings);
      if (current.task_context?.web_research) {
        const sources = el('button', 'Save source snapshots', 'button demo'); sources.type = 'button';
        sources.onclick = () => downloadReport(runId, 'html', 'sources'); actions.append(sources);
      }
      fetchReport(runId, 'html').then(content => { if (frame.isConnected) frame.srcdoc = content; })
        .catch(e => { if (frame.isConnected) frame.replaceWith(el('p', e.message, 'quiet')); });
    }
  } else if (tab === 'result') {
    if (current.result) {
      const result = current.result;
      panel.append(el('p', result.answer_or_artifact.summary, 'result-summary'), status(result.verified ? 'independently verified' : 'not independently verified'));
      for (const artifact of result.answer_or_artifact.artifacts || []) panel.append(artifactCard(artifact));
      if (result.open_questions.length) {
        const box = el('article', undefined, 'record'); box.append(el('h3', 'Unresolved issues'));
        const list = el('ul'); for (const question of result.open_questions) list.append(el('li', question)); box.append(list); panel.append(box);
      }
      detailsPayload(panel, result, 'result-json');
    }
  }
  if (!panel.children.length) panel.append(el('div', tab === 'result' ? 'The final result appears when the run finishes.' : selectedAgent || query ? 'No entries match this filter.' : `No ${tab === 'timeline' ? 'events' : tab} yet.`, 'empty'));
  for (const detail of panel.querySelectorAll('details')) if (open.has(detail.dataset.detailId)) detail.open = true;
  panel.scrollTop = tab === 'timeline' && follow ? panel.scrollHeight : position;
}
function artifactCard(artifact) {
  const item = el('article', undefined, 'record');
  item.append(el('h3', artifact.title), el('div', `${nameOf(artifact.author)} · ${artifact.type}`, 'record-meta'));
  item.append(el(typeof artifact.content === 'string' ? 'div' : 'pre', typeof artifact.content === 'string' ? artifact.content : JSON.stringify(artifact.content, null, 2),
    typeof artifact.content === 'string' ? 'record-content' : 'json'));
  detailsPayload(item, artifact, artifact.id); return item;
}
function settings() {
  const numeric = id => Number($(id).value);
  syncFileAssignments();
  const preset = $('team-preset').value;
  const team = preset && preset !== 'solo' ? {max_active_solvers: numeric('solver-limit'), verifier_slots: numeric('verifier-slots')} : {};
  if (preset === 'flexible') {
    team.delegation = $('flex-delegation').value;
    team.review = $('flex-review').value;
    team.communication = $('flex-channel').value;
    if (team.delegation === 'adaptive') team.worker_slots = numeric('flex-workers');
    if (team.review === 'disabled') team.verifier_slots = 0;
  }
  if (explorationPreset()) team.approaches = workerObjectives();
  if (explorationPreset() && $('investigation-outcomes').checked) team.investigation_outcomes = true;
  if (explorationPreset() && $('work-ledger').checked) team.work_ledger = true;
  if (explorationPreset() && $('lead-recovery').checked) team.lead_recovery = true;
  if (explorationPreset() && $('simple-recovery').checked) team.simple_recovery = true;
  if (explorationPreset() && $('reserve-final-review').checked) team.final_review_slots = 1;
  if (preset === 'controlled_experiment') Object.assign(team, {strategy: $('experiment-strategy').value, communication: $('experiment-communication').value});
  const teamSettings = preset ? {preset, team} : {mode: $('mode').value};
  const fileSettings = effectiveMode() === 'fixed' && $('python-sandbox').checked && $('explicit-files').checked
    ? {fixed_file_assignments: JSON.parse($('fixed-files-json').value).map(row => row.files.split('\n').map(s => s.trim()).filter(Boolean))} : {};
  const briefs = effectiveMode() === 'fixed' && !explorationPreset() && $('python-sandbox').checked
    ? briefRows.flatMap((row, index) => row.text.trim()
      ? [{worker: index + 1, text: row.text, share_with_verifiers: row.review}] : []) : [];
  const packets = preset === 'collaborative_swarm'
    ? Array.from($('worker-routes').querySelectorAll('.source-packet textarea'), field => field.value) : [];
  return {kind: 'live', ...(preset === 'collaborative_swarm' ? {swarm_exchange: $('swarm-exchange').value,
    ...($('swarm-exchange').value === 'autonomous' && packets.some(Boolean) && $('relay-evidence').checked ? {relay_evidence: true} : {}),
    ...($('swarm-exchange').value === 'autonomous' && packets.some(Boolean) && $('review-packets').checked ? {review_packets: true} : {}),
    swarm_completion: $('swarm-completion').disabled ? 'strict' : $('swarm-completion').value} : {}), ...(packets.some(Boolean) ? {evidence_packets: packets} : {}), role_models: roleModels(), worker_models: workerModels(), completion_reserve_percent: effectiveMode() === 'single' ? 0 : numeric('completion-reserve'), objective: $('goal').value.trim(), acceptance: $('acceptance').value.split('\n').map(x => x.trim()).filter(Boolean),
    ...(briefs.length ? {worker_briefs: briefs} : {}),
    ...fileSettings, ...(Object.keys(inputFiles).length ? {project_files: inputFiles} : {}),
    ...teamSettings, artifact_only: $('artifact-only').checked, fixed_subtasks: effectiveMode() === 'fixed' && !explorationPreset() ? workerObjectives() : [], reasoning_effort: $('effort').value, python_sandbox: $('python-sandbox').checked,
    required_files: $('required-files').value.split('\n').map(s => s.trim()).filter(Boolean),
    python_profile: $('python-sandbox').checked ? $('python-profile').value : 'stdlib',
    acceptance_profile: $('python-sandbox').checked ? $('acceptance-profile').value : 'none',
    web_research: $('web-urls').value.trim() || $('web-hosts').value.trim() || $('web-search').checked ? {
      seed_urls: $('web-urls').value.split('\n').map(s => s.trim()).filter(Boolean),
      allowed_hosts: $('web-hosts').value.split('\n').map(s => s.trim()).filter(Boolean), max_requests: numeric('web-requests'),
      search: $('web-search').checked, max_searches: numeric('web-searches')} : null,
    research_questions: $('research-questions').value.split('\n').map(s => s.trim()).filter(Boolean),
    research_requirements: $('research-requirements').value.split('\n').map(s => s.trim()).filter(Boolean),
    budget: {max_external_cost: numeric('max-cost'), max_agents: numeric('max-agents'), max_wall_time: numeric('timeout'),
      max_tokens: numeric('max-tokens'), max_output_tokens: numeric('max-output'), max_steps_per_agent: numeric('max-steps'), max_action_retries: numeric('retries')}};
}
async function retryKey(operation, identity) {
  const bytes = new TextEncoder().encode(JSON.stringify(identity));
  const digest = new Uint8Array(await crypto.subtle.digest('SHA-256', bytes));
  const signature = Array.from(digest, b => b.toString(16).padStart(2, '0')).join('');
  const key = 'aawf.pending.' + operation;
  let pending = pendingRequests.get(key);
  try { pending = JSON.parse(localStorage.getItem(key)) || pending; } catch {}
  if (pending?.signature !== signature || !pending.id) pending = {signature, id: crypto.randomUUID()};
  pendingRequests.set(key, pending);
  try { localStorage.setItem(key, JSON.stringify(pending)); } catch {}
  return pending.id;
}
function acknowledgeRequest(operation, id) {
  const key = 'aawf.pending.' + operation;
  if (pendingRequests.get(key)?.id === id) pendingRequests.delete(key);
  try {
    if (JSON.parse(localStorage.getItem(key))?.id === id) localStorage.removeItem(key);
  } catch {}
}
async function startRun(kind) {
  error(''); submitting = true; controls();
  try {
    const data = kind === 'demo' ? {kind: 'demo'} : settings();
    const references = Array.from($('reference-documents').files);
    if (kind !== 'demo' && references.length) {
      if (references.length > 4 || references.reduce((n, file) => n + file.size, 0) > 16384)
        throw Error('Choose up to four reference documents totaling 16 KiB.');
      if (new Set(references.map(f => f.name.toLowerCase())).size !== references.length)
        throw Error('Reference document names must be distinct.');
      data.reference_documents = Object.fromEntries(await Promise.all(references.map(async file =>
        [file.name, new TextDecoder('utf-8', {fatal:true}).decode(await file.arrayBuffer())])));
    }
    // Keep the same identifier if a response is lost and the user retries unchanged settings.
    data.request_id = await retryKey('start', data);
    const response = await api('/api/runs', 'POST', data);
    acknowledgeRequest('start', data.request_id);
    tab = 'timeline'; setTab(tab); await selectRun(response.id);
  } catch (e) { error(e.message); }
  finally { submitting = false; controls(); }
}
function setTab(next) {
  if (next !== tab) $('content-panel').scrollTop = 0;
  tab = next; renderKey = '';
  for (const button of document.querySelectorAll('[data-tab]')) {
    const selected = button.dataset.tab === tab;
    button.classList.toggle('active', selected); button.setAttribute('aria-selected', String(selected)); button.tabIndex = selected ? 0 : -1;
  }
  $('content-panel').setAttribute('aria-labelledby', 'tab-' + tab);
  $('search').placeholder = `Filter ${tab === 'result' ? 'activity' : tab}…`;
  $('search').hidden = ['result','report'].includes(tab);
  $('clear-filter').hidden = !selectedAgent || ['result','files','changes','report'].includes(tab);
  if (current) render(); else $('content-panel').replaceChildren(...[...welcome.childNodes].map(n => n.cloneNode(true)));
}
$('goal-form').onsubmit = e => { e.preventDefault(); startRun('live'); };
$('reference-documents').onchange = () => {
  const files = Array.from($('reference-documents').files);
  $('reference-list').textContent = files.map(f => f.name).join(', ');
  $('clear-references').hidden = !files.length;
};
$('clear-references').onclick = () => {
  $('reference-documents').value = '';
  $('reference-documents').onchange();
};
$('goal-form').addEventListener('change', () => { syncTeam(); capabilityNote(); savePreferences(); controls(); });
$('goal-form').addEventListener('input', savePreferences);
for (const id of ['completion-reserve', 'max-cost']) $(id).addEventListener('input', syncTeam);
const resumeFields = {
  max_external_cost: ['Total budget · USD', 0, 100, .01], max_tokens: ['Total tokens', 1, 2000000, 1],
  max_wall_time: ['Total active seconds', 1, 3600, 1], max_steps_per_agent: ['Total turns / agent', 1, 200, 1],
  max_agents: ['Lifetime agent slots', 1, 32, 1], max_tool_calls: ['Total tool calls', 1, 1000, 1],
  max_output_tokens: ['Output tokens / call', 1, 32768, 1], max_action_retries: ['Malformed-response retries', 0, 5, 1]
};
$('continue').onclick = () => {
  if (!current) return;
  $('resume-form').hidden = false; $('resume-error').hidden = true;
  $('resume-spent').textContent = `Already used: ${money(current.metrics.cost)} · ${current.metrics.tokens.toLocaleString()} tokens · ${clock(current.metrics.elapsed)} active time.`;
  $('resume-limits').replaceChildren();
  for (const [key, [label, min, max, step]] of Object.entries(resumeFields)) {
    const field = el('div'), input = el('input'), caption = el('label', label);
    input.id = 'resume-' + key; input.type = 'number'; input.min = min; input.max = max; input.step = step;
    input.value = current.budget[key]; input.required = true; caption.htmlFor = input.id;
    field.append(caption, input); $('resume-limits').append(field);
  }
  $('resume-python').checked = !!current.task_context?.python_sandbox;
  $('resume-python').disabled = !sandboxReady || !!current.task_context?.python_sandbox || !!current.task_context?.artifact_only;
  $('resume-note').value = ''; $('resume-max_external_cost').focus();
};
$('settle').onclick = () => {
  const form = $('settlement-form'), select = $('settlement-request');
  form.reset();
  form.dataset.run = current.id;
  const rows = current.pending_requests;
  select.replaceChildren(...rows.map(row => new Option(row.display_name, row.request_event_id)));
  select.onchange = () => {
    const row = rows.find(entry => entry.request_event_id === select.value);
    form.dataset.request = row.request_event_id;
    for (const id of ['reported-tokens','reported-cost','usage-reference','settlement-method']) $(id).value = '';
    $('settlement-method').onchange();
    $('settlement-summary').textContent = `${row.display_name} reserved ${row.reserved_tokens} tokens and $${row.reserved_cost}. Settlement records usage and leaves the run stopped.`;
  };
  select.onchange();
  $('settlement-error').textContent = '';
  $('settlement-method').onchange();
  form.hidden = false;
};
$('settlement-method').onchange = () => {
  const fields = $('reported-fields');
  fields.hidden = fields.disabled = $('settlement-method').value !== 'reported';
};
$('settle-cancel').onclick = () => { $('settlement-form').hidden = true; };
$('settlement-form').onsubmit = async e => {
  e.preventDefault();
  const form = e.currentTarget, id = form.dataset.run;
  if (id !== current?.id) return;
  const usage = {mode:$('settlement-method').value};
  if (usage.mode === 'reported') Object.assign(usage, {tokens:Number($('reported-tokens').value),
    cost:Number($('reported-cost').value),reference:$('usage-reference').value.trim()});
  try {
    await api('/api/runs/'+id+'/settle','POST',{request_event_id:form.dataset.request,usage});
    form.hidden = true;
    if (current?.id === id) await selectRun(id);
  } catch (error) { $('settlement-error').textContent = error.message; }
};
$('resume-cancel').onclick = () => { $('resume-form').hidden = true; };
$('draft-replan').onclick = () => {
  const input = $('resume-note');
  if (current?.replan_note && !input.value.trim()) input.value = current.replan_note;
  input.focus();
};
$('resume-form').onsubmit = async e => {
  e.preventDefault(); if (!current || submitting) return;
  const data = {budget: Object.fromEntries(Object.keys(resumeFields).map(key => [key, Number($('resume-' + key).value)])),
                python_sandbox: $('resume-python').checked, note: $('resume-note').value};
  const runId = current.id;
  submitting = true; controls(); $('resume-error').hidden = true;
  try {
    data.request_id = await retryKey('resume', [runId, data]);
    const response = await api('/api/runs/' + runId + '/resume', 'POST', data);
    acknowledgeRequest('resume', data.request_id); await selectRun(response.id); await history();
  } catch (e) { $('resume-error').textContent = e.message; $('resume-error').hidden = false; }
  finally { submitting = false; controls(); }
};
$('demo').onclick = () => startRun('demo');
$('stop').onclick = async () => {
  if (!current) return;
  $('stop').disabled = true;
  try { await api('/api/runs/' + current.id + '/stop', 'POST', {}); await loadSnapshot(); await history(); }
  catch (e) { error(e.message); controls(); }
};
$('refresh-history').onclick = async () => { try { await config(); await history(); error(''); } catch (e) { error(e.message); } };
$('search').oninput = () => { renderKey = ''; render(); };
$('clear-filter').onclick = () => { selectedAgent = null; renderKey = ''; render(); };
for (const id of ['fixed-subtasks', 'team-approaches', 'max-agents', 'verifier-slots', 'reserve-final-review', 'investigation-outcomes', 'work-ledger', 'lead-recovery', 'simple-recovery']) $(id).addEventListener('input', () => { syncTeam(); syncFileAssignments(); savePreferences(); });
for (const id of ['team-preset', 'experiment-strategy', 'flex-delegation', 'flex-review', 'flex-workers']) $(id).addEventListener('change', () => {
  syncTeam(); syncFileAssignments();
  if (effectiveMode() === 'fixed') $('mode').closest('details').open = true;
});
$('explicit-files').addEventListener('change', syncFileAssignments);
for (const id of ['web-urls', 'web-search']) $(id).addEventListener('input', capabilityNote);
$('mode').onchange = () => { syncTeam(); if ($('mode').value === 'single') $('max-agents').value = 1; else if (Number($('max-agents').value) < 2) $('max-agents').value = 5; syncTeam(); };
$('python-sandbox').onchange = () => {
  const usePreset = $('python-sandbox').checked && Number($('max-output').value) === 2048;
  if (usePreset) $('max-output').value = 8192;
  $('build-limits-note').hidden = !$('python-sandbox').checked || Number($('max-output').value) !== 8192;
};
$('max-output').oninput = () => { $('build-limits-note').hidden = true; };
const tabs = [...document.querySelectorAll('[data-tab]')];
for (const button of tabs) {
  button.onclick = () => setTab(button.dataset.tab);
  button.onkeydown = e => {
    if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(e.key)) return;
    e.preventDefault(); const index = tabs.indexOf(button);
    const next = e.key === 'Home' ? 0 : e.key === 'End' ? tabs.length - 1 : (index + (e.key === 'ArrowRight' ? 1 : -1) + tabs.length) % tabs.length;
    tabs[next].focus(); setTab(tabs[next].dataset.tab);
  };
}
$('export').onclick = async () => {
  try {
    const response = await fetch('/api/runs/' + selectedRun + '/export', {headers: {'X-AAWF-Token': token}});
    if (!response.ok) throw new Error('Trace export is not ready');
    const url = URL.createObjectURL(await response.blob()); const link = el('a'); link.href = url; link.download = 'aawf-trace.html'; link.click();
    setTimeout(() => URL.revokeObjectURL(url), 5000);
  } catch (e) { error(e.message); }
};
async function loadProjectFiles() {
  if (filesLoading) return;
  const id = selectedRun; filesLoading = true;
  try {
    const data = await api('/api/runs/' + id + '/files');
    if (id === selectedRun) projectFiles = data;
  } catch(e) { if (id === selectedRun) projectFiles = {error:e.message}; }
  finally { filesLoading = false; renderKey = ''; render(); }
}
$('project-zip').onclick = async () => {
  try {
    const response = await fetch('/api/runs/' + selectedRun + '/project.zip', {headers:{'X-AAWF-Token':token}});
    if (!response.ok) throw new Error('Project download is unavailable; check the Files tab.');
    const url = URL.createObjectURL(await response.blob()); const link = el('a');
    link.href = url; link.download = 'aawf-project.zip'; link.click();
    setTimeout(() => URL.revokeObjectURL(url), 5000);
  } catch(e) { error(e.message); }
};
async function poll() {
  if (polling) return;
  polling = true;
  try {
    await loadSnapshot();
    if (++ticks % 5 === 0) await history();
    connection(true);
  } catch (e) { connection(false); }
  finally { polling = false; }
}
(async () => {
  try {
    await config(); await history(); connection(true);
    if (activeRunId) await selectRun(activeRunId);
  } catch (e) { connection(false); error(e.message); }
  setInterval(poll, 1000);
})();

async function fetchReport(runId, format, kind = 'report') {
  const response = await fetch('/api/runs/' + runId + '/' + kind + '.' + format, {headers: {'X-AAWF-Token': token}});
  if (!response.ok) throw new Error('The report is unavailable. Wait for the run to stop, or reload the dashboard.');
  return response.text();
}
async function downloadReport(runId, format, kind = 'report') {
  // Reserve the tab during the click so the async download is not a popup.
  const popup = format === 'open' ? window.open('about:blank', '_blank') : null;
  if (popup) popup.opener = null;
  try {
    const extension = format === 'open' ? 'html' : format;
    const content = await fetchReport(runId, extension, kind);
    const mime = {md: 'text/markdown', html: 'text/html', json: 'application/json'};
    const url = URL.createObjectURL(new Blob([content], {type: mime[extension]}));
    if (popup) popup.location.replace(url);
    else { const link = el('a'); link.href = url; link.download = 'aawf-' + kind + '.' + extension; link.click(); }
    setTimeout(() => URL.revokeObjectURL(url), 60000);
  } catch (e) { if (popup) popup.close(); error(e.message); }
}

function renderInputFiles(note) {
  $('input-note').textContent = note;
  const list = $('input-files-list'); list.replaceChildren();
  for (const [path, body] of Object.entries(inputFiles)) {
    const row = el('div', undefined, 'input-file-row');
    row.append(el('span', `${path} · ${new TextEncoder().encode(body).length.toLocaleString()} bytes`));
    const remove = el('button', 'Remove', 'text-button'); remove.type = 'button';
    remove.setAttribute('aria-label', 'Remove ' + path);
    remove.onclick = () => { delete inputFiles[path]; inputVersion++; inputReviewed = false; inputLoading = false; renderInputFiles('Selection changed. Review the import before starting.'); controls(); };
    row.append(remove); list.append(row);
  }
  controls();
}
async function selectInputFiles(event) {
  const version = ++inputVersion;
  inputFiles = {}; inputReviewed = false; inputLoading = true; inputError = false; controls();
  try {
    const excluded = new Set(['node_modules','build','dist','runs','data','outputs','logs','venv','__pycache__','credentials','secrets','id_rsa','id_ed25519']);
    const selected = []; let skipped = 0, bytes = 0;
    for (const file of event.target.files) {
      const path = file.webkitRelativePath ? file.webkitRelativePath.split('/').slice(1).join('/') : file.name;
      const parts = path.toLowerCase().split('/');
      if (parts.some(p => p.startsWith('.') || excluded.has(p)) || !/\.(py|md|txt|toml|json|csv|sql|awk)$/i.test(path)) { skipped++; continue; }
      bytes += file.size;
      if (selected.length >= 200 || file.size > 1000000 || bytes > 4000000) throw new Error('Import limit: 200 files, 1 MB per file and 4 MB total. Select fewer files.');
      selected.push([path, file]);
    }
    if (!selected.length) throw new Error('No supported source files selected. Clear the import to start an empty project.');
    const files = {};
    for (const [path, file] of selected) {
      if (Object.hasOwn(files, path)) throw new Error('Duplicate relative filename. Use folder selection to preserve subdirectories.');
      files[path] = new TextDecoder('utf-8', {fatal:true, ignoreBOM:true}).decode(await file.arrayBuffer());
    }
    if (version !== inputVersion) return;
    inputFiles = files;
    renderInputFiles(`${selected.length} files selected; ${skipped} excluded. Review the import before starting.`);
  } catch(e) { if (version === inputVersion) { inputFiles = {}; inputError = true; renderInputFiles('Import could not be read: ' + e.message); } }
  finally { if (version === inputVersion) { inputLoading = false; controls(); } }
}
$('project-input-files').onchange = selectInputFiles;
$('project-input-folder').onchange = selectInputFiles;
$('clear-input').onclick = () => {
  inputVersion++; inputFiles = {}; inputReviewed = false; inputLoading = false; inputError = false;
  $('project-input-files').value = ''; $('project-input-folder').value = '';
  renderInputFiles('No project selected. Files are kept only for this page session.');
};
$('preview-input').onclick = async () => {
  const version = inputVersion; inputLoading = true; controls();
  try {
    const result = await api('/api/project-preview', 'POST', {project_files: inputFiles});
    if (version !== inputVersion) return;
    inputReviewed = true;
    renderInputFiles(`${result.file_count} files reviewed · ${result.bytes.toLocaleString()} bytes. These files will be copied into the run; the original stays unchanged.`);
  } catch(e) { if (version === inputVersion) { inputReviewed = false; renderInputFiles(e.message); } }
  finally { if (version === inputVersion) { inputLoading = false; controls(); } }
};
async function loadProjectChanges() {
  if (changesLoading) return;
  const id = selectedRun; changesLoading = true;
  try { const data = await api('/api/runs/' + id + '/changes'); if (id === selectedRun) projectChanges = data; }
  catch(e) { if (id === selectedRun) projectChanges = {error:e.message}; }
  finally { changesLoading = false; renderKey = ''; render(); }
}
$('changes-zip').onclick = async () => {
  try {
    const response = await fetch('/api/runs/' + selectedRun + '/changes.zip', {headers:{'X-AAWF-Token':token}});
    if (!response.ok) throw new Error('Changes export is unavailable; check the Changes tab.');
    const url = URL.createObjectURL(await response.blob()); const link = el('a');
    link.href = url; link.download = 'aawf-changes.zip'; link.click();
    setTimeout(() => URL.revokeObjectURL(url), 5000);
  } catch(e) { error(e.message); }
};
