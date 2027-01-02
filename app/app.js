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
const STATIONS = [ // [status, name, colour of its dot when it has jobs]
  ['Found', 'Found', 'blue'], ['Matched', 'Matched', 'blue'], ['Resume Built', 'Resume built', 'blue'],
  ['Needs Attention', 'Needs you', 'amber'], ['Pending Review', 'Pending review', 'amber'], ['Submitted', 'Submitted', 'green'],
];
const YOU = new Set(['Needs Attention', 'Pending Review']);
const COMMANDS = ['find-jobs', 'prep-jobs', 'apply-jobs', 'continue-applying', 'reconcile', 'master-resume'];
const NEEDS_CHROME = ['apply-jobs', 'continue-applying'];
const NAMES = { // what the person reads; ids, hashes and command names stay
  'find-jobs': 'Find jobs', 'prep-jobs': 'Screen and build resumes', 'apply-jobs': 'Fill applications',
  'continue-applying': 'Continue fixed applications', reconcile: 'Close this round', 'master-resume': 'Draft master resume',
  'check-chrome': 'Check Chrome',
};
const LIMITS = { five_hour: '5-hour limit', seven_day: 'Weekly limit' };
const BOARDS = { linkedin: 'LinkedIn', freehire: 'freehire', indeed: 'Indeed', glassdoor: 'Glassdoor', google: 'Google', zip_recruiter: 'ZipRecruiter', hellowork: 'HelloWork', bayt: 'Bayt', naukri: 'Naukri', bdjobs: 'BDJobs' };
const JOB_TYPES = { fulltime: 'Full-time', parttime: 'Part-time', contract: 'Contract', temporary: 'Temporary', internship: 'Internship', perdiem: 'Per diem', volunteer: 'Volunteer', other: 'Other' };
const STATUS_NAMES = { 'Resume Built': 'Resume built', 'Resume Failed': 'Resume failed', 'Needs Attention': 'Needs you', 'Pending Review': 'Pending review', 'Skipped-LowFit': 'Not a fit' };
const LIMIT_STATUS = { allowed_warning: 'Close to the limit', rejected: 'Limit reached' };
const MIN_CLI = [2, 1, 306]; // the runner needs it
const PROTECTED = ['Desktop', 'Documents', 'Downloads', 'Library/Mobile Documents']; // under home; the last is iCloud Drive
const REQUIRED_SECTIONS = ['Fit Preferences', 'Resume', 'Follow Up Questions']; // Profile.md's level-1 sections that must be filled
const PAGE = 100;
const TABS = { // every tracker status is in exactly one; a blank or hand-typed one shows in the first
  'In progress': ['Found', 'Matched', 'Resume Built', 'Resume Failed'], 'Needs you': ['Needs Attention', 'Pending Review'],
  Submitted: ['Submitted'], 'Not pursued': ['Skipped-LowFit', 'Deleted'],
};
const TONES = { Found: 'blue', Matched: 'blue', 'Resume Built': 'blue', 'Resume Failed': 'red', 'Needs Attention': 'amber', 'Pending Review': 'amber', Submitted: 'green' };
const tabOf = status => Object.keys(TABS).find(t => TABS[t].includes(status)) || 'In progress';
const RUNNING = {
  'find-jobs': 'Searching for jobs', 'prep-jobs': 'Screening jobs and building resumes', 'apply-jobs': 'Filling applications',
  'continue-applying': 'Continuing your fixed applications', 'master-resume': 'Drafting your master resume', 'check-chrome': 'Checking Chrome',
};
const SETUP_STEPS = ['Using your Claude plan', 'Job-search folder', 'Claude Code and Git', 'Sign in', 'One-time installs', 'Your details'];
const CLOSED = new Set(['Skipped-LowFit', 'Submitted', 'Deleted']); // not open
const PREP_PILL = { Matched: ['blue', 'Building resume'], 'Resume Built': ['green', 'Resume ready'], 'Resume Failed': ['red', 'Resume failed'], 'Skipped-LowFit': ['', 'Not a fit'], Deleted: ['', 'Closed or duplicate'] };
const BOARD_STATE = { waiting: ['', 'Waiting'], searching: ['blue', 'Searching'], done: ['green', 'Done'], failed: ['red', 'Failed'] };
const FORM_STATE = { filling: ['blue', 'Filling the form'], you: ['amber', 'Needs you'], filled: ['green', 'Form filled'], closed: ['', 'Job closed'], waiting: ['', 'Waiting'] }; // in the order of the rows
// what to do for a blocked job, by what follows "Needs Attention, " (and "blocked: ") in its last note
const BLOCKERS = {
  CAPTCHA: 'Solve the CAPTCHA.', ACCOUNT_WALL: 'Sign in, or create your account on the site.',
  GOOGLE_NO_REF: 'Sign in with Google by hand.', GOOGLE_MISSED: 'Sign in with Google by hand.',
  NOT_ACCESSIBLE: 'The form cannot be read. Fill it in by hand.', LOAD_FAIL: 'The page did not load. Reload it.',
  NO_APPLY_CONTROL: 'No apply button was found. Read the posting for another way to apply.',
  UPLOAD_HANG: 'The resume upload got stuck. Attach the resume by hand.',
  FILL_REVIEW: 'Your profile does not back up some of the answers. Check them.',
  STALLED: 'The form is only partly filled. Finish it by hand.', TIMEOUT: 'The form is only partly filled. Finish it by hand.',
  OTHER: 'The form is only partly filled. Finish it by hand.',
  'questions for the candidate': 'It needs an answer from you. Continue fixed applications asks again.',
  'already submitted': 'The site says this application is already in. Check it.',
  ALARM: 'The page shows a submission message. Check now whether it was sent.',
  FAIL: 'The checks failed. Look the form over before you submit it.',
};
// ---------- search settings ----------
const RECENCY = { 1: '24 hours', 3: '3 days', 7: '7 days', 30: '30 days', 0: 'Any time' };
const LEVELS = ['Intern', 'Junior', 'Senior', 'Lead', 'Director'];
const LANGUAGES = [
  'ar', 'ast', 'bg', 'ca', 'cs', 'cy', 'da', 'de', 'el', 'en', 'enm', 'eo', 'es', 'et', 'fa', 'fi', 'fr', 'ga', 'gd', 'gl', 'grc', 'gv', 'hbs', 'he',
  'hi', 'hu', 'hy', 'id', 'is', 'it', 'ka', 'la', 'lb', 'lt', 'lv', 'mk', 'ml', 'ms', 'nb', 'nl', 'nn', 'pl', 'pt', 'ro', 'ru', 'se', 'sk', 'sl',
  'sq', 'sv', 'sw', 'tl', 'tr', 'uk',
];
const languageName = code => { try { return new Intl.DisplayNames(['en'], { type: 'language' }).of(low(code)); } catch { return code; } };
const SEARCH_DEFAULTS = { // the engine's, shown for a key the file does not have
  sources: ['linkedin'], search_query: [], location: '', country: '', recency_days: 1, results_per_term: 30,
  employment_types: ['fulltime', 'parttime', 'contract'], exclude_companies: [], exclude_seniority_level: [],
  filter_title_terms: [], title_filter: 'strict', languages: ['en'], uk_sponsor_only: false,
};
const COUNTRIES = [
  'argentina', 'australia', 'austria', 'bahrain', 'belgium', 'brazil', 'canada', 'chile', 'china', 'colombia', 'costa rica',
  'czech republic', 'denmark', 'ecuador', 'egypt', 'finland', 'france', 'germany', 'greece', 'hong kong', 'hungary', 'india',
  'indonesia', 'ireland', 'israel', 'italy', 'japan', 'kuwait', 'luxembourg', 'malaysia', 'mexico', 'morocco', 'netherlands',
  'new zealand', 'nigeria', 'norway', 'oman', 'pakistan', 'panama', 'peru', 'philippines', 'poland', 'portugal', 'qatar',
  'romania', 'saudi arabia', 'singapore', 'south africa', 'south korea', 'spain', 'sweden', 'switzerland', 'taiwan',
  'thailand', 'türkiye', 'ukraine', 'united arab emirates', 'uk', 'usa', 'uruguay', 'venezuela', 'vietnam',
];
const COUNTRY_ALIASES = { czechia: 'czech republic', turkey: 'türkiye', uae: 'united arab emirates', 'united kingdom': 'uk', us: 'usa', 'united states': 'usa' };
const COUNTRY_NAMES = { uk: 'United Kingdom', usa: 'United States' };
const low = v => String(v ?? '').trim().toLowerCase();
const countryKey = v => COUNTRY_ALIASES[low(v)] || low(v);
const countryName = k => COUNTRY_NAMES[k] || k.replace(/(^| )\p{L}/gu, c => c.toUpperCase());
const list = v => Array.isArray(v) ? v : [];
// "City, Country", without the country a second time when the city already ends with it
const placeOf = (city, country) => [city, country && countryKey(city.split(',').at(-1)) !== country ? countryName(country) : ''].filter(Boolean).join(', ');
const whereOf = s => { // location is "City, Country": split off the country for the two controls
  const key = countryKey(s.country), parts = String(s.location || '').split(',').map(x => x.trim()), tail = countryKey(parts.at(-1));
  if (COUNTRIES.includes(tail) && (!key || tail === key)) return { city: parts.slice(0, -1).join(', '), country: tail };
  return { city: String(s.location || '').trim(), country: key };
};
const andList = a => a.length < 2 ? a.join('') : `${a.slice(0, -1).join(', ')} and ${a.at(-1)}`;
const searchText = s => {
  const titles = list(s.search_query);
  if (!titles.length) return 'Add a job title to start a search.';
  const boards = list(s.sources).map(b => BOARDS[low(b)] || b), { city, country } = whereOf(s);
  const place = placeOf(city, country);
  const days = Number(s.recency_days), types = list(s.employment_types).map(t => (JOB_TYPES[low(t)] || t).toLowerCase());
  return `Searches ${boards.join(', then ')}${boards.length > 1 ? ',' : ''} for ${andList(titles)}${place ? ` in ${place}` : ''}. Posted ${days === 0 ? 'at any time' : days === 1 ? 'in the last 24 hours' : `in the last ${days} days`}, ${types.length ? `${andList(types)} only` : 'all job types'}.`;
};

let D = null, home = '', ROOT = '', WS = '', WIN = false;
let plugin = null, py = '', cli = '', bash = '', installs = [];
let S = { steps: [], loaded: false, busy: '', ask: '', msg: '', chromeMsg: '', ticks: {}, chrome: '', cfg: null, history: [] };
let rows = [], folders = new Map(), readAt = '';
let runs = [], live = null, last = null, starting = false;
let chosen = ''; // the step the person picked under "Also ready"; a click starts nothing
const fill = { mode: 'all', picked: new Set() };
let edits = {}, typed = {}; // the search form's draft: only the keys the person changed, and what the text fields hold
let round = null; // Close this round while it is open: { choice: Map(key -> s|n|d), view, plan, err }
let trackerErr = '', reading = null, queued = null;
let limits = {}, blocked = false, clash = false, notifOk = true;
let jtab = '', jstatus = '', jpage = 0, job = null, page = '';
const marked = new Set(); // keys of the jobs ticked in the Jobs list
let jpicked = []; // the ticked jobs of the current list, all its pages
let gone = null; // a delete while it asks or works: { jobs, view: 'confirm'|'busy'|'error', head, lines }
let fileItems = [], editFile = '', editErr = '';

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
  const all = Object.entries(rec.plugins || {}).filter(([k]) => k.startsWith('ohmyjob@')).flatMap(([k, v]) => v.map(e => ({ ...e, key: k })));
  installs = all.filter(e => e.scope === 'project').map(e => norm(e.projectPath));
  const mine = all.find(e => e.scope === 'project' && norm(e.projectPath).toLowerCase() === ROOT.toLowerCase()) || all.find(e => e.scope === 'user');
  if (!mine) return null;
  let version = mine.version;
  try { version = JSON.parse(await readText(`${mine.installPath}/.claude-plugin/plugin.json`)).version || version; } catch { /* keep the recorded one */ }
  // the plugin's data folder (${CLAUDE_PLUGIN_DATA}) is plugins/data/<plugin>-<marketplace>
  const [name, market] = mine.key.split('@');
  return { dir: norm(mine.installPath), version, data: `${home}/.claude/plugins/data/${`${name}-${market}`.replace(/[^A-Za-z0-9_-]/g, '-')}` };
};
// bootstrap writes OHMYJOB_PY, OHMYJOB_UV and OHMYJOB_DATA into the workspace's env.sh as POSIX paths;
// on Windows /c/Users/x becomes C:/Users/x for a plain spawn
const winPath = v => (WIN ? v.replace(/^\/([A-Za-z])(?=\/|$)/, (_, d) => `${d.toUpperCase()}:`) : v);
const readEnv = async () => {
  const text = await readText(`${WS}/.ohmyjob/env.sh`), get = k => (new RegExp(`^${k}='([^']*)'`, 'm').exec(text) || [])[1] || '';
  return { py: winPath(get('OHMYJOB_PY')), uv: get('OHMYJOB_UV'), data: get('OHMYJOB_DATA') };
};
const findPython = async () => (await readEnv()).py;

