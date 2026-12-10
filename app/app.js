'use strict';
// The ohmyjob app: a Claude desktop artifact app (capability `desktop`, permissions full-access and notifications).
// It starts the runner (scripts/runner.py) once per command run and talks to it one JSON object per line.
// It reads the tracker through `scripts/tracker_json.py` (what `ohmyjob tracker` runs), never the spreadsheet.
// The event names matched below are pinned by tests/test_runner.py::test_the_app_matches_only_events_the_runner_pins.
{
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

const PROTOCOL = 1; // the runner's protocol version this page speaks
const APP_VERSION = window.OHMYJOB_APP_VERSION || ''; // stamped by /ohmyjob:publish-app
const DISCLAIMER = 'https://github.com/Maaz77/ohmyjob/blob/main/DISCLAIMER.md#running-ohmyjob-from-the-app-on-your-claude-plan';
const BLOCKED_TEXT = 'Anthropic no longer lets the app run Claude Code on your plan. ohmyjob still works in Claude Code: open the Code tab in your job-search folder and type /ohmyjob:find-jobs (or the command you wanted).';
const REPUBLISH_TEXT = 'Open Claude, run /ohmyjob:publish-app in your JobSearch folder, then click Allow again: each new version asks once.';
const WORKSPACE_DIRS = ['Applications', 'Pending-Review', 'Needs-Attention', 'Submitted'];
const STATIONS = [ // [status, name, command that moves its jobs on, what it does]
  ['Found', 'Found', 'find-jobs', 'finds new jobs'],
  ['Matched', 'Matched', 'prep-jobs', 'screens Found, builds resumes'],
  ['Resume Built', 'Resume built', 'apply-jobs', 'fills forms, stops before submit'],
  ['Needs Attention', 'Needs you', 'continue-applying', 'continues the tabs you fixed'],
  ['Pending Review', 'Pending review', 'reconcile', 'files what you submitted'],
  ['Submitted', 'Submitted', null, ''],
];
const YOU = new Set(['Needs Attention', 'Pending Review']);
const COMMANDS = ['find-jobs', 'prep-jobs', 'apply-jobs', 'continue-applying', 'reconcile'];
const PAGE = 100;

let D = null, home = '', ROOT = '', WS = '', WIN = false;
let plugin = null, py = '', cli = '';
let rows = [], folders = new Map(), readAt = '';
let runs = [], live = null, sel = null;
let limits = {}, blocked = false, clash = false, notifOk = true;
let jf = 'All', jpage = 0, job = null, page = '';
let cardsKey = '';

const toast = m => { const t = $('#toast'); t.textContent = m; t.hidden = false; clearTimeout(toast.h); toast.h = setTimeout(() => { t.hidden = true; }, 4200); };
const clock = t => { const d = new Date(t); return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`; };
const norm = p => String(p || '').replace(/\\/g, '/').replace(/\/$/, '');
const readText = async p => { try { return await D.fs.readFile(p, 'utf8'); } catch { return ''; } };
const spawnLines = (p, fn) => {
  let buf = '';
  p.stdout.on('data', c => { buf += c; let i; while ((i = buf.indexOf('\n')) >= 0) { fn(buf.slice(0, i)); buf = buf.slice(i + 1); } });
  return () => { if (buf) fn(buf); buf = ''; };
};

// ---------- where things are ----------
// The plugin's install folder and version come from Claude Code's own record of the project-scope install.
const findPlugin = async () => {
  let rec;
  try { rec = JSON.parse(await readText(`${home}/.claude/plugins/installed_plugins.json`)); } catch { return null; }
  const all = Object.entries(rec.plugins || {}).filter(([k]) => k.startsWith('ohmyjob@')).flatMap(([, v]) => v);
  const mine = all.find(e => e.scope === 'project' && norm(e.projectPath).toLowerCase() === ROOT.toLowerCase()) || all.find(e => e.scope === 'user');
  if (!mine) return null;
  let version = mine.version;
  try { version = JSON.parse(await readText(`${mine.installPath}/.claude-plugin/plugin.json`)).version || version; } catch { /* keep the recorded one */ }
  return { dir: norm(mine.installPath), version };
};
// setup writes OHMYJOB_PY='<venv python>' into the workspace's env.sh
// bootstrap writes it as a POSIX path; on Windows /c/Users/x becomes C:/Users/x for a plain spawn
const findPython = async () => {
  const v = (/^OHMYJOB_PY='([^']*)'/m.exec(await readText(`${WS}/.ohmyjob/env.sh`)) || [])[1] || '';
  return WIN ? v.replace(/^\/([A-Za-z])(?=\/|$)/, (_, d) => `${d.toUpperCase()}:`) : v;
};

// ---------- tracker ----------
const loadTracker = async () => {
  if (!plugin || !py) { rows = []; paint(); return; }
  const out = await new Promise(res => {
    let text = '';
    const p = D.childProcess.spawn(py, [`${plugin.dir}/scripts/tracker_json.py`], { cwd: WS });
    p.stdout.on('data', c => { text += c; });
    p.on('error', e => res(`ohmyjob: ${e.message}`));
    p.on('close', () => res(text));
  });
  try { rows = JSON.parse(out); readAt = clock(Date.now()); } catch { toast(out.trim().split('\n').pop() || 'Could not read the tracker.'); rows = []; }
  folders = new Map();
  for (const dir of WORKSPACE_DIRS) {
    let list = [];
    try { list = await D.fs.readdir(`${WS}/${dir}`); } catch { /* the folder may not exist yet */ }
    for (const e of list) if (!e.isFile) { const key = e.name.split('_')[0]; if (!folders.has(key)) folders.set(key, `${WS}/${dir}/${e.name}`); }
  }
  paint();
};

// ---------- runs ----------
const feed = (r, k, text) => { r.feed.push({ k, text: String(text).slice(0, 700), t: Date.now() }); if (r.feed.length > 500) r.feed.shift(); };
const send = (r, obj) => { if (r.proc) r.proc.stdin.write(`${JSON.stringify(obj)}\n`); };
const notify = body => { if (!document.hasFocus()) D.notification?.show({ body }).catch(() => {}); };
const ingest = (r, e) => {
  switch (e.type) {
    case 'hello':
      if (e.protocol !== PROTOCOL) { clash = true; feed(r, 'error', 'This app and the plugin speak different versions. Run /ohmyjob:publish-app and click Allow again.'); send(r, { type: 'stop' }); }
      break;
    case 'you': feed(r, 'you', e.text); break;
    case 'say': feed(r, 'say', e.text); break;
    case 'detail': feed(r, 'detail', e.text); break;
    case 'task': {
      const t = r.tasks.get(e.id) || { label: '', kind: '' };
      r.tasks.set(e.id, { ...t, ...(e.state === 'started' ? { kind: e.kind || '', label: e.label || '', state: 'running' } : { state: e.state }) });
      break;
    }
    case 'report': r.report = e.text; break;
    case 'error': feed(r, 'error', e.text); break;
    case 'limits': limits[e.window] = e; break;
    case 'question': r.cards.push({ kind: 'question', id: e.id, questions: e.questions || [] }); notify(`${r.title} has a question for you`); break;
    case 'approval': r.cards.push({ kind: 'approval', id: e.id, tool: e.tool, input: e.input }); notify(`${r.title} needs your approval`); break;
    case 'resolved': r.cards = r.cards.filter(c => c.id !== e.id); break;
    case 'blocked': blocked = true; break;
    case 'result': r.status = e.stopped ? 'stopped' : e.ok ? 'done' : 'failed'; break;
    default: break; // cost and the like: the app shows no dollar cost
  }
};
const startRun = (command, args = '') => {
  if (!COMMANDS.includes(command)) return;
  if (live) { toast(`${live.title} is still running. Stop it first.`); return; }
  const r = { id: Date.now(), cmd: command, title: command, started: Date.now(), status: 'running', feed: [], tasks: new Map(), cards: [], report: '', proc: null };
  const argv = [`${plugin.dir}/scripts/runner.py`, ROOT, command, '--cli-path', cli, ...(args ? [`--args=${args}`] : [])];
  const p = D.childProcess.spawn(py, argv, { cwd: ROOT });
  r.proc = p; live = sel = r; runs.unshift(r);
  const f1 = spawnLines(p, l => {
    try { ingest(r, JSON.parse(l)); } catch { feed(r, 'detail', l); }
    paint();
  });
  const f2 = spawnLines({ stdout: p.stderr, }, l => { feed(r, 'detail', l); });
  p.on('error', e => { feed(r, 'error', e.message); Object.assign(r, { status: 'failed', ended: Date.now(), proc: null, cards: [] }); live = null; paint(); });
  p.on('close', code => {
    f1(); f2();
    if (r.status === 'running') r.status = code === 0 ? 'done' : 'failed';
    Object.assign(r, { ended: Date.now(), proc: null, cards: [] });
    live = null;
    notify(`${r.title}: ${r.status}`);
    if (r.status !== 'stopped') loadTracker(); else paint();
  });
  location.hash = 'activity';
  paint();
};
const stopRun = r => {
  if (!r?.proc) return;
  send(r, { type: 'stop' });
  setTimeout(() => { if (r.proc) r.proc.kill?.(); }, 15000); // last resort; the runner stops through interrupt and disconnect
};

// ---------- painting ----------
const needsYou = () => rows.filter(r => YOU.has(r.Status)).length + runs.reduce((n, r) => n + r.cards.length, 0);
const paint = () => {
  renderBanners(); renderLimits(); renderSide();
  if (page === 'overview') renderOverview();
  if (page === 'activity') renderActivity();
  if (page === 'jobs') renderJobs();
};
const renderSide = () => {
  const n = needsYou();
  $('#n-you').textContent = n || '';
  $('#n-live').textContent = live ? '●' : '';
  D.app.dock.setBadge(n ? String(n) : '').catch(() => {});
};
const setIf = (el, html) => { if (el._h !== html) { el._h = html; el.innerHTML = html; } };
const renderBanners = () => {
  const stale = clash || (plugin && APP_VERSION !== plugin.version);
  setIf($('#banners'), [
    stale ? `<div class="banner"><span>${esc(REPUBLISH_TEXT)}</span></div>` : '',
    blocked ? `<div class="banner"><span>${esc(BLOCKED_TEXT)}</span><a class="btn" href="${esc(DISCLAIMER)}" target="_blank" rel="noopener">Read the disclaimer section</a></div>` : '',
    !notifOk ? '<div class="banner"><span>Allow notifications to hear when a run needs you.</span><button data-notif="1">Allow notifications</button></div>' : '',
    !plugin ? '<div class="banner"><span>The ohmyjob plugin is not installed in ~/JobSearch. Run the first-install prompt from the README.</span></div>' : '',
    plugin && !py ? '<div class="banner"><span>ohmyjob is not set up in this folder yet. Run /ohmyjob:setup in Claude Code (guided setup in the app comes with a later version).</span></div>' : '',
  ].join(''));
};
const renderLimits = () => setIf($('#limits'), Object.values(limits).map(l => {
  let u = l.utilization == null ? null : Number(l.utilization);
  if (!Number.isFinite(u)) u = null; else if (u <= 1) u *= 100;
  const at = l.resets_at ? new Date(l.resets_at < 1e12 ? l.resets_at * 1000 : l.resets_at) : null;
  const label = String(l.window || 'limit').replace(/_/g, ' ');
  return `<div class="lim${u >= 80 ? ' hi' : ''}" style="--p:${u ?? 0}%"><span>${esc(label)}</span><b>${u === null ? esc(l.status || '') : `${Math.round(u)}%`}</b><i></i>${at ? `<span>resets ${esc(at.toLocaleString())}</span>` : ''}</div>`;
}).join(''));
const counts = () => { const c = {}; for (const r of rows) c[r.Status] = (c[r.Status] || 0) + 1; return c; };
const renderOverview = () => {
  const c = counts(), n = needsYou();
  $('#o-title').textContent = !rows.length ? 'No jobs yet' : n ? `${n} need${n === 1 ? 's' : ''} you` : `${rows.length} jobs in the pipeline`;
  $('#o-sub').textContent = readAt ? `Tracker read at ${readAt}.` : '';
  const ready = plugin && py;
  setIf($('#line'), STATIONS.map(([status, name, cmd, note]) => {
    const k = c[status] || 0;
    return `<div class="st ${YOU.has(status) ? 'you ' : ''}${k ? 'has' : 'zero'}"><span class="c">${k}</span><span class="o"></span><button class="nm" data-st="${esc(status)}">${esc(name)}</button><small>${esc(note)}</small>${cmd ? `<button class="go" data-run="${cmd}" ${ready && !live && !clash ? '' : 'disabled'}>${esc(cmd)}</button>` : ''}</div>`;
  }).join(''));
  setIf($('#o-live'), live
    ? `<h2>Running now</h2><p><b>${esc(live.title)}</b> <span class="chip running">running</span></p><p class="sub">${esc(live.feed.filter(f => f.k !== 'detail').at(-1)?.text || '')}</p><button data-open="${live.id}">Open</button>`
    : '<h2>Nothing running</h2><p class="sub">Start a step from the line above.</p>');
  setIf($('#o-runs'), runs.slice(0, 8).map(r => runLine(r)).join('') || '<p class="empty">No runs yet.</p>');
};
const runLine = r => `<button data-open="${r.id}"><span class="chip ${r.status}">${esc(r.status)}</span><b>${esc(r.title)}</b><span class="wh">${clock(r.started)}</span></button>`;
const cardHtml = c => {
  if (c.kind === 'approval') {
    return `<div class="card q ap" data-card="${esc(c.id)}"><h2>Claude wants to use ${esc(c.tool)}</h2><pre>${esc(JSON.stringify(c.input, null, 2))}</pre><div class="btns"><button class="go" data-reply="${esc(c.id)}" data-allow="1">Approve</button><button class="warn" data-reply="${esc(c.id)}">Deny</button></div></div>`;
  }
  const qs = c.questions.map((q, i) => {
    const kind = q.multiSelect ? 'checkbox' : 'radio';
    return `<fieldset data-q="${i}"><legend>${esc(q.header ? `${q.header}: ` : '')}${esc(q.question)}</legend>${(q.options || []).map(o => `<label><input type="${kind}" name="q${i}" value="${esc(o.label)}"><span>${esc(o.label)}${o.description ? `<small>${esc(o.description)}</small>` : ''}</span></label>`).join('')}<input type="text" placeholder="Other (type your own answer)" aria-label="Other"></fieldset>`;
  }).join('');
  return `<div class="card q" data-card="${esc(c.id)}"><h2>Claude asks</h2>${qs}<div class="btns"><button class="go" data-answer="${esc(c.id)}">Send</button><button data-answer="${esc(c.id)}" data-skip="1">Refuse to answer</button></div></div>`;
};
const renderActivity = () => {
  setIf($('#a-list'), runs.map(r => `<button data-open="${r.id}" aria-current="${r === sel}"><span class="chip ${r.status}">${esc(r.status)}</span><b>${esc(r.title)}</b><span class="wh">${clock(r.started)}</span></button>`).join('') || '<p class="empty">No runs yet.</p>');
  const r = sel;
  if (!r) { setIf($('#a-head'), ''); setIf($('#a-cards'), ''); setIf($('#a-body'), ''); return; }
  setIf($('#a-head'), `<h2>${esc(r.title)} <span class="chip ${r.status}">${esc(r.status)}</span> ${r.proc ? '<button class="warn" data-stop="1">Stop</button>' : ''}</h2>`);
  const key = `${r.id}:${r.cards.map(c => c.id).join(',')}`; // cards re-render only when they change: typed text survives
  if (key !== cardsKey) { cardsKey = key; $('#a-cards').innerHTML = r.cards.map(cardHtml).join(''); }
  const tasks = [...r.tasks.values()];
  setIf($('#a-body'), `${tasks.length ? `<div><h2>Workers</h2><div class="wk">${tasks.map(t => `<div class="w ${esc(t.state)}"><b>${esc(t.kind || 'worker')}</b><small>${esc(t.label)}</small><small>${esc(t.state)}</small></div>`).join('')}</div></div>` : ''}${r.report ? `<div class="report"><pre>${esc(r.report)}</pre></div>` : ''}<ul class="feed">${r.feed.map(f => `<li class="k-${esc(f.k)}">${esc(f.text)}</li>`).join('')}</ul>`);
};
const renderJobs = () => {
  const c = counts(), q = $('#j-q').value.trim().toLowerCase();
  $('#j-sub').textContent = `${rows.length} jobs${readAt ? `, read at ${readAt}` : ''}.`;
  setIf($('#j-chips'), ['All', ...STATIONS.map(s => s[0]), 'Skipped-LowFit', 'Resume Failed', 'Deleted'].map(s => `<button data-f="${esc(s)}" aria-pressed="${s === jf}">${esc(s)}${s === 'All' ? '' : ` ${c[s] || 0}`}</button>`).join(''));
  const list = rows.filter(r => (jf === 'All' || r.Status === jf) && (!q || [r.Company, r['Job Title'], r.Location].join(' ').toLowerCase().includes(q)));
  jpage = Math.max(0, Math.min(jpage, Math.ceil(list.length / PAGE) - 1));
  const shown = list.slice(jpage * PAGE, (jpage + 1) * PAGE);
  setIf($('#j-rows'), shown.map(r => `<tr data-k="${esc(r._key)}"><td>${esc(r.Status)}</td><td><b>${esc(r.Company)}</b></td><td>${esc(r['Job Title'])}</td><td>${esc(r.Location)}</td><td>${esc(r['Match Score'])}</td><td>${esc(String(r['Date Found'] || '').slice(0, 10))}</td></tr>`).join('') || '<tr><td colspan="6" class="empty">No jobs.</td></tr>');
  $('#j-cnt').textContent = `${list.length} shown`;
  $('#j-prev').disabled = jpage <= 0; $('#j-next').disabled = (jpage + 1) * PAGE >= list.length;
};
const renderPanel = async () => {
  const p = $('#panel');
  if (!job) { p.hidden = true; return; }
  p.hidden = false;
  const dir = folders.get(job._key);
  let files = [];
  if (dir) { try { files = (await D.fs.readdir(dir)).filter(e => e.isFile).map(e => e.name); } catch { /* folder gone */ } }
  p.innerHTML = `<button data-close="1">Close</button><h2>${esc(job.Company)}</h2><p class="sub">${esc(job['Job Title'])}</p><dl class="kv"><dt>Status</dt><dd>${esc(job.Status)}</dd><dt>Location</dt><dd>${esc(job.Location)}</dd><dt>Score</dt><dd>${esc(job['Match Score'])}</dd><dt>Source</dt><dd>${esc(job.Source)}</dd><dt>Found</dt><dd>${esc(String(job['Date Found'] || '').slice(0, 10))}</dd></dl>${job.Notes ? `<h2>Notes</h2><pre class="notes">${esc(job.Notes)}</pre>` : ''}<h2>Files</h2>${dir ? `<div class="btns"><button data-open-path="${esc(dir)}">Open the folder</button>${files.map(f => `<button data-open-path="${esc(`${dir}/${f}`)}">${esc(f)}</button>`).join('')}</div>` : '<p class="sub">No folder for this job.</p>'}${/^https?:\/\//.test(job['Job URL']) ? `<p><a class="btn" href="${esc(job['Job URL'])}" target="_blank" rel="noopener">Open the posting</a></p>` : ''}`;
};

// ---------- events ----------
document.addEventListener('click', e => {
  const b = e.target.closest('button, a.nav, tr[data-k]');
  if (!b) return;
  const d = b.dataset;
  if (d.run) startRun(d.run, d.run === 'apply-jobs' ? $('#o-args').value.trim() : '');
  else if (d.st) { jf = d.st; jpage = 0; location.hash = 'jobs'; }
  else if (d.f) { jf = d.f; jpage = 0; renderJobs(); }
  else if (d.k) { job = rows.find(r => String(r._key) === d.k) || null; renderPanel(); }
  else if (d.close) { job = null; renderPanel(); }
  else if (d.open) { sel = runs.find(r => String(r.id) === d.open) || sel; cardsKey = ''; location.hash = 'activity'; paint(); }
  else if (d.stop) stopRun(sel);
  else if (d.notif) { D.permissions.request(['notifications']).then(x => { notifOk = x.notifications === 'granted'; paint(); }).catch(() => {}); }
  else if (d.reply) { send(sel, { type: 'reply', id: d.reply, allow: d.allow === '1' }); }
  else if (d.answer) {
    const card = b.closest('[data-card]'), r = sel, c = r.cards.find(x => x.id === d.answer);
    if (d.skip) { send(r, { type: 'answer', id: d.answer, answers: null }); return; }
    const answers = {};
    $$('fieldset', card).forEach((fs, i) => {
      const other = $('input[type=text]', fs).value.trim(), picked = $$('input:checked', fs).map(x => x.value);
      answers[c.questions[i].question] = other || picked.join(', ');
    });
    send(r, { type: 'answer', id: d.answer, answers });
  }
  else if (d.openPath) D.shell.openPath(d.openPath).catch(err => toast(err.message));
});
$('#j-q').addEventListener('input', () => { jpage = 0; renderJobs(); });
$('#j-prev').onclick = () => { jpage--; renderJobs(); };
$('#j-next').onclick = () => { jpage++; renderJobs(); };
const route = () => {
  page = ['overview', 'activity', 'jobs'].includes(location.hash.slice(1)) ? location.hash.slice(1) : 'overview';
  $$('.page').forEach(p => p.classList.toggle('on', p.id === `pg-${page}`));
  $$('a.nav').forEach(a => a.setAttribute('aria-current', a.dataset.go === page ? 'page' : 'false'));
  paint();
};
window.addEventListener('hashchange', route);
window.addEventListener('beforeunload', () => runs.forEach(r => r.proc?.kill?.()));

// ---------- boot ----------
const gate = (msg, btn, fn) => { $('#gatemsg').textContent = msg; const g = $('#gatebtn'); g.hidden = !btn; if (btn) { g.textContent = btn; g.onclick = fn; } };
const start = async () => {
  $('#gate').hidden = true; $('#app').hidden = false;
  home = norm(await D.os.homedir());
  WIN = /^[A-Za-z]:/.test(home);
  ROOT = `${home}/JobSearch`; WS = `${ROOT}/ohmyjob`;
  // The native installer's claude. On Windows an executable, never a .cmd or .bat (a plain spawn refuses those).
  cli = `${home}/.local/bin/claude${WIN ? '.exe' : ''}`;
  plugin = await findPlugin();
  py = await findPython();
  route();
  await loadTracker();
};
(async () => {
  D = await window.claude?.use?.('desktop');
  if (!D?.fs) {
    const st = await D?.install?.state().catch(() => 'unavailable');
    if (st === 'available') gate('ohmyjob runs your job-search commands, so it works only as a desktop app.', 'Install as app', () => D.install.request().then(() => location.reload()));
    else if (st === 'installed' && D.install.open) gate('The app is installed on this computer.', 'Open app', () => D.install.open());
    else gate('This page works only in its desktop app. Install it from the Claude desktop app, then open it from your apps.');
    return;
  }
  D.window.setOptions({ titleBarStyle: 'hiddenInset', width: 1200, height: 860, minWidth: 720, minHeight: 560 }).catch(() => {});
  const s = await D.permissions.state('full-access').catch(() => 'unavailable');
  if (s === 'granted') {
    notifOk = (await D.permissions.state('notifications').catch(() => 'granted')) === 'granted';
    start();
    return;
  }
  if (s === 'prompt') {
    gate('ohmyjob needs full access to start your commands and read the tracker in your JobSearch folder.', 'Allow access', async () => {
      const r = await D.permissions.request(['full-access', 'notifications']).catch(() => ({}));
      if (r['full-access'] === 'granted') start(); else gate('Access was not allowed. The app cannot run without it.', 'Open permissions', () => D.permissions.manage().then(() => location.reload()));
    });
    return;
  }
  if (s === 'denied') { gate('Full access is turned off for this app.', 'Open permissions', () => D.permissions.manage().then(() => location.reload())); return; }
  gate('Full access is not available in this window yet. Reopen the app in a moment.');
})();
}
