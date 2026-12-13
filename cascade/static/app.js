// The demo page: polls the demo's state once a second and draws the business column.
// The right side is the real LittleHorse dashboard, kept centered on the step the order is on.

const $ = id => document.getElementById(id);
const esc = t => String(t).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;').replace(/'/g, '&#39;');
// Redraw only what changed: rebuilding a button in the middle of a click would lose the click.
function draw(el, html) {
  if (el.drawn === html) return false;
  el.drawn = html; el.innerHTML = html;
  return true;
}

// ---- talking to the demo app ---------------------------------------------------------------
async function api(path, options) {
  const r = await fetch('/api/' + path, options);
  const data = await r.json();
  if (!r.ok) throw new Error(data.error || r.statusText);
  return data;
}
function showError(e) { $('err').hidden = !e; $('err').textContent = e ? 'Something went wrong: ' + e : ''; }

async function post(action) {
  try {
    const r = await api('act/' + action, {method: 'POST'});
    $('msg').textContent = r.msg; showError('');
  } catch (e) { showError(e.message); }
  if (action === 'load' || action === 'revert') setView('process');
  if (['submit', 'reset', 'restart'].includes(action)) setView('order');
  refresh();
}

// ---- the LittleHorse panel -----------------------------------------------------------------
// Each new view loads in a hidden frame and is swapped in once it has drawn, so it never flashes blank.
let view = 'order', lastLoaded = '', target = '', processName = 'cascade-demo-order', orderUrl = '', orderExists = false;
let shown = 0, made = 0;
const viewUrl = v => ({process: `/default/wfSpec/${processName}`, workers: '/default/taskDef/create-sales-order'})[v];

function setView(v) {
  view = v; lastLoaded = '';
  document.querySelectorAll('#ctl .views button').forEach(b => b.classList.toggle('cur', b.dataset.t === v));
  if (v !== 'order') load(viewUrl(v));
}
document.querySelectorAll('#ctl .views button').forEach(b => b.onclick = () => { setView(b.dataset.t); refresh(); });

function load(url) {
  const box = $('frames'), next = document.createElement('iframe'), n = ++made;
  next.title = 'LittleHorse dashboard'; next.style.visibility = 'hidden'; next.src = url + (url.includes('?') ? '&' : '?') + 't=' + Date.now();
  next.dataset.n = n;
  next.onload = () => whenDrawn(next, () => {
    const hasDiagram = !!(next.contentDocument && next.contentDocument.querySelector('.react-flow__pane'));
    zoomTo(next);
    setTimeout(() => {
      if (n < shown) { next.remove(); return; }  // a newer view is already up
      shown = n; next.style.visibility = 'visible'; next.classList.add('shown');
      box.querySelectorAll('iframe').forEach(f => { if (f !== next && +f.dataset.n < n) f.remove(); });
    }, hasDiagram ? 2000 : 300);
  });
  box.appendChild(next);
}
const frame = () => document.querySelector('#frames iframe.shown');

function whenDrawn(f, then, tries = 0) {
  const d = f.contentDocument;
  if (d && d.querySelector('.react-flow__node')) return setTimeout(then, 300);
  if (tries > (view === 'workers' ? 8 : 30)) return then();  // pages without a diagram
  setTimeout(() => whenDrawn(f, then, tries + 1), 100);
}

// Steps that run in their own thread show in the main diagram as the step that started the thread.
const IN_THREAD = {'create-sales-order': '-erp-START_THREAD', 'reserve-inventory': '-inventory-START_THREAD',
  'release-inventory': 'collect-deposit', 'issue-credit-memo': 'collect-deposit', 'cascade-confirm-reversal': 'collect-deposit'};