// ---------- tracker ----------
const readTracker = async () => {
  if (!plugin || !py) { paint(); return false; }
  const r = await exec(py, [`${plugin.dir}/scripts/tracker_json.py`], { cwd: WS });
  let next = null;
  try { next = JSON.parse(r.stdout); } catch { /* an ohmyjob: line or a traceback */ }
  if (!Array.isArray(next)) { // keep the last good rows: an unreadable tracker is not an empty one
    trackerErr = (r.stdout.trim() || r.stderr.trim()).split('\n').pop().replace(/^ohmyjob: /, '') || `exit ${r.code}`;
    paint();
    return false;
  }
  const found = new Map();
  for (const dir of WORKSPACE_DIRS) {
    for (const e of await ls(`${WS}/${dir}`)) if (!e.isFile) { const key = e.name.split('_')[0]; if (!found.has(key)) found.set(key, `${WS}/${dir}/${e.name}`); }
  }
  rows = next; folders = found; readAt = clock(Date.now()); trackerErr = '';
  if (live?.changed && live.before) for (const x of rows) { // the jobs of a screening run, oldest change first
    const key = String(x._key);
    if (live.seen.get(key) !== x.Status) { live.changed.delete(key); if (x.Status !== 'Found') live.changed.add(key); }
    live.seen.set(key, x.Status);
  }
  paint();
  return true;
};
// one read at a time; a call during a read gets a new one after it, never the older answer
const loadTracker = () => {
  if (reading) return (queued ||= reading.catch(() => {}).then(() => { queued = null; return loadTracker(); }));
  return (reading = readTracker().finally(() => { reading = null; }));
};

// ---------- runs ----------
const feed = (r, k, text) => { r.feed.push({ k, text: String(text).slice(0, k === 'say' ? 8000 : 700) }); if (r.feed.length > 500) r.feed.shift(); };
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
    case 'error': feed(r, 'error', e.text); break;
    case 'limits': limits[e.window] = e; break;
    case 'question': r.cards.push({ kind: 'question', id: e.id, questions: e.questions || [] }); notify(`${r.title} has a question for you`); break;
    case 'approval': r.cards.push({ kind: 'approval', id: e.id, tool: e.tool, input: e.input }); notify(`${r.title} needs your approval`); break;
    case 'resolved': r.cards = r.cards.filter(c => c.id !== e.id); break;
    case 'blocked': blocked = true; break;
    case 'result': r.status = e.stopped ? 'stopped' : e.ok ? 'done' : 'failed'; break;
    default: break; // cost, the dollar report and the worker tasks: the app shows neither
  }
};
const startRun = async (command, args = '') => {
  const check = command === 'check-chrome'; // the Settings page's Check Chrome: a tiny session, not a command
  if (!check && !COMMANDS.includes(command)) return;
  const why = check ? (S.core ? '' : 'Finish the install steps first.') : lockReason(command);
  if (why) { toast(why); return; }
  if (live) { toast(`${live.title} is still running. Stop it first.`); return; }
  if (starting || round?.view === 'busy' || gone?.view === 'busy') return;
  if (!check) round = null; // Check Chrome changes no job: the answers wait behind its card
  starting = true; paint();
  // the tracker as it is before the run, for its results; null when it cannot be read: the result is then unknown, not 0
  let before = null;
  try { before = !check && command !== 'master-resume' && await loadTracker() ? snap() : null; } finally { starting = false; }
  const r = { id: Date.now(), cmd: command, title: NAMES[command], started: Date.now(), status: 'running', feed: [], cards: [], before, result: null, proc: null, ticks: 0 };
  if (command === 'prep-jobs' && before) Object.assign(r, { changed: new Set(), seen: new Map([...before].map(([k, v]) => [k, v.s])) });
  const argv = [`${plugin.dir}/scripts/runner.py`, ROOT, command, '--cli-path', cli, ...(args ? [`--args=${args}`] : [])];
  let p;
  try { p = D.childProcess.spawn(py, argv, { cwd: ROOT }); } catch (e) { toast(e.message); paint(); return; }
  r.proc = p; live = r; chosen = ''; runs.unshift(r);
  const f1 = spawnLines(p, l => {
    try { ingest(r, JSON.parse(l)); } catch { feed(r, 'detail', l); }
    paint();
  });
  const f2 = spawnLines({ stdout: p.stderr, }, l => { feed(r, 'detail', l); });
  const end = status => {
    if (r.ended) return;
    Object.assign(r, { status, ended: Date.now(), proc: null, cards: [] });
    live = null;
    if (check) { paint(); afterChromeCheck(r); } else finishRun(r);
  };
  p.on('error', e => { feed(r, 'error', e.message); end('failed'); });
  p.on('close', code => { f1(); f2(); end(r.status !== 'running' ? r.status : r.stopping ? 'stopped' : code === 0 ? 'done' : 'failed'); });
  paint();
};
const stopRun = r => {
  if (!r?.proc) return;
  r.asking = false; r.stopping = true;
  send(r, { type: 'stop' });
  setTimeout(() => { if (r.proc) r.proc.kill?.(); }, 15000); // last resort; the runner stops through interrupt and disconnect
  paint();
};

// ---------- close this round ----------
// No runner: the app calls reconcile.py with the person's answers, a dry run first, then the apply of that very plan
const ASKED = ['Pending Review', 'Needs Attention']; // the jobs of the list, and those All submitted and All dropped answer for
const IN_ROUND = [...ASKED, 'Resume Built'];
const roundKeys = answer => rows.filter(x => IN_ROUND.includes(x.Status) && round.choice.get(String(x._key)) === answer).map(x => String(x._key)).filter(k => /^\d+$/.test(k)).join(',');
// an engine script that answers with one JSON object, or with the last line of its error
const runJson = async (script, args) => {
  const r = await exec(py, [`${plugin.dir}/scripts/${script}`, ...args], { cwd: WS });
  try { return { json: JSON.parse(r.stdout) }; } catch { return { err: (r.stderr.trim() || r.stdout.trim()).split('\n').pop() || `exit ${r.code}` }; }
};
const reconcile = extra => runJson('reconcile.py', ['--json', `--submitted=${roundKeys('s')}`, `--dropped=${roundKeys('d')}`, ...extra]);
const dryRun = async (note = '') => {
  const at = Date.now();
  round.view = 'busy'; paint();
  const { json, err } = await reconcile([]);
  Object.assign(round, json ? { view: 'confirm', plan: json, err: note, at } : { view: 'error', err });
  paint();
};
const applyRound = async () => {
  const at = round.at;
  round.view = 'busy'; paint();
  const { json, err } = await reconcile(['--apply', '--expect', round.plan.digest]);
  if (!json) {
    if (/plan changed/i.test(err)) { await loadTracker(); await dryRun(err); return; }
    Object.assign(round, { view: 'error', err }); paint();
    return;
  }
  if (!json.ok) { Object.assign(round, { view: 'confirm', plan: json, err: '' }); paint(); return; }
  const [s, d, k, gone, odd] = [json.submitted, json.dropped, json.kept, json.missing, json.unresolved].map(x => x.length);
  const headline = !s && d ? `${d} dropped` : `${s} submitted`;
  const detail = [s && d ? `${d} dropped` : '', k ? `${k} not sent yet` : '', gone ? `${gone} deleted with no folder` : '', odd ? `${plural(odd, 'folder')} left unresolved` : ''].filter(Boolean).join(', ');
  round = null;
  last = { id: Date.now(), cmd: 'reconcile', title: NAMES.reconcile, started: at, ended: Date.now(), status: 'done', feed: [], notes: json.warnings, result: { n: s + d, headline, detail } };
  record(last);
  paint();
  await loadTracker();
  notify(`${NAMES.reconcile}: ${headline}`);
};
// reconcile.py writes for a terminal: no FATAL or option name, and the job by name
const roundError = err => /plan changed since the dry run/i.test(err) ? 'Something changed since you looked, so nothing was written. This is the new list.'
  : err.replace(/^FATAL: /, '').replace(/^--(submitted|dropped): /, '').replace(/job key (\d+)/gi, (all, key) => {
    const x = rows.find(r => String(r._key) === key);
    return x ? `${x.Company}, ${x['Job Title']}` : all;
  });
const UNRESOLVED = { 'no-match': 'matches no job', 'ambiguous-row': 'two jobs have this number', 'shared-folder': 'two folders for one job' };
const roundRow = x => `<div class="r one"><span>${esc(x.Company)}, ${esc(x['Job Title'])}<small>${esc(STATUS_NAMES[x.Status] || x.Status)}</small></span><span class="choose" role="radiogroup" aria-label="${esc(x.Company)}">${[['s', 'Submitted'], ['n', 'Not yet'], ['d', 'Dropped']].map(([v, text]) => `<label><input type="radio" name="rc-${esc(x._key)}" data-close-key="${esc(x._key)}" value="${v}" ${(round.choice.get(String(x._key)) || 'n') === v ? 'checked' : ''}>${text}</label>`).join('')}</span></div>`;
const planList = (title, jobs, note = '', tone = '', after = () => '') => jobs.length ? `${title ? `<h3 class="${tone}">${title}</h3>` : ''}${note ? `<p class="${tone}">${note}</p>` : ''}<ul>${jobs.map(j => `<li>${esc(j.company)}, ${esc(j.title)}${after(j)}</li>`).join('')}</ul>` : '';
// the list stays under the dialog, and while the engine works
const roundParts = () => {
  const busy = round.view === 'busy' || gone?.view === 'busy', off = busy ? 'disabled' : ''; // nor while a delete writes
  const asked = rows.filter(x => ASKED.includes(x.Status)), built = rows.filter(x => x.Status === 'Resume Built');
  return [
    stepHead('Close this round', 'Which jobs did you submit?', 'What you leave at Not yet stays as it is.'),
    `<div ${busy ? 'inert' : ''}><div class="list">${asked.map(roundRow).join('') || '<p class="sub">No job waits for your check.</p>'}</div>${built.length ? `<details data-d="built"><summary data-s="built">Jobs with a resume (${built.length}): applied to by hand, or given up</summary>${built.map(roundRow).join('')}</details>` : ''}</div>`,
    `<div class="btns"><button class="go" data-round="check" ${off}>${busy ? 'One moment…' : 'Show what will happen'}</button>${asked.length ? `<button data-round="s" ${off}>All submitted</button><button class="warn" data-round="d" ${off}>All dropped</button>` : ''}<button data-round="cancel" ${off}>Cancel</button></div>`,
  ];
};
// the title, middle and buttons of the dialog: the plan the confirm button writes, or why there is none
const askParts = () => {
  const back = '<button data-round="back" autofocus>Back to the list</button>';
  if (round.view === 'error') return ['<h2>It did not work</h2>', `<p class="bad">${esc(roundError(round.err))}</p>`, `<div class="btns">${back}</div>`];
  const p = round.plan, tidied = p.ok ? p.changes - p.submitted.length - p.dropped.length - p.missing.length : 0, extra = p.questions + p.backups, what = [p.questions ? plural(p.questions, 'question') : '', p.backups ? `${p.backups} undo ${p.backups === 1 ? 'copy' : 'copies'}` : ''].filter(Boolean).join(' and ');
  const needed = p.ok ? p.submitted.filter(j => j.status === 'Needs Attention').length : 0;
  const sends = p.ok && p.submitted.length && !p.dropped.length, drops = p.ok && p.dropped.length && !p.submitted.length;
  const title = sends ? `Mark ${plural(p.submitted.length, 'job')} as submitted?` : drops ? `Drop ${plural(p.dropped.length, 'job')}?` : 'What will happen';
  const yes = sends ? 'Mark as submitted' : drops ? `Drop and delete ${plural(p.dropped.length, 'folder')}` : p.dropped.length ? `Close the round and delete ${plural(p.dropped.length, 'folder')}` : 'Close the round';
  const body = !p.ok ? `<p class="bad">Nothing can be written until this is fixed.</p><ul>${p.problems.map(x => `<li>${esc(x)}</li>`).join('')}</ul>`
    : [
      planList('These become Submitted', p.submitted, needed ? `${needed} of them still needed you. Make sure you sent ${needed === 1 ? 'it' : 'them'}.` : '', '', j => round.choice.get(String(j.key)) === 's' ? '' : ' (its folder is already in Submitted)'),
      tidied > 0 ? `<p>${tidied === 1 ? '1 older job is tidied up: its folder moves to Submitted, or its row gets a note.' : `${tidied} older jobs are tidied up: the folder moves to Submitted, or the row gets a note.`}</p>` : '',
      planList('These are dropped', p.dropped, 'For each, the folder and its resume are deleted for good.', 'bad'),
      planList('These become Deleted: their folder is gone', p.missing),
      planList('These stay open', p.kept),
      extra ? `<p>${esc(what)} ${p.closes_round ? `${extra === 1 ? 'is' : 'are'} cleared as the round closes.` : `${extra === 1 ? 'stays' : 'stay'} until no job is kept open.`}</p>` : '',
      !p.changes && !extra ? '<p>There is nothing to change.</p>' : '',
    ].join('');
  return [
    `<h2>${title}</h2>`,
    `${round.err ? `<p class="bad">${esc(roundError(round.err))}</p>` : ''}${body}${p.unresolved.length ? `<h3>These folders stay as they are</h3><ul>${p.unresolved.map(u => `<li>${esc(u.folder)}: ${esc(UNRESOLVED[u.reason] || u.reason)}</li>`).join('')}</ul>` : ''}${p.warnings.map(w => `<p class="bad">${esc(w)}</p>`).join('')}`,
    `<div class="btns">${p.ok && (p.changes || (p.closes_round && extra)) ? `<button class="${p.dropped.length ? 'warn' : 'go'}" data-round="apply">${yes}</button>` : ''}${back}</div>`,
  ];
};
const roundAct = name => {
  if (name === 'cancel') round = null;
  else if (name === 'back') round.view = 'pick';
  else if (name === 'apply') { if (settled()) applyRound(); return; }
  else { // check, or an answer for every job of the list first
    if (name !== 'check') for (const x of rows) { if (ASKED.includes(x.Status)) round.choice.set(String(x._key), name); }
    dryRun(); return;
  }
  paint();
};

// ---------- delete jobs ----------
const canDelete = r => [...TABS['In progress'], ...TABS['Needs you']].includes(r.Status) && /^\d+$/.test(String(r._key));
const deleteJobs = async () => {
  const keys = gone.jobs.map(r => String(r._key));
  gone.view = 'busy';
  if (round) round.view = 'pick'; // its plan is outdated, and nothing of it may be written meanwhile
  paint();
  let after = null;
  try {
    const { json, err } = await runJson('delete_jobs.py', [keys.join(',')]);
    // still busy: the rows on screen are the old ones until here, and after a refusal they are why it was refused
    await loadTracker();
    if (!json) { after = { view: 'error', head: 'It did not work', lines: [roundError(err)] }; return; }
    for (const k of keys) marked.delete(k);
    if (job && keys.includes(String(job._key))) closePanel();
    if (json.warnings.length) after = { view: 'error', head: keys.length === 1 ? 'The job is deleted, but its folder is left' : 'The jobs are deleted, but a folder is left', lines: json.warnings };
    else toast(`${plural(json.deleted, 'job')} deleted.`);
  } finally { gone = after; paint(); }
};
// the dialog of a delete, in the same three parts as the round's
const goneParts = () => {
  if (gone.view === 'error') return [`<h2>${gone.head}</h2>`, gone.lines.map(l => `<p class="bad">${esc(l)}</p>`).join(''), '<div class="btns"><button data-gone="no" autofocus>Close</button></div>'];
  const n = gone.jobs.length, one = n === 1;
  return [
    `<h2>Delete ${plural(n, 'job')}?</h2>`,
    `${planList('', gone.jobs.map(r => ({ company: r.Company, title: r['Job Title'] })), `${one ? "The job's" : "Each job's"} folder, with its resume if there is one, is deleted for good.`, 'bad')}<p>${one ? 'It moves to Not pursued, and a new search does not bring it back.' : 'They move to Not pursued, and a new search does not bring them back.'}</p>`,
    `<div class="btns"><button class="warn" data-gone="yes">Delete ${plural(n, 'job')}</button><button data-gone="no" autofocus>Cancel</button></div>`,
  ];
};

// ---------- results ----------
const snap = () => new Map(rows.map(x => [String(x._key), { s: x.Status, n: x.Notes || '' }]));
const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;
const NOTHING = { n: 0, headline: 'Nothing changed', detail: '' };
// what a run did, from the tracker: jobs compared by key, never by counts
const results = r => {
  const was = x => r.before.get(String(x._key)), at = (list, s) => list.filter(x => x.Status === s).length;
  if (r.cmd === 'find-jobs') {
    const fresh = rows.filter(x => x.Status === 'Found' && !was(x)), by = {};
    for (const x of fresh) { const b = BOARDS[String(x.Source).toLowerCase()] || x.Source || 'other'; by[b] = (by[b] || 0) + 1; }
    return { n: fresh.length, headline: fresh.length ? plural(fresh.length, 'new job') : 'No new jobs', detail: Object.entries(by).sort((a, b) => b[1] - a[1]).map(([b, n]) => `${n} ${b}`).join(', ') };
  }
  if (r.cmd === 'prep-jobs') {
    const screened = rows.filter(x => was(x)?.s === 'Found' && x.Status !== 'Found');
    const ready = rows.filter(x => x.Status === 'Resume Built' && was(x)?.s !== 'Resume Built').length;
    const failed = rows.filter(x => x.Status === 'Resume Failed' && was(x)?.s !== 'Resume Failed').length;
    if (!screened.length && !ready && !failed) return NOTHING;
    const unfit = at(screened, 'Skipped-LowFit'), gone = at(screened, 'Deleted');
    const detail = [screened.length ? `${screened.length} screened: ${[[screened.length - unfit - gone, 'matched'], [unfit, 'not a fit'], [gone, 'closed or duplicate']].filter(p => p[0]).map(p => p.join(' ')).join(', ')}` : '', failed ? `${plural(failed, 'resume')} failed` : ''].filter(Boolean).join(', ');
    return { n: ready, headline: `${plural(ready, 'resume')} ready`, detail };
  }
  const from = r.cmd === 'apply-jobs' ? 'Resume Built' : 'Needs Attention';
  // a job that is still blocked keeps its status: only its new note shows that the run handled it
  const done = rows.filter(x => was(x)?.s === from && (x.Status !== from || (x.Notes || '') !== was(x).n));
  if (!done.length) return NOTHING;
  const ready = at(done, 'Pending Review');
  const parts = [[ready, 'ready to submit'], [at(done, 'Needs Attention'), at(done, 'Needs Attention') === 1 ? 'needs a fix' : 'need a fix'], [at(done, 'Deleted'), 'closed']].filter(p => p[0]).map(p => p.join(' '));
  return { n: ready, headline: `${ready} ready to submit`, detail: `${done.length} handled${parts.length ? `: ${parts.join(', ')}` : ''}` };
};
const record = r => {
  S.history = [{ step: r.cmd, t: r.ended, ms: r.ended - r.started, outcome: r.status, headline: r.result.headline, detail: r.result.detail }, ...S.history].slice(0, 20);
  saveState();
};
const finishRun = async r => {
  last = r;
  paint();
  if (r.cmd === 'master-resume') {
    await refreshSetup();
    r.result = { n: r.status === 'done' ? 1 : 0, headline: r.status === 'done' ? 'Draft finished' : 'No draft', detail: '' };
  } else {
    r.result = await loadTracker() && r.before ? results(r) : { n: 0, headline: 'Result not known', detail: 'The tracker could not be read.' };
  }
  if (r.status === 'failed' && !r.result.n) r.result = { ...r.result, headline: 'It did not finish' };
  record(r);
  notify(`${r.title}: ${r.result.headline}`);
  paint();
};