// The dashboard is served from this page's address, so the page can move its diagram the way a person
// would with the mouse: drag until the wanted step is drawn (it only draws what is on screen), center it, zoom in.
function zoomTo(f) {
  const d = f.contentDocument; if (!d) return;
  const pane = d.querySelector('.react-flow__pane'); if (!pane) return;
  const fit = d.querySelector('.react-flow__controls-fitview');
  const w = d.defaultView, o = {bubbles: true, cancelable: true, button: 0, buttons: 1, view: w};
  const wheel = (x, y, dy, n) => { for (let i = 0; i < n; i++) pane.dispatchEvent(new WheelEvent('wheel', {deltaY: dy, clientX: x, clientY: y, bubbles: true, cancelable: true})); };
  const drag = (x, y, dx, dy) => {
    pane.dispatchEvent(new MouseEvent('mousedown', {...o, clientX: x, clientY: y}));
    w.dispatchEvent(new MouseEvent('mousemove', {...o, clientX: x + dx / 2, clientY: y + dy / 2}));
    w.dispatchEvent(new MouseEvent('mousemove', {...o, clientX: x + dx, clientY: y + dy}));
    w.dispatchEvent(new MouseEvent('mouseup', {...o, clientX: x + dx, clientY: y + dy}));
  };
  // What to look for. Process view: the start of the process, at the left, so it reads as the process and
  // not one order's place in it (the whole diagram is too wide to read at the dashboard's smallest zoom).
  // Order view: the step the order is on now; when the order is finished, the end of the process.
  const want = [];
  if (view === 'process') want.push('credit-brief');
  else if (target) { const k = Object.keys(IN_THREAD).find(k => target.includes(k)); want.push(k ? IN_THREAD[k] : target); }
  if (!want.length) want.push(orderExists ? '@end' : 'credit-brief');  // finished: where it ended; no order yet: the start
  const nodes = () => [...d.querySelectorAll('.react-flow__node')];
  const moves = [400, 400, 400, -1600, -400, -400, -400, -400, -400, -400];
  let wi = 0, i = 0;
  const find = () => {
    if (want[wi] !== '@end') return nodes().find(n => n.dataset.id.includes(want[wi]));
    if (i < moves.length) return null;
    return nodes().reduce((a, n) => !a || parseInt(n.dataset.id, 10) > parseInt(a.dataset.id, 10) ? n : a, null);
  };
  const p = pane.getBoundingClientRect(), cx = p.x + p.width * (view === 'process' ? 0.25 : 0.5), cy = p.y + p.height / 2;
  (function step() {
    const el = find();
    if (!el) {
      if (i < moves.length) { drag(cx, cy, moves[i++], 0); return setTimeout(step, 150); }
      if (++wi < want.length) { i = 0; if (fit) fit.click(); return setTimeout(step, 300); }
      if (fit) fit.click();  // nothing found: the whole diagram rather than an empty patch
      return;
    }
    const r = el.getBoundingClientRect();
    drag(r.x + r.width / 2, r.y + r.height / 2, cx - (r.x + r.width / 2), cy - (r.y + r.height / 2));
    setTimeout(() => {
      const scale = parseFloat((d.querySelector('.react-flow__viewport').style.transform.match(/scale\(([\d.]+)\)/) || [0, 1])[1]);
      wheel(cx, cy, -120, Math.max(0, Math.round(Math.log(0.9 / scale) / Math.log(1.2))));  // each notch is about x1.2
    }, 150);
  })();
}

// ---- the business column -------------------------------------------------------------------
let selected = null;  // the step whose code is showing

function showSteps(steps) {
  draw($('steps'), steps.map(x =>
    `<button type="button" class="step ${x.kind}${x.undo ? ' undo' : ''}${x.label === selected ? ' sel' : ''}" data-l="${esc(x.label)}">` +
    `<span class="dot"></span>${esc(x.label)}<span class="code">view code</span><span class="w">${esc(x.word)}</span></button>`).join(''));
  const box = $('spec'), x = steps.find(s => s.label === selected);
  box.hidden = !x;
  if (x) draw(box, `<div class="h">The code that defines “${esc(x.label)}” · process.py</div>` +
    x.code.map(([n, l]) => `<span class="n">${n}</span>${esc(l)}`).join('\n'));
}
$('steps').onclick = e => {
  const b = e.target.closest('.step');
  if (b) { selected = selected === b.dataset.l ? null : b.dataset.l; refresh(); }
};

function decision(a) {
  return `<div class="dec"><div class="t">${esc(a.title)}</div>` +
    (a.tag ? `<div class="tag">${esc(a.tag)}</div>` : '') + (a.lead ? `<div class="lead">${esc(a.lead)}</div>` : '') +
    `<ul>${a.facts.map(f => `<li>${esc(f)}</li>`).join('')}</ul>` +
    `<div class="b">${a.buttons.map(([v, l]) => `<button type="button" data-v="${v}" class="${v === a.suggested ? 'sug' : ''}">${esc(l)}</button>`).join('')}` +
    (a.suggested ? '<span class="hint">Outlined: what the credit brief suggests. The decision is yours.</span>' : '') + `</div>` +
    (a.note ? `<div class="note">${esc(a.note)}</div>` : '') + `</div>`;
}
function showAction(a) {
  $('act').hidden = !a;
  draw($('act'), a ? `<div class="scr">${esc(a.whose)}</div><div class="app"><div class="bar">${esc(a.app)}<span>· ${esc(a.who)}</span></div>${decision(a)}</div>` : '');
}
$('act').onclick = e => { const b = e.target.closest('button[data-v]'); if (b) post(b.dataset.v); };