// ---------- painting ----------
const needsYou = () => rows.filter(r => YOU.has(r.Status)).length + (live?.cards.length || 0);
const paint = () => {
  const had = document.activeElement !== document.body;
  renderBanners(); renderCards(); renderLimits(); renderSide();
  if (page === 'overview') renderOverview();
  if (page === 'activity') renderActivity();
  if (page === 'jobs') renderJobs();
  if (page === 'setup') renderSetup();
  if (page === 'files') renderFileList();
  renderAsk();
  if (had) keepFocus();
};
// The one dialog: a delete asks or reports on any page, else the check of Close this round, open exactly while the
// Overview's card would show it
let askedAt = 0, asked = null; // when the dialog last opened, and for what
const renderAsk = () => {
  const ask = $('#ask');
  const of = gone && gone.view !== 'busy' ? gone : page === 'overview' && !live && (round?.view === 'confirm' || round?.view === 'error') ? round : null;
  if (!of) { if (ask.open) ask.close(); return; }
  const [title, body, foot] = of === gone ? goneParts() : askParts();
  setIf($('#ask-t'), title); setIf($('#ask-b'), body); setIf($('#ask-f'), foot);
  if (!ask.open || asked !== of) {
    if (!ask.open) ask.showModal();
    asked = of; askedAt = performance.now();
    $('#ask-b').scrollTop = 0; // Chrome keeps the scroll of the last time: the warnings are at the top
    $('#ask [autofocus]')?.focus(); // one dialog can take the other's place while it is open
  }
};
// a confirm button can come up under the pointer: a second, impatient click must not delete
const settled = () => performance.now() - askedAt >= 500;
// a redraw that took the focused control away parks the focus on the step card's heading, or the page's
const keepFocus = () => {
  const at = document.activeElement;
  if (at && at !== document.body && at.getClientRects().length) return;
  const head = (page === 'overview' && $('#o-card h2')) || $(`#pg-${page} h1`);
  if (!head) return;
  head.tabIndex = -1;
  head.focus({ preventScroll: true });
};
const renderSide = () => {
  const n = needsYou();
  $('#n-you').textContent = n || '';
  $('#n-live').textContent = live ? '●' : '';
  D.app.dock.setBadge(n ? String(n) : '').catch(() => {});
};
// innerHTML only when it changed, and what the person opened, scrolled or focused stays
const sig = n => `${n.tagName}|${n.id}|${JSON.stringify(n.dataset)}|${n.type === 'checkbox' || n.type === 'radio' ? n.value : ''}`;
const setIf = (el, html) => {
  if (el._h === html) return;
  const f = el.contains(document.activeElement) ? document.activeElement : null, caret = f && f.selectionStart != null ? [f.selectionStart, f.selectionEnd] : null;
  const open = new Map($$('details[data-d]', el).map(d => [d.dataset.d, d.open]));
  const scrolls = new Map($$('[data-sc]', el).map(x => [x.dataset.sc, x.scrollTop]));
  el._h = html; el.innerHTML = html;
  $$('details[data-d]', el).forEach(d => { if (open.has(d.dataset.d)) d.open = open.get(d.dataset.d); });
  $$('[data-sc]', el).forEach(x => { x.scrollTop = scrolls.get(x.dataset.sc) || 0; });
  const again = f && $$(f.tagName, el).find(n => sig(n) === sig(f));
  if (again) { again.focus({ preventScroll: true }); if (caret) again.setSelectionRange(...caret); }
};
const renderBanners = () => {
  const stale = clash || (plugin && APP_VERSION !== plugin.version);
  setIf($('#banners'), [
    trackerErr ? `<div class="banner bad-t" role="alert"><span>Could not read the tracker: ${esc(trackerErr.replace(/\.+$/, ''))}. ${readAt ? `The jobs shown are as read at ${readAt}.` : 'No job was read yet.'}</span><button data-retry="1">Try again</button></div>` : '',
    stale ? `<div class="banner"><span>${esc(REPUBLISH_TEXT)}</span></div>` : '',
    blocked ? `<div class="banner"><span>${esc(BLOCKED_TEXT)}</span><a class="btn" href="${esc(DISCLAIMER)}" target="_blank" rel="noopener">Read the disclaimer section</a></div>` : '',
    !notifOk ? '<div class="banner"><span>Allow notifications to hear when a run needs you.</span><button data-notif="1">Allow notifications</button></div>' : '',
    S.loaded && !plugin ? '<div class="banner"><span>The ohmyjob plugin is not installed in ~/JobSearch. Run the first-install prompt from the README.</span></div>' : '',
    plugin && S.loaded && !S.base && page !== 'overview' && page !== 'setup' ? '<div class="banner"><span>Finish the setup to start the steps.</span><a class="btn" href="#setup">Open Settings</a></div>' : '',
  ].join(''));
};
const resetText = at => `resets ${at.toDateString() === new Date().toDateString() ? '' : `${at.toLocaleDateString('en-GB', { weekday: 'short', day: 'numeric', month: 'short' })} `}at ${clock(at)}`;
const renderLimits = () => setIf($('#limits'), Object.values(limits).map(l => {
  const at = l.resets_at ? new Date(l.resets_at < 1e12 ? l.resets_at * 1000 : l.resets_at) : null;
  if (at && at < Date.now()) return ''; // the window is over; the next run reports the new one
  let u = l.utilization == null ? null : Number(l.utilization);
  if (!Number.isFinite(u)) u = null; else if (u <= 1) u *= 100;
  const status = l.status && l.status !== 'allowed' ? LIMIT_STATUS[l.status] || String(l.status).replace(/_/g, ' ') : '';
  return `<div class="lim${u >= 80 ? ' hi' : ''}" style="--p:${Math.min(u ?? 0, 100)}%"><span>${esc(LIMITS[l.window] || l.window || 'limit')}</span><b>${u === null ? '' : `${Math.round(u)}%`}</b>${u === null ? '' : '<i></i>'}${status ? `<span class="st-w">${esc(status)}</span>` : ''}${at ? `<small>${esc(resetText(at))}</small>` : ''}</div>`;
}).join(''));
const counts = () => { const c = {}; for (const r of rows) c[r.Status] = (c[r.Status] || 0) + 1; return c; };
const took = ms => { const s = Math.floor(ms / 1000); return s < 60 ? `${s} s` : s < 3600 ? `${Math.floor(s / 60)} min` : `${Math.floor(s / 3600)} h ${Math.floor(s / 60) % 60} min`; };
const dayText = t => {
  const d = new Date(t), days = Math.round((new Date().setHours(0, 0, 0, 0) - new Date(t).setHours(0, 0, 0, 0)) / 86400000);
  return `${days === 0 ? 'Today' : days === 1 ? 'Yesterday' : d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short' })}, ${clock(d)}`;
};
const score = x => x['Match Score'] === null || x['Match Score'] === '' || x['Match Score'] === undefined ? '' : `${x['Match Score']}/10`;
const byScore = (a, b) => (Number(b['Match Score']) || 0) - (Number(a['Match Score']) || 0);
const pill = ([tone, text]) => `<span class="chip ${tone}">${esc(text)}</span>`;
const blockerText = why => {
  const code = Object.keys(BLOCKERS).find(c => why.startsWith(c));
  return code ? BLOCKERS[code] : why;
};
const todo = notes => {
  const line = String(notes || '').split('\n').filter(l => /^Application Assistant [^:]*: Needs Attention, /.test(l)).pop();
  if (!line) return 'Its notes give no reason.';
  return blockerText(line.replace(/^.*?: Needs Attention, (blocked: )?/, ''));
};
const lastOf = (r, kind) => r.feed.filter(f => f.k === kind).at(-1)?.text || '';
const copyLog = r => `<button data-log="${r.id}">Copy log for support</button>`;
const copyText = (text, done) => navigator.clipboard.writeText(text).then(() => toast(done)).catch(() => toast('Could not copy.'));
// why a step cannot start now
const blockedStep = cmd => lockReason(cmd) || (clash ? 'Publish the app again first.' : '') || (live ? `${live.title} is still running.` : '') || (round?.view === 'busy' || gone?.view === 'busy' ? 'The last change is still being saved.' : '');
const stepButton = (cmd, text, cls = '', args = '') => {
  const why = blockedStep(cmd);
  return `<button ${cls ? `class="${cls}"` : ''} data-run="${cmd}" ${args ? `data-args="${esc(args)}"` : ''} title="${esc(why)}" ${why || starting ? 'disabled' : ''}>${esc(text)}</button>`;
};
const seeJobs = status => `<button data-st="${status}">See the jobs</button>`;
const stepHead = (eye, title, text, tone = '') => `<div class="eye ${tone}">${eye}</div><h2>${esc(title)}</h2>${text ? `<p class="sub">${text}</p>` : ''}`;
const chromeNote = () => S.chromeOk ? '' : '<p class="sub">Run Check Chrome first. <a href="#setup">Open Settings</a></p>';
const yourTurn = c => {
  const ready = c['Pending Review'] || 0, fix = rows.filter(x => x.Status === 'Needs Attention');
  return `${stepHead('Your turn, in Chrome', `${plural(ready + fix.length, 'application')} wait${ready + fix.length === 1 ? 's' : ''} for you`, '', 'amber')}
${ready ? `<p>${ready} ready to submit: in Chrome, open the tab group Pending Review, check each form, then press Submit.</p>` : ''}
${fix.length ? `<div class="list">${fix.slice(0, 5).map(x => `<div class="r one"><span>${esc(x.Company)}, ${esc(x['Job Title'])}<small>${esc(todo(x.Notes))}</small></span>${pill(['amber', 'Needs you'])}</div>`).join('')}</div>${fix.length > 5 ? `<p><button data-st="Needs Attention">All ${fix.length} in Jobs</button></p>` : ''}` : ''}
<div class="btns">${(fix.length ? ['continue-applying', 'reconcile'] : ['reconcile', 'continue-applying']).map((cmd, i) => stepButton(cmd, NAMES[cmd], i ? '' : 'go')).join('')}${fix.length > 5 ? '' : seeJobs(fix.length ? 'Needs Attention' : 'Pending Review')}</div>${chromeNote()}`;
};
const fillStep = () => {
  const ready = rows.filter(x => x.Status === 'Resume Built').sort(byScore), n = ready.length;
  const mode = fill.mode === 'best' && n <= 5 ? 'all' : fill.mode;
  const keys = ready.map(x => String(x._key)).filter(k => fill.picked.has(k) && /^\d+$/.test(k));
  const count = mode === 'all' ? n : mode === 'best' ? 5 : keys.length;
  const args = mode === 'best' ? '--top-k-match 5' : mode === 'pick' ? `--selected "${keys.join(',')}"` : '';
  const long = mode === 'pick' && keys.join(',').length > 300; // the engine's guard takes no longer list
  const seg = (m, text) => `<button data-fill="${m}" aria-pressed="${m === mode}">${text}</button>`;
  return `${stepHead('Next step', NAMES['apply-jobs'], 'Opens one Chrome tab per job, fills the form and stops before Submit. Keep Chrome open.')}
<div class="seg" role="group" aria-label="Which jobs">${seg('all', `All ${n}`)}${n > 5 ? seg('best', 'Best 5') : ''}${seg('pick', 'Choose jobs')}</div>
${mode === 'pick' ? `<div class="pick" data-sc="pick">${ready.map(x => `<label><input type="checkbox" data-pick="${esc(x._key)}" ${fill.picked.has(String(x._key)) ? 'checked' : ''}><span>${esc(x.Company)}<small>${esc(x['Job Title'])}</small></span><span>${esc(score(x))}</span></label>`).join('')}</div>` : ''}
<div class="btns">${count && !long ? stepButton('apply-jobs', `Fill ${plural(count, 'application')}`, 'go', args) : `<button class="go" disabled>${long ? 'Too many for one run: tick fewer' : 'Tick the jobs to fill'}</button>`}${seeJobs('Resume Built')}</div>${chromeNote()}`;
};
const screenStep = (c, title) => {
  const only = !c.Found;
  return `${stepHead('Next step', title, only ? 'Builds a resume for each job that already matched.' : 'Scores each job against your profile and builds a resume for every match.')}
<div class="btns">${stepButton('prep-jobs', NAMES['prep-jobs'], 'go')}${seeJobs(only ? 'Matched' : 'Found')}</div>`;
};
const findStep = () => {
  const search = { ...SEARCH_DEFAULTS, ...S.cfg?.search };
  return `${stepHead('Next step', NAMES['find-jobs'], `${esc(searchText(search))} <a href="#setup">Change the search</a>`)}
<div class="btns">${stepButton('find-jobs', NAMES['find-jobs'], 'go')}${seeJobs('')}</div>`;
};
const nextStep = () => {
  if (!readAt) return stepHead('Next step', trackerErr ? 'The jobs could not be read' : 'Reading the jobs…', '');
  const c = counts(), waits = (c['Needs Attention'] || 0) + (c['Pending Review'] || 0), built = c['Resume Built'] || 0;
  const screen = c.Found ? `Screen ${plural(c.Found, 'new job')}` : c.Matched ? `Build ${plural(c.Matched, 'resume')}` : '';
  const steps = [ // [step, its words, its card], the possible ones only
    waits && ['turn', `Check ${plural(waits, 'application')}`, () => yourTurn(c)],
    built && ['fill', `Fill ${plural(built, 'application')}`, fillStep],
    screen && ['screen', screen, () => screenStep(c, screen)],
    ['find', 'Find more jobs', findStep],
  ].filter(Boolean);
  const now = steps.find(s => s[0] === chosen) || steps[0];
  const also = steps.filter(s => s !== now).map(([id, text]) => `<button class="lk" data-next="${id}">${esc(text)}</button>`);
  if (built && !waits) also.push(stepButton('reconcile', 'Close this round', 'lk')); // for a job applied to by hand
  return `${now[2]()}${also.length ? `<p class="sub also">Also ready: ${also.join(', ')}</p>` : ''}`;
};
// how far the live run is, as plain text (scraped and model text: the renderer escapes it); null while there is no count
const progress = r => {
  let done = 0, total = 0, text = '', items = [];
  const finishing = () => (done === total ? '. Finishing up…' : '');
  if (r.cmd === 'find-jobs') {
    const boards = r.progress || [], sum = of => boards.reduce((n, b) => n + (Number(of(b)) || 0), 0);
    total = sum(b => b.terms);
    done = sum(b => b.state === 'done' || b.state === 'failed' ? b.terms : b.done); // a failed board may stop early
    text = `${done} of ${total} ${total === 1 ? 'search' : 'searches'} done, ${plural(sum(b => b.read), 'posting')} read${finishing()}`;
    items = boards.map(b => {
      const titles = plural(Number(b.terms) || 0, 'job title');
      return [BOARDS[b.board] || b.board, b.state === 'waiting' ? titles : `${Number(b.done) || 0} of ${titles}, ${plural(Number(b.read) || 0, 'posting')}`, BOARD_STATE[b.state] || ['', b.state]];
    });
  } else if (r.cmd === 'prep-jobs' && r.before) {
    const found = new Map(rows.map(x => [String(x._key), x])), open = s => s === 'Found' || s === 'Matched';
    const after = [...r.before].filter(([, v]) => open(v.s)).map(([k]) => found.get(k)?.Status);
    const n = s => after.filter(x => x === s).length;
    total = after.length;
    done = after.filter(s => !open(s)).length;
    const ready = n('Resume Built'), unfit = n('Skipped-LowFit'), gone = n('Deleted'), failed = n('Resume Failed');
    const parts = [ready ? `${plural(ready, 'resume')} ready` : '', unfit ? `${unfit} not a fit` : '', gone ? `${gone} closed or duplicate` : '', failed ? `${plural(failed, 'resume')} failed` : ''].filter(Boolean).join(', ');
    text = `${done} of ${plural(total, 'job')} done${parts ? `: ${parts}` : ''}${finishing()}`;
    items = [...r.changed].slice(-8).reverse().map(k => found.get(k)).filter(Boolean)
      .map(x => [x.Company, [x['Job Title'], score(x)].filter(Boolean).join(', '), PREP_PILL[x.Status] || ['', x.Status]]);
  } else if (NEEDS_CHROME.includes(r.cmd)) {
    const jobs = r.progress || [], n = s => jobs.filter(j => j[0] === s).length;
    const filled = n('filled'), you = n('you'), closed = n('closed');
    total = jobs.length;
    done = filled + you + closed;
    const parts = [filled ? `${plural(filled, 'form')} filled` : '', you ? `${you} ${you === 1 ? 'needs' : 'need'} you` : '', closed ? `${plural(closed, 'job')} closed` : ''].filter(Boolean).join(', ');
    text = `${done} of ${plural(total, 'application')} done${done ? `: ${parts}. ${done === total ? 'Finishing up: every form is checked once more.' : 'Every form is checked once more at the end.'}` : ''}`;
    items = jobs.map(([state, company, line]) => [company, line, FORM_STATE[state]]);
  }
  return total ? { done, total, text, rows: items } : null;
};
const barHtml = (r, p) => {
  const text = p ? p.text : r.cmd === 'prep-jobs' && !r.before ? 'The tracker could not be read, so there is no count.'
    : r.cmd === 'master-resume' || r.cmd === 'check-chrome' ? '' : 'Getting ready…';
  const share = p ? 100 * p.done / p.total : 0;
  return `<div class="prog"><div class="bar${p ? '' : ' wait'}" role="progressbar" aria-label="${esc(RUNNING[r.cmd])}" aria-valuemin="0" aria-valuemax="${esc(p ? p.total : 100)}" ${p ? `aria-valuenow="${esc(p.done)}"` : ''} aria-valuetext="${esc(text)}"><i ${p ? `style="width:${share}%"` : ''}></i></div>${p ? `<span>${Math.floor(share)}%</span>` : ''}</div>${text ? `<p class="sub">${esc(text)}</p>` : ''}`;
};
// the card of the live run in three parts, for the Overview and (full, with the rows) for Activity
const liveParts = full => {
  const p = progress(live);
  return [
    `<div class="eye blue"><span>Running for <span data-since="${live.started}"></span></span>${live.asking ? '' : stopHtml(live)}</div><h2>${esc(RUNNING[live.cmd])}</h2>${live.asking ? stopHtml(live) : ''}`,
    barHtml(live, p),
    !full ? '<div class="btns"><a class="btn" href="#activity">See details</a></div>'
      : p ? `<div class="list">${p.rows.map(([name, line, state]) => `<div class="r one"><span>${esc(name)}<small>${esc(line)}</small></span>${pill(state)}</div>`).join('')}</div>` : '',
  ];
};
// the step card in three parts, so a new line of the run does not replace the buttons around it
const stepCardParts = () => {
  if (live) return liveParts(false);
  if (!S.loaded) return [stepHead('Setup', 'Checking the setup…', ''), '', ''];
  if (!S.base) {
    const i = S.steps.findIndex(s => !s.ok), d = S.steps[5] || {};
    const what = [i === 5 && !d.resumes ? 'Add a resume PDF.' : '', d.profileMsg, d.settingsMsg].filter(Boolean);
    return [stepHead('Setup', 'Finish the setup', `Missing: ${esc(SETUP_STEPS[i] || 'a setup step')}.`),
      what.map(w => `<p class="sub">${esc(w)}</p>`).join(''), '<div class="btns"><a class="btn go" href="#setup">Open Settings</a></div>'];
  }
  if (round) return roundParts();
  if (!last) return ['', '', nextStep()];
  const r = last, res = r.result, msg = lastOf(r, 'say'), err = r.status === 'failed' && lastOf(r, 'error');
  const how = { done: 'Finished in', stopped: 'Stopped after', failed: 'Failed after' }[r.status];
  const tone = r.status === 'failed' ? 'red' : r.status === 'done' && res?.n ? 'green' : ''; // a result of zero is not a success
  return [
    stepHead(`${how} ${took(r.ended - r.started)}`, res ? res.headline : 'Reading the tracker…', res ? esc(res.detail) : '', tone),
    `${err ? `<p class="bad">${esc(err)}</p>` : ''}${r.status === 'failed' ? `<div class="btns">${copyLog(r)}</div>` : ''}${(r.notes || []).map(w => `<p class="bad">${esc(w)}</p>`).join('')}${msg ? `<details data-d="msg-${r.id}"><summary data-s="msg">Summary</summary><div class="full" data-sc="msg">${esc(msg)}</div></details>` : ''}`,
    res ? `<div class="then">${nextStep()}</div>` : '', // the old next step is not offered while the result is read
  ];
};
const renderOverview = () => {
  const c = counts(), open = rows.filter(x => !CLOSED.has(x.Status)).length;
  $('#o-title').textContent = readAt ? plural(open, 'open job') : trackerErr ? 'Jobs not read' : S.loaded && !py ? 'No jobs yet' : 'Reading the tracker…';
  $('#o-sub').textContent = readAt ? `Tracker read at ${readAt}.` : '';
  setIf($('#line'), STATIONS.map(([status, name, tone]) => {
    const k = c[status] || 0;
    return `<button class="st ${k ? tone : 'zero'}" data-st="${status}"><b>${readAt ? k : '–'}</b><i></i>${name}</button>`;
  }).join(''));
  const [head, body, foot] = stepCardParts();
  setIf($('#o-head'), head); setIf($('#o-body'), body); setIf($('#o-foot'), foot);
  elapsed();
};
// once a second: only the elapsed time's own text, and the progress of the run that has one
const elapsed = () => $$('[data-since]').forEach(n => { n.textContent = took(Date.now() - n.dataset.since); });
const readProgress = async r => {
  const j = await jsonAt(`${WS}/.ohmyjob/run/scrape.json`);
  if (live !== r || !Array.isArray(j.boards) || !(j.started >= r.started / 1000)) return; // none yet, or an earlier search's
  r.progress = j.boards;
  paint();
};
// Fill and Continue keep one folder per run (scripts/aa.py): state.json lists its jobs, result.json appears once a
// form's report is in. Read only.
const readForms = async r => {
  const base = `${WS}/.ohmyjob/run/apply`, dir = `${base}/${(await readText(`${base}/CURRENT`)).trim()}`;
  const state = await jsonAt(`${dir}/state.json`);
  if (!state.jobs || !(Date.parse(state.started) >= r.started - 1000)) return; // none yet, or an earlier run's
  const jobs = await Promise.all(Object.entries(state.jobs).map(async ([folder, job]) => {
    const res = await jsonAt(`${dir}/jobs/${folder}/result.json`);
    // ended_at too: a worker stopped for a stall keeps that stop reason when it ends without a report
    const at = res.status || res.invalid ? (res.status === 'parked' ? 'filled' : String(res.blocker || '').startsWith('CLOSED') ? 'closed' : 'you')
      : !job.started_at ? 'waiting' : job.ended_at || job.stopped_by === 'idle' || job.stopped_by === 'ended' ? 'you' : 'filling';
    return [at, job.company, at === 'you' && res.blocker ? blockerText(String(res.blocker)) : job.title];
  }));
  if (live !== r) return;
  const order = Object.keys(FORM_STATE);
  r.progress = jobs.sort((a, b) => order.indexOf(a[0]) - order.indexOf(b[0]));
  paint();
};
const heartbeat = () => {
  elapsed();
  renderLimits();
  if (!live) return;
  live.ticks++;
  if (live.cmd === 'find-jobs' && live.ticks % 2 === 0) readProgress(live);
  if (NEEDS_CHROME.includes(live.cmd) && live.ticks % 5 === 0) readForms(live);
  if (live.cmd === 'prep-jobs' && live.ticks % 15 === 0 && !reading) loadTracker(); // the only source of its progress
};
const cardHtml = (c, key) => {
  if (c.kind === 'approval') {
    return `<div class="card q ap" data-card="${esc(key)}"><small class="of">${esc(live.title)}</small><h2>Claude wants to use ${esc(c.tool)}</h2><pre>${esc(JSON.stringify(c.input, null, 2))}</pre><div class="btns"><button class="go" data-reply="${esc(c.id)}" data-allow="1">Approve</button><button class="warn" data-reply="${esc(c.id)}">Deny</button></div></div>`;
  }
  const qs = c.questions.map((q, i) => {
    const kind = q.multiSelect ? 'checkbox' : 'radio';
    return `<fieldset><legend>${esc(q.header ? `${q.header}: ` : '')}${esc(q.question)}</legend>${(q.options || []).map(o => `<label><input type="${kind}" name="q-${esc(key)}-${i}" value="${esc(o.label)}"><span>${esc(o.label)}${o.description ? `<small>${esc(o.description)}</small>` : ''}</span></label>`).join('')}<input type="text" placeholder="Other (type your own answer)" aria-label="Other"></fieldset>`;
  }).join('');
  return `<div class="card q" data-card="${esc(key)}"><small class="of">${esc(live.title)}</small><h2>Claude asks</h2>${qs}<div class="btns"><button class="go" data-answer="${esc(c.id)}">Send</button><button data-answer="${esc(c.id)}" data-skip="1">Refuse to answer</button></div></div>`;
};
// one node per card of the live run: a new or resolved card leaves the text typed in the others alone
const renderCards = () => {
  const box = $('#cards'), want = new Map((live?.cards || []).map(c => [`${live.id}:${c.id}`, c]));
  for (const node of [...box.children]) if (want.has(node.dataset.card)) want.delete(node.dataset.card); else node.remove();
  for (const [key, c] of want) box.insertAdjacentHTML('beforeend', cardHtml(c, key));
};
const STATUS_WORDS = { failed: 'Failed', stopped: 'Stopped' };
const stopHtml = r => r.stopping ? '<button class="warn" disabled>Stopping…</button>'
  : r.asking ? '<div class="ask"><p>Stop filling? The forms filled so far stay open in Chrome, but these jobs count as not filled and are filled again next time.</p><div class="btns"><button class="warn" data-stop="yes">Stop filling</button><button data-stop="no">Keep filling</button></div></div>'
    : '<button class="warn" data-stop="ask">Stop</button>';
// a run of this window also has its error, its log and Claude's closing message
const historyRow = h => {
  const r = runs.find(x => x.ended === h.t);
  const err = r && r.status === 'failed' ? `${lastOf(r, 'error') ? `<p class="bad">${esc(lastOf(r, 'error'))}</p>` : ''}<div class="btns">${copyLog(r)}</div>` : '';
  const msg = r && lastOf(r, 'say');
  const more = `${err}${msg ? `<details data-d="sum-${r.id}"><summary data-s="sum-${r.id}">Summary</summary><div class="full" data-sc="sum-${r.id}">${esc(msg)}</div></details>` : ''}`;
  return `<div class="r one hist"><span>${esc(NAMES[h.step] || h.step)} ${STATUS_WORDS[h.outcome] ? pill([h.outcome === 'failed' ? 'red' : '', STATUS_WORDS[h.outcome]]) : ''}<small>${esc([h.headline, h.detail].filter(Boolean).join(' · '))}</small></span><span class="when"><time>${esc(dayText(h.t))}</time><br>${esc(took(h.ms))}</span>${more ? `<div class="more">${more}</div>` : ''}</div>`;
};
const renderActivity = () => {
  $('#a-sub').textContent = live ? 'Keep this window open while a step runs.' : 'Nothing is running.';
  $('#a-card').hidden = !live;
  const [head, body, items] = live ? liveParts(true) : ['', '', ''];
  setIf($('#a-head'), head); setIf($('#a-body'), body); setIf($('#a-rows'), items);
  setIf($('#a-hist'), `<h2>History</h2>${S.history.map(historyRow).join('') || '<p class="empty">No step has finished yet.</p>'}`);
  elapsed();
};
const statusName = s => STATUS_NAMES[s] || s || 'No status';
const statusPill = s => pill([TONES[s] || '', statusName(s)]);
const renderJobs = () => {
  const q = $('#j-q').value.trim().toLowerCase();
  // until a tab is picked, the first one that has jobs
  const tab = jtab || Object.keys(TABS).find(t => rows.some(r => tabOf(r.Status) === t)) || 'In progress';
  $('#j-sub').textContent = readAt ? `${plural(rows.length, 'job')}, read at ${readAt}.` : '';
  setIf($('#j-tabs'), Object.keys(TABS).map(t => `<button data-tab="${t}" aria-pressed="${t === tab}">${t} <span>${rows.filter(r => tabOf(r.Status) === t).length}</span></button>`).join(''));
  setIf($('#j-status'), `<option value="">All statuses</option>${TABS[tab].map(s => `<option value="${s}">${esc(statusName(s))}</option>`).join('')}`);
  $('#j-status').value = jstatus;
  const found = r => String(r['Date Found'] || '');
  const list = rows.filter(r => tabOf(r.Status) === tab && (!jstatus || r.Status === jstatus) && (!q || [r.Company, r['Job Title'], r.Location].join(' ').toLowerCase().includes(q)))
    .sort($('#j-sort').value === 'score' ? byScore : (a, b) => found(b).localeCompare(found(a)));
  jpage = Math.max(0, Math.min(jpage, Math.ceil(list.length / PAGE) - 1));
  const can = list.filter(canDelete), busy = gone?.view === 'busy';
  jpicked = can.filter(r => marked.has(String(r._key)));
  $('#j-tbl').classList.toggle('noc', !can.length);
  const shown = list.slice(jpage * PAGE, (jpage + 1) * PAGE);
  setIf($('#j-rows'), shown.map(r => `<tr data-k="${esc(r._key)}" tabindex="0"><td class="ck">${canDelete(r) ? `<label><input type="checkbox" data-mark="${esc(r._key)}" aria-label="Select ${esc(r.Company)}, ${esc(r['Job Title'])}"></label>` : ''}</td><td><b>${esc(r.Company)}</b><small>${esc(r['Job Title'])}</small></td><td>${esc(r.Location)}</td><td class="num">${esc(score(r))}</td><td class="num">${esc(found(r).slice(0, 10))}</td><td>${statusPill(r.Status)}</td></tr>`).join('') || '<tr><td colspan="6" class="empty">No jobs.</td></tr>');
  // set on the boxes, not in the HTML: a tick then rebuilds nothing, so focus and scroll stay
  const boxes = $$('#j-rows [data-mark]'), all = $('#j-all'), del = $('#j-del');
  for (const b of boxes) { b.checked = marked.has(b.dataset.mark); b.disabled = busy; }
  const on = boxes.filter(b => b.checked).length;
  all.checked = on > 0 && on === boxes.length; all.indeterminate = on > 0 && on < boxes.length; all.disabled = busy || !boxes.length;
  const why = blockedStep('reconcile'); // a search that loaded the tracker before a delete could not save its jobs after it
  del.hidden = !can.length; del.title = why;
  del.disabled = !jpicked.length || !!why || starting;
  del.textContent = busy ? 'Deleting…' : jpicked.length ? `Delete ${plural(jpicked.length, 'job')}` : 'Delete';
  $('#j-cnt').textContent = `${list.length} shown${jpicked.length && why ? `. ${why}` : ''}`;
  $('#j-prev').disabled = jpage <= 0; $('#j-next').disabled = (jpage + 1) * PAGE >= list.length;
};
// the lines under a heading of job.md; the posting's own text comes earlier, so the last such heading counts
const section = (md, head, end = /^#{1,6} /) => {
  const lines = md.split(/\r?\n/), from = lines.findLastIndex(l => head.test(l));
  if (from < 0) return [];
  const to = lines.findIndex((l, i) => i > from && end.test(l));
  return lines.slice(from + 1, to < 0 ? lines.length : to).filter(l => l.trim());
};
const bullets = (title, lines) => {
  const items = lines.map(l => l.replace(/^\s*[-*] /, '').trim()).filter(Boolean);
  return items.length ? `<h3>${title}</h3><ul>${items.map(x => `<li>${esc(x)}</li>`).join('')}</ul>` : '';
};
// a posting's markdown is third-party text: escaped first, then only these marks are replaced; links stay as written
const postingHtml = lines => lines.map(l => l.trim()).filter(l => /[\p{L}\p{N}]/u.test(l)).map(l => {
  const t = esc(l), head = /^(?:#{1,6}\s+(.*)|(\*{2,3})((?:(?!\*\*).)+)\2(\s*:)?)$/.exec(t), li = /^(?:[-*+]\s+|[•·▪]\s*)/;
  const [tag, x] = head ? ['h4', head[1] ?? head[3] + (head[4] || '')] : li.test(t) ? ['li', t.replace(li, '')] : ['p', t];
  return `<${tag}>${x.replace(/(\*{2,3})(.+?)\1/g, '<b>$2</b>').replace(/(^|[\s(])\*(?![\s*])(.+?)(?<![\s*\\])\*(?![\p{L}*])/gu, '$1$2').replace(/\\([!-/:-@[-`{-~])/g, '$1')}</${tag}>`;
}).join('').replace(/(?:<li>.*?<\/li>)+/g, '<ul>$&</ul>');
const renderPanel = async () => {
  const p = $('#panel'), j = job;
  if (!j) { p.hidden = true; return; }
  const dir = folders.get(String(j._key));
  const files = dir ? (await ls(dir)).filter(e => e.isFile).map(e => e.name) : [];
  const md = dir ? await readText(`${dir}/job.md`) : '';
  if (job !== j) return; // another job, or none, was opened while this one was read
  const notes = String(j.Notes || ''), why = notes.split('\n').filter(l => l.trim()).pop();
  const button = (path, text) => `<button data-open-path="${esc(path)}">${esc(text)}</button>`;
  const jd = postingHtml(section(md, /^## 2\. Job Description\s*$/, /^#{1,2} /));
  p.innerHTML = `<div class="top"><button data-close="1">Close</button></div><h2>${esc(j.Company)}</h2><p>${esc(j['Job Title'])}</p><p>${statusPill(j.Status)}</p>