function showChat(msgs) {
  const log = $('log');
  const changed = draw(log, msgs.map(m => {
    const from = m.who === 'dana' ? '' : '<div class="from">Order desk (sample)</div>';
    if (m.type === 'card') return `<div class="m assistant card">${from}<div>${esc(m.text)}</div>` +
      m.lines.map(l => `<div class="ln">${esc(l)}</div>`).join('') + `<button type="button" class="sub">Looks good, submit</button></div>`;
    return `<div class="m ${m.who} ${m.type} ${m.tone || ''}">${from}${esc(m.text)}</div>`;
  }).join(''));
  if (changed) log.scrollTop = log.scrollHeight;
}
$('log').onclick = e => { if (e.target.closest('.sub')) post('submit'); };
$('say').onsubmit = async e => {
  e.preventDefault();
  const t = $('txt');
  if (!t.value.trim()) return;
  try { await api('chat', {method: 'POST', body: JSON.stringify({text: t.value})}); t.value = ''; } catch (err) { showError(err.message); }
  refresh();
};

function showSystems(r, up, order) {
  const tile = (name, value, extra) => `<div class="sys${up ? '' : ' off'}"><div class="n">${esc(name)}</div>` +
    `<div class="v${value ? '' : ' none'}">${esc(up ? (value || 'Nothing yet') : 'Offline')}</div>${up && extra ? `<div class="x">${esc(extra)}</div>` : ''}</div>`;
  const erpExtra = [r.memo ? `Credit memo ${r.memo} issued` : '', r.erp_repeats ? `Repeat order refused (${r.erp_repeats})` : ''].filter(Boolean).join(' · ');
  draw($('systems'), '<div class="h">Cascade&#39;s systems (mock)</div>' +
    tile('CRM', r.crm ? `Opportunity: ${r.crm}` : '') +
    tile('ERP', r.erp ? `Sales order ${order} posted` : '', erpExtra) +
    tile('Inventory', {reserved: '2 units reserved', released: 'Reservation released'}[r.inventory] || '') +
    tile('Payments', {received: 'Deposit $54,000 received', returned: 'Deposit $54,000 returned'}[r.payment] || ''));
}

// ---- presenter controls --------------------------------------------------------------------
const WORDS = {sys: ['online', 'offline'], fail: ['clears', 'bounces']};
function setSwitch(id, on) {
  $(id).setAttribute('aria-checked', on ? 'true' : 'false');
  $(id + '-w').textContent = WORDS[id][on ? 0 : 1];
}
$('sys').onclick = () => post($('sys').getAttribute('aria-checked') === 'true' ? 'crash' : 'restart');
$('fail').onclick = () => post('fail');
document.querySelectorAll('#ctl .acts button').forEach(b => b.onclick = () => post(b.dataset.a));

// ---- the loop ------------------------------------------------------------------------------
let asked = 0;
async function refresh() {
  const n = ++asked;
  let s;
  try { s = await api('state'); } catch (e) { showError(e.message === 'Failed to fetch' ? 'the demo app is not responding. Is it running?' : e.message); return; }
  if (n !== asked) return;  // a newer answer is on its way
  if ($('err').textContent.startsWith('Something went wrong: the demo app')) showError('');
  processName = s.process; orderUrl = '/default/wfRun/' + s.order; orderExists = s.exists;
  const now = s.steps.find(x => ['active', 'warn', 'failed'].includes(x.kind) && x.node);
  target = now ? now.node : '';
  $('ordername').textContent = `${s.order} · Halvorsen Aggregates`;
  $('status').textContent = s.exists ? `${s.status} · process version ${s.version}` : 'No order yet';
  if (s.notice) $('msg').textContent = s.notice;
  $('down').hidden = s.systems;
  setSwitch('sys', s.systems); setSwitch('fail', !s.fail);
  showChat(s.chat); showAction(s.action); showSteps(s.steps); showSystems(s.records, s.systems, s.order);
  // Reload the LittleHorse view when a step changes, but not while the presenter is clicking inside it.
  const sig = s.order + JSON.stringify(s.steps.map(x => x.word));
  if (view === 'order' && sig !== lastLoaded && document.activeElement !== frame()) {
    lastLoaded = sig;
    load(s.exists ? orderUrl : `/default/wfSpec/${processName}`);
  }
}
async function poll() { await refresh(); setTimeout(poll, 1000); }
setView('order'); poll();