${j.Status === 'Needs Attention' ? `<p class="todo">${esc(todo(notes))}</p>` : ''}
<dl class="kv"><dt>Location</dt><dd>${esc(j.Location)}</dd>${score(j) ? `<dt>Score</dt><dd>${esc(score(j))}</dd>` : ''}<dt>Source</dt><dd>${esc(BOARDS[low(j.Source)] || j.Source)}</dd><dt>Found</dt><dd>${esc(String(j['Date Found'] || '').slice(0, 10))}</dd></dl>
${dir ? '' : `<p class="sub">No folder for this job. ${esc(why || '')}</p>`}
<div class="btns">${files.filter(f => /\.pdf$/i.test(f)).map(f => button(`${dir}/${f}`, files.filter(x => /\.pdf$/i.test(x)).length > 1 ? f : 'Open the resume')).join('')}${dir ? button(dir, 'Open the folder') : ''}${/^https?:\/\//i.test(j['Job URL']) ? `<a class="btn" href="${esc(j['Job URL'])}" target="_blank" rel="noopener">Open the posting</a>` : ''}</div>
${bullets('Why it matches', section(md, /^### Why Matched\??\s*$/i))}${bullets('Gaps', section(md, /^### Gaps\??\s*$/i))}
${notes ? `<details><summary>Notes</summary><div class="notes">${esc(notes)}</div></details>` : ''}
${jd ? `<h3>Job description</h3><div class="jd">${jd}</div>` : ''}`;
  p.hidden = false;
  p.scrollTop = 0;
  $('[data-close]', p).focus();
};
const closePanel = () => {
  const key = job?._key;
  job = null;
  renderPanel();
  if (key !== undefined && page === 'jobs') $(`#j-rows tr[data-k="${CSS.escape(String(key))}"]`)?.focus();
};

// ---------- guided setup ----------
// Steps in order: 0 plan-use card, 1 folder, 2 host and Git, 3 sign-in, 4 one-time installs, 5 candidate details.
// Each step is checked only once the one before it passes; Chrome comes after, and gates the two apply commands.
const FIRST_INSTALL = () => `${WIN ? 'If Git for Windows is not installed, install it (winget install Git.Git). ' : ''}If ${cli} does not exist, install Claude Code (${WIN ? 'irm https://claude.ai/install.ps1 | iex' : 'curl -fsSL https://claude.ai/install.sh | bash'}). Then in ${ROOT} run: ${cli} plugin marketplace add Maaz77/ohmyjob and ${cli} plugin install ohmyjob@ohmyjob --scope project`;
const exec = (cmd, args, { stdin, cancel, ...opts } = {}) => new Promise(res => {
  let out = '', stdout = '', stderr = '', p;
  const fail = e => res({ code: -1, out: e.message, stdout, stderr: e.message });
  try { p = D.childProcess.spawn(cmd, args, { cwd: ROOT, ...opts }); } catch (e) { fail(e); return; }
  p.stdout.on('data', c => { out += c; stdout += c; });
  p.stderr?.on('data', c => { out += c; stderr += c; });
  if (cancel) exec.cur = p; // what the Cancel button kills
  p.on('error', fail);
  p.on('close', code => res({ code, out, stdout, stderr }));
  if (stdin != null) { p.stdin.write(stdin); p.stdin.end(); }
});
const ls = async p => { try { return await D.fs.readdir(p); } catch { return []; } };
const jsonAt = async p => { try { return JSON.parse(await readText(p)); } catch { return {}; } };
const writeText = async (p, text) => { await D.fs.mkdir(p.slice(0, p.lastIndexOf('/')), { recursive: true }); await D.fs.writeFile(p, text, 'utf8'); };
const saveState = () => writeText(`${WS}/.ohmyjob/app-state.json`, JSON.stringify({ chrome: S.chrome, ticks: S.ticks, history: S.history })).catch(e => toast(e.message));
const older = (v, min) => { for (let i = 0; i < 3; i++) if (v[i] !== min[i]) return v[i] < min[i]; return false; };
const sectionBody = (text, name) => {
  const lines = text.split(/\r?\n/), i = lines.findIndex(l => l.trim().toLowerCase() === `# ${name}`.toLowerCase());
  if (i < 0) return '';
  let j = i + 1;
  while (j < lines.length && !/^# /.test(lines[j])) j++;
  return lines.slice(i + 1, j).join('\n').trim();
};
const gitBashPath = async () => {
  for (const dir of ['C:/Program Files/Git/bin', 'C:/Program Files (x86)/Git/bin', `${home}/AppData/Local/Programs/Git/bin`]) {
    if ((await ls(dir)).some(e => e.name.toLowerCase() === 'bash.exe')) return `${dir}/bash.exe`;
  }
  return '';
};
// `claude auth status` prints JSON by default: loggedIn, authMethod ("claude.ai" for a plan sign-in), email
const parseAuth = out => {
  let j = {};
  try { j = JSON.parse(out); } catch { /* not signed in, or an error line */ }
  return { signedIn: j.loggedIn === true, plan: j.authMethod === 'claude.ai', email: j.email || '' };
};

const checkFolder = () => {
  const where = plugin ? ROOT : (installs[0] || ROOT), rel = norm(where).startsWith(`${home}/`) ? norm(where).slice(home.length + 1).toLowerCase() : '';
  const hit = PROTECTED.find(d => rel === d.toLowerCase() || rel.startsWith(`${d.toLowerCase()}/`));
  if (hit) return { ok: false, msg: `${where} is under ${hit.split('/').pop()}. macOS blocks the app from working there. Create a folder named JobSearch directly in your home folder and repeat the first install in it.` };
  if (!plugin) return { ok: false, msg: installs.length ? `ohmyjob is installed in ${installs[0]}, but the app works in ${ROOT}. Repeat the first install in ${ROOT}.` : `The ohmyjob plugin is not installed in ${ROOT}.` };
  return { ok: true };
};
const checkHost = async () => {
  const r = await exec(cli, ['--version']), m = /(\d+)\.(\d+)\.(\d+)/.exec(r.out);
  if (r.code !== 0 || !m) return { ok: false, msg: /ENOENT/.test(r.out) ? `Claude Code was not found at ${cli}.` : `${cli} is there but did not run. Delete it: the first install leaves an existing file alone.` };
  if (older(m.slice(1, 4).map(Number), MIN_CLI)) return { ok: false, old: true, msg: `Claude Code ${m[0]} is too old: the app needs ${MIN_CLI.join('.')} or later. Run ${cli} update in a terminal, then check again.` };
  bash = WIN ? await gitBashPath() : '/bin/bash';
  if (!bash) return { ok: false, msg: 'Git for Windows (Git Bash) was not found in C:\\Program Files\\Git, C:\\Program Files (x86)\\Git or %LOCALAPPDATA%\\Programs\\Git. ohmyjob\'s safety hooks need it. If Git is installed somewhere else, install it again into one of these folders.' };
  return { ok: true, msg: `Claude Code ${m[0]}${WIN ? ', Git Bash found' : ''}.` };
};
const checkAuth = async () => {
  const a = parseAuth((await exec(cli, ['auth', 'status'])).out);
  return { ...a, ok: a.signedIn && a.plan, msg: a.email ? `Signed in as ${a.email}. Claude in Chrome and the Claude desktop app should use this same account.` : '' };
};
const checkBoot = async () => {
  const env = await readEnv();
  py = env.py; S.dataDir = winPath(env.data);
  if (!py) return { ok: false };
  const sdk = await exec(py, ['-c', 'import claude_agent_sdk']);
  const mine = (await jsonAt(`${S.dataDir}/chrome-extension/manifest.json`)).version;
  return { ok: sdk.code === 0 && !!mine && mine === S.extVersion }; // a stale helper copy (after a plugin update) reruns the install
};
const checkDetails = async () => {
  const pdfs = (await ls(`${WS}/Default_Resume_Files`)).filter(e => e.isFile && /\.pdf$/i.test(e.name) && !/^Template/i.test(e.name));
  const profile = await readText(`${WS}/Profile.md`);
  const empty = REQUIRED_SECTIONS.filter(n => !sectionBody(profile, n));
  const profileMsg = !profile ? 'Profile.md is missing.' : profile.includes('OHMYJOB-TEMPLATE') ? 'Profile.md still has the template marker line at its top. Delete it once the details are yours.' : empty.length ? `Fill in these Profile.md sections: ${empty.join(', ')}.` : '';
  let settingsMsg = S.broken ? 'ohmyjob.json is not valid JSON. Fix it first.' : 'ohmyjob.json is missing.';
  if (S.cfg && !S.broken) {
    settingsMsg = '_template' in S.cfg ? 'Save the search settings above to replace the example values.' : '';
    if (!settingsMsg) { const r = await exec(py, [`${plugin.dir}/scripts/settings_check.py`], { stdin: JSON.stringify(S.cfg) }); settingsMsg = r.out.trim().startsWith('ok') ? '' : r.out.trim().split('\n').pop(); }
  }
  return { ok: !!pdfs.length && !profileMsg && !settingsMsg, resumes: pdfs.length, profileMsg, settingsMsg };
};

const refreshSetup = async () => {
  plugin = await findPlugin();
  py = await findPython();
  // a file that no longer parses keeps the last readable settings, so the form and its draft stay on screen
  const text = await readText(`${WS}/ohmyjob.json`), read = await jsonAt(`${WS}/ohmyjob.json`);
  S.broken = !!text.trim() && !Object.keys(read).length && text.trim() !== '{}';
  if (!S.broken) S.cfg = Object.keys(read).length ? read : null;
  if (plugin && S.acked && !S.cfg?.plan_use_acknowledged) { await writeAck(); S.cfg = await jsonAt(`${WS}/ohmyjob.json`); }
  S.extVersion = plugin ? (await jsonAt(`${plugin.dir}/chrome-extension/manifest.json`)).version || '' : '';
  const steps = [];
  let open = true;
  const step = async fn => { const r = open ? await fn() : { locked: true }; if (!r.ok) open = false; steps.push(r); };
  await step(() => ({ ok: !!(S.cfg?.plan_use_acknowledged || S.acked) }));
  await step(checkFolder);
  await step(checkHost);
  await step(checkAuth);
  await step(checkBoot);
  await step(checkDetails);
  S.steps = steps; S.base = open; S.core = !!steps[4]?.ok; S.loaded = true;
  S.chromeOk = S.base && !!S.chrome && S.chrome === S.extVersion;
  if (py) await loadTracker(); else paint();
};
const lockReason = cmd => !S.loaded ? 'Checking the setup.' : cmd === 'master-resume' ? (S.core ? '' : 'Finish the install steps first.') : !S.base ? 'Finish the setup first.' : NEEDS_CHROME.includes(cmd) && !S.chromeOk ? 'Run Check Chrome on the Settings page first.' : '';

const runBoot = async (flags = []) => { // flags last for this one run: each install has its own consent card
  S.busy = 'Installing. The first run downloads packages and can take several minutes.'; S.msg = ''; renderSetup();
  const env = await readEnv();
  const r = await exec(bash, [`${plugin.dir}/scripts/bootstrap.sh`, '--data', env.data || plugin.data, '--workspace', ROOT, ...flags]);
  const lines = r.out.split(/\r?\n/).map(l => l.trim()).filter(Boolean), err = [...lines].reverse().find(l => l.startsWith('ohmyjob: ')) || '';
  if (lines.at(-1) === 'bootstrap: OK') {
    const e2 = await readEnv();
    const sync = `${WIN ? 'UV_PYTHON=">=3.12" ' : ''}UV_PROJECT_ENVIRONMENT="$2/venv" UV_PYTHON_INSTALL_DIR="$2/python" UV_CACHE_DIR="$2/uv-cache" exec "$1" sync --frozen --no-dev --group app --quiet --project "$3"`;
    const s = await exec(bash, ['-c', sync, '_', e2.uv, e2.data, plugin.dir]);
    if (s.code !== 0) S.msg = `ohmyjob: could not install the app's Python package. ${s.out.trim().split('\n').pop()}`;
  } else if (err.includes('uv is not installed')) S.ask = 'uv';
  else if (err.includes('no working lualatex')) S.ask = 'tex';
  else S.msg = err || lines.slice(-3).join('\n') || 'The install did not finish.';
};
const afterChromeCheck = async r => {
  const m = /\[AA on ([0-9][\w.+-]*)\]/.exec(r.feed.filter(f => f.k === 'say').map(f => f.text).join('\n'));
  const why = lastOf(r, 'error').replace(/\.+$/, '');
  if (r.status !== 'done') S.chromeMsg = `The check did not finish${why ? `: ${why}` : ''}. Chrome must be open with Claude in Chrome signed in.`;
  else if (!m) S.chromeMsg = 'No tab carries the helper extension tag [AA on <version>]. Check that the ohmyjob helper extension is loaded and enabled in chrome://extensions, and that Claude in Chrome may open linkedin.com, then check again.';
  else if (m[1] !== S.extVersion) S.chromeMsg = `Chrome runs helper version ${m[1]}, the plugin has ${S.extVersion}. Open chrome://extensions, click Reload on the ohmyjob helper, then check again.`;
  else { S.chrome = m[1]; S.chromeMsg = ''; saveState(); }
  await refreshSetup();
  renderSetup();
};

const act = {
  async ack() { S.acked = new Date().toISOString().slice(0, 10); }, // written to ohmyjob.json once the plugin is found in ROOT (see refreshSetup)
};
const writeAck = async () => {
  const path = `${WS}/ohmyjob.json`, raw = await readText(path);
  let base;
  if (raw.trim()) { try { base = JSON.parse(raw); } catch (e) { S.acked = ''; S.ackErr = `ohmyjob.json is not valid JSON, fix it first: ${e.message}`; return; } } else base = await jsonAt(`${plugin.dir}/templates/ohmyjob.json`);
  S.ackErr = '';
  await writeText(path, `${JSON.stringify({ ...base, plan_use_acknowledged: S.acked }, null, 2)}\n`);
};
Object.assign(act, {
  async login() { S.busy = 'Finish the sign-in in your browser.'; renderSetup(); await exec(cli, ['auth', 'login', '--claudeai'], { cancel: true }); },
  async recheck() { /* the refresh after every action is the check */ },
  boot() { S.ask = ''; return runBoot(); },
  uv() { S.ask = ''; return runBoot(['--install-uv']); },
  tex() { S.ask = ''; return runBoot(['--install-tinytex']); },
  async no() { S.ask = ''; S.msg = 'Not installed. The setup cannot go on without it.'; },
  async discard() { edits = {}; typed = {}; S.formErr = ''; for (const i of $$('[data-add]')) i.value = ''; },
  async save() {
    for (const i of $$('[data-add]')) addTags(i);
    S.formErr = '';
    if (!list(val('search_query')).length) { S.formErr = '"search.search_query" Add at least one job title.'; return; }
    const path = `${WS}/ohmyjob.json`, raw = await readText(path); // the file as it is now: only the changed keys go on top
    let base;
    if (raw.trim()) { try { base = JSON.parse(raw); } catch (e) { S.formErr = `ohmyjob.json is not valid JSON, fix it first: ${e.message}`; return; } }
    else if ((await ls(WS)).some(e => e.name === 'ohmyjob.json')) { S.formErr = 'ohmyjob.json could not be read.'; return; }
    else base = S.cfg || await jsonAt(`${plugin.dir}/templates/ohmyjob.json`); // deleted meanwhile: what the screen shows
    // these boards need a country: the one the form shows from the location counts, though the file has none
    if (list(val('sources')).some(b => ['indeed', 'glassdoor'].includes(low(b))) && !countryKey(val('country')) && where().country) edits.country = where().country;
    const sent = { ...edits }, next = { ...base, search: { ...base.search, ...sent } };
    delete next._template; // saving means the values are the candidate's
    const text = `${JSON.stringify(next, null, 2)}\n`, r = await exec(py, [`${plugin.dir}/scripts/settings_check.py`], { stdin: text });
    if (!r.out.trim().startsWith('ok')) { S.formErr = r.out.trim().split('\n').pop().replace(/^ohmyjob: /, '') || 'The settings could not be checked.'; return; }
    await writeText(path, text);
    S.cfg = next;
    for (const k of Object.keys(sent)) if (edits[k] === sent[k]) { delete edits[k]; if (k === 'location') delete typed.city; if (k === 'results_per_term') delete typed.results; }
    toast('Settings saved.');
  },
  async chrome() { startRun('check-chrome'); },
  async extpage() {
    const win = ['C:/Program Files/Google/Chrome/Application/chrome.exe', 'C:/Program Files (x86)/Google/Chrome/Application/chrome.exe'];
    if (!WIN) { await exec('/usr/bin/open', ['-a', 'Google Chrome', 'chrome://extensions']); return; }
    if ((await exec(win[0], ['chrome://extensions'])).code === -1) await exec(win[1], ['chrome://extensions']);
  },
});
const doAct = async name => {
  if (name === 'cancel') { exec.cur?.kill?.(); return; } // ends a sign-in that never returns
  if (name === 'discard') {
    const held = document.activeElement === $('#s-undo');
    act.discard();
    paint();
    if (held) ($('#s-save').hidden ? $('#s-adv > summary') : $('#s-save')).focus({ preventScroll: true });
    return;
  }
  if (S.busy || !act[name]) return;
  let own = ''; // the busy text this action set: it sets it before its first wait, a later read could be another's
  try { const run = act[name](); own = S.busy; await run; } catch (e) { toast(e.message); }
  if (name === 'chrome') return;
  paint();
  // the busy text stays until the setup is read again: S.steps is still the old list, with its button
  try { await refreshSetup(); } finally { if (own) S.busy = ''; renderSetup(); }
};

// ---------- the search form ----------
// The text fields are in index.html and are never replaced: only the buttons and tags around them are rendered.
const saved = k => S.cfg?.search?.[k] ?? SEARCH_DEFAULTS[k];
const val = k => k in edits ? edits[k] : saved(k);
// equal as the engine reads them, so a value set back to the saved one is no change and keeps its spelling
const norm1 = (k, v) => k === 'country' ? countryKey(v) : k === 'title_filter' ? low(v) : k === 'sources' ? list(v).map(low)
  : ['employment_types', 'exclude_seniority_level', 'languages'].includes(k) ? list(v).map(low).sort() : v;
const same = (k, v) => JSON.stringify(norm1(k, v)) === JSON.stringify(norm1(k, saved(k)));
const setVal = (k, v) => {
  if (same(k, v)) delete edits[k]; else edits[k] = v;
  S.formErr = '';
};
const has = (items, v) => list(items).some(x => low(x) === low(v));
// the buttons of a list: the known values, then any other the file holds, so a Save can never drop it
const options = (k, known) => [...known, ...[...list(saved(k)), ...list(val(k))].filter((v, i, all) => !has(known, v) && all.findIndex(x => low(x) === low(v)) === i)];
const toggle = (k, v) => {
  const now = list(val(k)), on = has(now, v);
  if (k === 'sources' && on && now.length === 1) return; // at least one board
  setVal(k, on ? now.filter(x => low(x) !== low(v)) : [...now, v]);
};
const addTags = input => {
  const k = input.dataset.add, parts = k === 'exclude_companies' ? [input.value] : input.value.split(',');
  let now = list(val(k));
  for (const p of parts.map(x => x.trim()).filter(Boolean)) if (!has(now, p)) now = [...now, p];
  if (input.value) { input.value = ''; setVal(k, now); }
};
const where = () => whereOf({ location: val('location'), country: val('country') });
const setWhere = () => {
  typed.city = $('#s-city').value;
  const city = typed.city.trim(), country = $('#s-country').value, was = whereOf({ location: saved('location'), country: saved('country') });
  if (city === was.city && country === was.country) { delete edits.location; delete edits.country; S.formErr = ''; return; }
  setVal('location', placeOf(city, country));
  setVal('country', country);
};
const pick = (k, v, text, on) => `<button data-set="${k}" data-v="${esc(v)}" aria-pressed="${on}">${esc(text)}</button>`;
const tags = (k, name = x => x) => list(val(k)).map((v, i) => `<span class="tag">${esc(name(v))}<button data-drop="${k}" data-i="${i}" aria-label="Remove ${esc(name(v))}">×</button></span>`).join('');
const SEARCH_ROWS = { location: 'where', country: 'where', uk_sponsor_only: 'where', exclude_companies: 'leave', exclude_seniority_level: 'leave' };
const renderSearch = () => {
  $('#search').hidden = !S.core;
  if (!S.core) return;
  for (const k of Object.keys(edits)) if (same(k, edits[k])) delete edits[k]; // the file caught up with the draft
  const now = Object.fromEntries(Object.keys(SEARCH_DEFAULTS).map(k => [k, val(k)])), { city, country } = where();
  $('#s-sum').textContent = searchText(now);
  for (const k of ['search_query', 'exclude_companies', 'filter_title_terms']) setIf($(`#t-${k}`), tags(k));
  setIf($('#t-languages'), tags('languages', languageName));
  const days = [1, 3, 7, 30, 0], other = Number(saved('recency_days'));
  if (!days.includes(other)) days.push(other);
  setIf($('#t-recency_days'), days.map(n => pick('recency_days', n, RECENCY[n] || `${n} days`, Number(now.recency_days) === n)).join(''));
  setIf($('#t-employment_types'), pick('employment_types', '', 'All types', !list(now.employment_types).length)
    + options('employment_types', Object.keys(JOB_TYPES)).map(v => pick('employment_types', v, JOB_TYPES[low(v)] || v, has(now.employment_types, v))).join(''));
  const on = list(now.sources), boards = [...on, ...options('sources', Object.keys(BOARDS)).filter(b => !has(on, b))];
  setIf($('#t-sources'), boards.map(b => pick('sources', b, `${has(on, b) ? `${on.findIndex(x => low(x) === low(b)) + 1}. ` : ''}${BOARDS[low(b)] || b}`, has(on, b))).join(''));
  setIf($('#t-exclude_seniority_level'), options('exclude_seniority_level', LEVELS).map(v => pick('exclude_seniority_level', v, v, has(now.exclude_seniority_level, v))).join(''));
  setIf($('#s-country'), [['', 'No country'], ...[...COUNTRIES, ...(country && !COUNTRIES.includes(country) ? [country] : [])].map(c => [c, countryName(c)]).sort((a, b) => a[1].localeCompare(b[1]))]
    .map(([c, name]) => `<option value="${esc(c)}">${esc(name)}</option>`).join(''));
  setIf($('#s-lang'), `<option value="">Add a language</option>${LANGUAGES.filter(c => !has(now.languages, c)).map(c => [c, languageName(c)]).sort((a, b) => a[1].localeCompare(b[1])).map(([c, name]) => `<option value="${c}">${esc(name)}</option>`).join('')}`);
  const put = (el, v) => { if (el.value !== v) el.value = v; };
  put($('#s-country'), country);
  put($('#s-city'), typed.city ?? city);
  put($('#s-results'), typed.results ?? String(now.results_per_term ?? ''));
  $('#s-strict').checked = low(now.title_filter) !== 'off';
  $('#s-uk').hidden = !(country === 'uk' && has(now.sources, 'freehire'));
  $('#s-uk input').checked = !!now.uk_sponsor_only;
  // the engine's message goes next to the field it names, else into the save bar
  const key = /"search\.(\w+)"/.exec(S.formErr || '')?.[1], at = key && $(`#e-${SEARCH_ROWS[key] || key}`);
  for (const p of $$('#search [id^="e-"]')) { p.hidden = p !== at; p.textContent = p === at ? S.formErr.replace(/^"search\.search_query" /, '') : ''; }
  if (at && S.formErr !== S.shownErr && at.closest('details')) at.closest('details').open = true;
  S.shownErr = S.formErr;
  const n = Object.keys(edits).length, example = !!S.cfg && '_template' in S.cfg;
  $('#s-msg').textContent = S.formErr && !at ? S.formErr : at ? 'Not saved.' : example ? 'These are example values. Change them to yours, then save.' : n ? plural(n, 'unsaved change') : 'No unsaved changes';
  $('#s-msg').className = S.formErr ? 'bad' : '';
  $('#s-undo').hidden = !n;
  $('#s-save').hidden = !n && !example;
};
const copyBtn = text => `<button data-copy="${esc(text)}">Copy</button>`;
const installCard = (msg, old) => `<p class="bad">${esc(msg)}</p>${old ? '' : `<p>Repeat the first install in a Code-tab session in ${esc(ROOT)}. Paste this:</p><pre>${esc(FIRST_INSTALL())}</pre>`}<div class="btns">${old ? '' : copyBtn(FIRST_INSTALL())}<button data-act="recheck">Check again</button></div>`;
const tick = (k, text) => `<label class="row"><input type="checkbox" data-tick="${k}" ${S.ticks[k] ? 'checked' : ''}><span>${esc(text)}</span></label>`;
const chromeCard = () => {
  const check = runs.find(r => r.cmd === 'check-chrome'); // the last one
  const ext = S.core && S.dataDir ? `${S.dataDir}/chrome-extension`.replace(/\//g, WIN ? '\\' : '/') : '';
  return `${tick('cic', 'Claude in Chrome is installed from the Chrome Web Store and signed in with the same Claude account as above. Chrome was restarted once after it was first enabled.')}
<p><b>The ohmyjob helper extension.</b> In Chrome open the extensions page, switch on Developer mode, click Load unpacked and paste this folder. Chrome then shows a notice about developer-mode extensions: that is expected.${WIN ? '' : ' The picker hides folders that start with a dot: press Cmd+Shift+G and paste the path.'}</p>
${ext ? `<pre>${esc(ext)}</pre><div class="btns">${copyBtn(ext)}<button data-act="extpage">Open the Chrome extensions page</button></div>` : `<p class="sub">The helper folder path appears after the install step passes.</p><div class="btns"><button data-act="extpage">Open the Chrome extensions page</button></div>`}
${tick('sites', 'In the Claude extension\'s settings, per-site access is allowed for the job boards and company sites I will use.')}
${tick('signins', 'I am signed in to the job boards I use and to Google in this Chrome profile.')}
<div class="btns"><button class="go" data-act="chrome" ${!S.core || live ? 'disabled' : ''}>Check Chrome</button></div>${live?.cmd === 'check-chrome' ? '<p class="sub">Checking Chrome…</p>' : ''}${!S.core ? '<p class="sub">Available after the install step passes.</p>' : ''}${S.chromeMsg ? `<p class="bad">${esc(S.chromeMsg)} ${check?.status === 'failed' ? copyLog(check) : ''}</p>` : ''}`;
};
const stepCard = (n, title, st, body) => {
  const ok = st?.ok, locked = st?.locked;
  return `<article class="card step${locked ? ' locked' : ''}"><h2>${n}. ${esc(title)} <span class="chip ${ok ? 'done' : locked ? '' : 'amber'}">${ok ? 'Done' : locked ? 'Waiting' : 'To do'}</span></h2>${ok || locked ? (ok && st.msg ? `<p class="sub">${esc(st.msg)}</p>` : '') : body}</article>`;
};
const renderSetup = () => {
  renderSearch();
  if (!S.loaded) { setIf($('#setup'), '<p class="sub">Checking the setup…</p>'); return; }
  const done = S.base && S.chromeOk;
  const [ack, folder, host, auth, boot, details] = S.steps, busy = S.busy ? `<p class="sub">${esc(S.busy)}</p>` : '';
  const cancelBtn = '<div class="btns"><button data-act="cancel">Cancel</button></div>';
  const yn = (what, yes) => `<p>${esc(what)}</p><div class="btns"><button class="go" data-act="${yes}">Yes, install it</button><button data-act="no">No</button></div>`;
  const askUv = yn('uv (a Python tool) is not installed. Install it with its official installer into the plugin\'s data folder?', 'uv');
  const askTex = yn('No working LaTeX was found. Install TinyTeX (about 250 MB, into the plugin\'s data folder, no admin rights) so resume PDFs can be built?', 'tex');
  const consent = '<p>This installs a Python environment, the app\'s Python package, a LaTeX check for resume PDFs and a copy of the helper extension, all into the plugin\'s data folder. Nothing goes to your PATH.</p><div class="btns"><button class="go" data-act="boot">OK to install</button></div>';
  setIf($('#setup'), `<details data-d="setup-${done ? 'done' : 'todo'}" ${done ? '' : 'open'}><summary data-s="setup">${done ? 'Setup is complete' : 'Setup'}</summary>${[
    stepCard(0, 'Using your Claude plan', ack, `<p>The app starts Claude Code for you, signed in with your own plan. Anthropic's terms tell developers to use API keys and are not clear about apps like this one, so Anthropic may limit or block it. A round uses your plan's limits, and a Pro plan can run out partway through one.</p>${S.ackErr ? `<p class="bad">${esc(S.ackErr)}</p>` : ''}<div class="btns"><a class="btn" href="${esc(DISCLAIMER)}" target="_blank" rel="noopener">Read the disclaimer section</a><button class="go" data-act="ack">I understand</button></div>`),
    stepCard(1, 'Job-search folder', folder, installCard(folder.msg || '')),
    stepCard(2, 'Claude Code and Git', host, installCard(host.msg || '', host.old)),
    stepCard(3, 'Sign in', auth, auth.signedIn
      ? `<p class="bad">Claude Code is signed in with an API key or another account type, not a Claude plan. Claude in Chrome turns off with an API key, and applying needs it. Remove the key (the ANTHROPIC_API_KEY setting), then sign in with your Claude plan.</p>${busy ? `${busy}${cancelBtn}` : '<div class="btns"><button class="go" data-act="login">Sign in with my plan</button><button data-act="recheck">Check again</button></div>'}`
      : `<p>Sign in with your Claude Pro or Max plan. This opens Claude Code's own sign-in in your browser; the app never sees your credentials.</p>${busy ? `${busy}${cancelBtn}` : '<div class="btns"><button class="go" data-act="login">Sign in</button><button data-act="recheck">Retry</button></div>'}`),
    stepCard(4, 'One-time installs', boot, `${S.msg ? `<p class="bad">${esc(S.msg)}</p>` : ''}${busy || (S.ask === 'uv' ? askUv : S.ask === 'tex' ? askTex : consent)}`),
    stepCard(5, 'Your details', details, `<p>${details.resumes ? `${details.resumes} resume PDF found.` : 'Put at least one resume PDF (not a Template) in your resumes folder.'} <button data-open-path="${esc(`${WS}/Default_Resume_Files`)}">Open folder</button></p>
<p>Master resume: drafts the Resume section of Profile.md from your resume files; then fill in the rest and delete its first line.</p><div class="btns"><button class="go" data-run="master-resume" ${!S.core || live ? 'disabled' : ''}>Draft master resume</button><a class="btn" href="#files">Edit Profile.md</a></div>${live?.cmd === 'master-resume' ? '<p class="sub">Drafting your master resume…</p>' : last?.cmd === 'master-resume' && last.status !== 'done' ? `<p class="bad">${STATUS_WORDS[last.status]}. ${esc(lastOf(last, 'error') || lastOf(last, 'say'))} ${last.status === 'failed' ? copyLog(last) : ''}</p>` : ''}
${details.profileMsg ? `<p class="bad">${esc(details.profileMsg)}</p>` : '<p class="sub">Profile.md is filled in.</p>'}
${details.settingsMsg ? `<p class="bad">${esc(details.settingsMsg.replace(/^ohmyjob: /, ''))}</p>` : ''}`),
    stepCard(6, 'Chrome (needed to apply)', { ok: S.chromeOk }, chromeCard()),
  ].join('')}${done ? `<article class="card">${chromeCard()}</article>` : ''}</details>`);
};

// ---------- files ----------
const refreshFileList = async () => {
  const files = [{ name: 'Profile.md', path: `${WS}/Profile.md`, kind: 'profile' }];
  try {
    const yamls = (await ls(`${WS}/Default_Resume_Files`)).filter(e => e.isFile && /\.yaml$/i.test(e.name) && !/^Template/i.test(e.name)).sort((a, b) => a.name.localeCompare(b.name));
    for (const y of yamls) files.push({ name: y.name, path: `${WS}/Default_Resume_Files/${y.name}`, kind: 'resume' });
  } catch { /* folder may not exist yet */ }
  fileItems = files;
};
let loaded = ''; // the editor's text as read or saved: anything else is the person's, and stays
const openFile = async path => {
  editFile = path; editErr = '';
  try { $('#f-text').value = await readText(path); } catch { $('#f-text').value = ''; editErr = 'Could not read the file. It may not exist yet.'; }
  loaded = $('#f-text').value;
  $('#f-text').hidden = false; $('#f-btns').hidden = false;
  renderFileList();
};
const saveFile = async () => {
  const text = $('#f-text').value;
  if (editFile.endsWith('.yaml')) {
    if (!py) { editErr = 'Save for resume yamls is available after the install step passes.'; renderFileList(); return; }
    const r = await exec(py, ['-c', 'import sys,yaml\ntry: yaml.safe_load(sys.stdin.read()); print("ok")\nexcept Exception as e: print(f"ohmyjob: {e}"); sys.exit(3)'], { stdin: text });
    editErr = r.out.trim().startsWith('ok') ? '' : (r.out.trim().split('\n').pop() || 'Could not parse the yaml.');
    if (editErr) { renderFileList(); return; }
  }
  await writeText(editFile, text);
  loaded = text;
  editErr = ''; toast('Saved.');
  await refreshFileList();
  refreshSetup();
};
const renderFileList = () => {
  setIf($('#f-list'), fileItems.map(f => `<button data-fsel="${esc(f.path)}" ${editFile === f.path ? 'aria-current="true"' : ''}>${esc(f.name)}</button>`).join('') || '<p class="empty">No files found.</p>');
  setIf($('#f-err'), editErr ? `<p class="bad">${esc(editErr)}</p>` : '');
  setIf($('#f-head'), editFile ? `<h2>${esc(editFile.split('/').pop())}</h2>` : '');
};

// ---------- events ----------
document.addEventListener('click', e => {
  if (e.target.closest('.ck')) return; // a tick, not a click on the row (the label clicks its box a second time)
  const b = e.target.closest('button, a.nav, tr[data-k]');
  if (!b) return;
  const d = b.dataset;
  if (d.run === 'reconcile') { // not a runner: the card asks first
    if (!blockedStep(d.run)) { round = { choice: new Map(), view: 'pick' }; paint(); $('main').scrollTop = 0; }
  }
  else if (d.round) roundAct(d.round);
  else if (d.gone === 'no') { gone = null; paint(); }
  else if (d.gone) { if (settled()) deleteJobs(); }
  else if (b.id === 'j-del') { if (jpicked.length && !starting && !blockedStep('reconcile')) { gone = { jobs: jpicked, view: 'confirm' }; paint(); } }
  else if (d.run) startRun(d.run, d.args || '');
  else if (d.st !== undefined) { $('#j-q').value = ''; jtab = d.st ? tabOf(d.st) : ''; jstatus = d.st; jpage = 0; location.hash = 'jobs'; }
  else if (d.tab) { jtab = d.tab; jstatus = ''; jpage = 0; renderJobs(); }
  else if (d.fill) { fill.mode = d.fill; paint(); }
  else if (d.set) {
    if (d.set === 'recency_days') setVal(d.set, Number(d.v));
    else if (d.set === 'employment_types' && !d.v) setVal(d.set, []);
    else toggle(d.set, d.v);
    paint();
  }
  else if (d.drop) {
    const next = document.activeElement === b && $(d.drop === 'languages' ? '#s-lang' : `#add-${d.drop}`);
    setVal(d.drop, list(val(d.drop)).filter((_, i) => i !== Number(d.i)));
    paint();
    if (next) next.focus({ preventScroll: true });
  }
  else if (d.k) { job = rows.find(r => String(r._key) === d.k) || null; renderPanel(); }
  else if (d.close) closePanel();
  else if (d.next) {
    chosen = d.next; paint();
    const head = $('#o-foot h2'); // the clicked link is gone: keep a keyboard user at the new step
    head.tabIndex = -1;
    head.focus();
  }
  else if (d.log) {
    const r = runs.find(x => String(x.id) === d.log);
    if (r) copyText([`ohmyjob ${APP_VERSION}, ${r.title}, ${r.status}`, ...r.feed.map(f => f.text)].join('\n'), 'Copied. Read it before you share it: it can hold your name and your jobs.');
  }
  else if (d.retry) loadTracker();
  else if (d.stop) {
    if (!live) return;
    if (d.stop === 'ask' && NEEDS_CHROME.includes(live.cmd)) live.asking = true;
    else if (d.stop === 'no') live.asking = false;
    else stopRun(live);
    paint();
  }
  else if (d.notif) { D.permissions.request(['notifications']).then(x => { notifOk = x.notifications === 'granted'; paint(); }).catch(() => {}); }
  else if (d.reply) { send(live, { type: 'reply', id: d.reply, allow: d.allow === '1' }); }
  else if (d.answer) {
    const card = b.closest('[data-card]'), r = live, c = r?.cards.find(x => x.id === d.answer);
    if (!c) return;
    if (d.skip) { send(r, { type: 'answer', id: d.answer, answers: null }); return; }
    const answers = {};
    $$('fieldset', card).forEach((fs, i) => {
      const other = $('input[type=text]', fs).value.trim(), picked = $$('input:checked', fs).map(x => x.value);
      answers[c.questions[i].question] = other || picked.join(', ');
    });
    send(r, { type: 'answer', id: d.answer, answers });
  }
  else if (d.fsel) openFile(d.fsel);
  else if (b.id === 'f-save') saveFile();
  else if (d.act) doAct(d.act);
  else if (d.copy) copyText(d.copy, 'Copied.');
  else if (d.openPath) D.shell.openPath(d.openPath).catch(err => toast(err.message));
});
// a click on a button of the form leaves the text field focused: nothing moves under the pointer before the click lands
$('#search').addEventListener('mousedown', e => { if (e.target.closest('button')) e.preventDefault(); });
$('#search').addEventListener('input', e => {
  const t = e.target;
  if (t.id === 's-city') setWhere();
  else if (t.id === 's-results') { typed.results = t.value; setVal('results_per_term', t.value.trim() === '' ? saved('results_per_term') : Number(t.value)); }
  else return; // a tag is added by Enter, a comma or leaving the field
  renderSearch();
});
$('#search').addEventListener('change', e => {
  const t = e.target;
  if (t.id === 's-country') setWhere();
  else if (t.id === 's-lang' && t.value) toggle('languages', t.value);
  else if (t.dataset.flag === 'uk_sponsor_only') setVal('uk_sponsor_only', t.checked);
  else if (t.dataset.flag === 'title_filter') setVal('title_filter', t.checked ? 'strict' : 'off');
  else return;
  renderSearch();
});
$('#search').addEventListener('keydown', e => {
  const t = e.target;
  if (!t.dataset.add || !(e.key === 'Enter' || (e.key === ',' && t.dataset.add !== 'exclude_companies'))) return;
  e.preventDefault();
  addTags(t);
  renderSearch();
});
$('#search').addEventListener('focusout', e => {
  const t = e.target;
  if (t.dataset.add && t.value) addTags(t);
  // a typed text with no edit behind it (taken back, or emptied) gives way to the saved value, but not while typing
  else if (t.id === 's-city' && !('location' in edits)) delete typed.city;
  else if (t.id === 's-results' && !('results_per_term' in edits)) delete typed.results;
  else return;
  renderSearch();
});
document.addEventListener('change', e => {
  const k = e.target.dataset?.tick;
  if (k) { S.ticks[k] = e.target.checked; saveState(); }
  const answer = e.target.dataset?.closeKey;
  if (answer && round) { round.choice.set(answer, e.target.value); paint(); }
  const pick = e.target.dataset?.pick;
  if (pick) { fill.picked[e.target.checked ? 'add' : 'delete'](pick); paint(); }
  const mark = e.target.dataset?.mark;
  if (mark) { marked[e.target.checked ? 'add' : 'delete'](mark); renderJobs(); }
  if (e.target.id === 'j-all') {
    for (const b of $$('#j-rows [data-mark]')) marked[e.target.checked ? 'add' : 'delete'](b.dataset.mark);
    renderJobs();
  }
});
$('#j-q').addEventListener('input', () => { jpage = 0; renderJobs(); });
$('#j-status').addEventListener('change', e => { jstatus = e.target.value; jpage = 0; renderJobs(); });
$('#j-sort').addEventListener('change', () => { jpage = 0; renderJobs(); });
document.addEventListener('keydown', e => {
  if (e.key === 'Escape' && job && !$('#ask').open) closePanel(); // the dialog takes that Escape
  else if ((e.key === 'Enter' || e.key === ' ') && e.target.matches('tr[data-k]')) { e.preventDefault(); e.target.click(); }
});
// Escape on the dialog: a delete is cancelled with the ticks kept; the round goes back to its list, answers kept
$('#ask').addEventListener('cancel', () => { if (gone && gone.view !== 'busy') { gone = null; paint(); } else roundAct('back'); });
$('#j-prev').onclick = () => { jpage--; renderJobs(); };
$('#j-next').onclick = () => { jpage++; renderJobs(); };
const route = () => {
  page = ['overview', 'activity', 'jobs', 'setup', 'files'].includes(location.hash.slice(1)) ? location.hash.slice(1) : 'overview';
  if (page === 'files') refreshFileList().then(() => { if ($('#f-text').value === loaded) openFile(editFile || fileItems[0].path); }); // a run may have rewritten it
  if (job && page !== 'jobs') closePanel();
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
  Object.assign(S, { chrome: '', ticks: {}, history: [] }, await jsonAt(`${WS}/.ohmyjob/app-state.json`));
  route();
  setInterval(heartbeat, 1000);
  await refreshSetup();
  if (!location.hash && !S.base) location.hash = 'setup';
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
