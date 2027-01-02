'use strict';
const $ = (s, el = document) => el.querySelector(s), $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = s => String(s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const gb = n => { const g = n / 1e9; return (g < 10 ? g.toFixed(1) : Math.round(g)) + ' GB'; };
let S = null, asking = false;

let hush;
function toast(t) { const el = $('#toast'); el.textContent = t; el.classList.add('on'); clearTimeout(hush); hush = setTimeout(() => el.classList.remove('on'), 4500); }
async function ask(path, body) {
  const r = await fetch('api/' + path, body ? { method: 'POST', headers: { 'X-Spark': '1', 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : {});
  const j = await r.json();
  if (!r.ok) throw Object.assign(new Error(j.error), { status: r.status });
  return j;
}
async function act(path, body = {}) { const j = await ask(path, body); S = j.state; draw(); return j.done; }
const oops = e => toast(e.status ? e.message : "Spark Switch isn't answering");
async function look() {
  if (asking) return;
  asking = true;
  try { S = await ask('state'); $('#lost').hidden = true; draw(); } catch (e) { $('#lost').hidden = false; $('#lost').textContent = e.status === 401 ? 'This device needs the link from the Spark Switch page, on the computer it runs on.' : e.status ? e.message : "Spark Switch isn't answering. Is it still running? Trying again."; }
  asking = false;
}

// ---- drawing: only what changed, so a look at the server never takes the focus away ----
const put = (sel, html) => { const e = $(sel); if (e.was === html) return; const at = e.contains(document.activeElement) ? document.activeElement.dataset.id : null; e.innerHTML = e.was = html; if (at) { const b = $$('[data-id]', e).find(x => x.dataset.id === at); if (b) b.focus(); } };
const STEP = { waiting: 'Getting ready', finishing: 'Letting the old model finish', freeing: 'Making room', loading: 'Loading', 'going back': 'Going back to the old model' };
const time = s => s < 60 ? s + ' s' : Math.floor(s / 60) + ' min ' + s % 60 + ' s';
const meter = (name, part, says) => `<div class="meter"><div><span>${name}</span><span class="num">${says}</span></div><span class="track" role="meter" aria-label="${name}" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${Math.round(part * 100)}"><i class="${part ? '' : 'zero'}" data-w="${Math.min(100, part * 100).toFixed(1)}"></i></span></div>`;

function machine(m) {
  const l = m.look, a = S.profiles.find(p => p.active), part = a && a.also.includes(m.name), tags = [];
  if (part) tags.push(`<span class="pill live"><span class="ell">Carries part of ${esc(a.name)}</span></span>`);
  if (l && l.up) for (const x of l.loaded) { const on = a && a.machine === m.name && (a.model || x.name).replace(/:latest$/, '') === x.name.replace(/:latest$/, ''); tags.push(`<span class="pill ${on ? 'live' : 'ok'}"><span class="ell">${esc(x.name)}${x.bytes ? ', ' + gb(x.bytes) : ''}</span></span>`); }
  if (l && l.up && !tags.length) tags.push(`<span class="pill plain">${m.kind === 'openai' && l.models.length ? l.models.length + ' models, it doesn\'t say which is loaded' : 'No model loaded'}</span>`);
  let meters = '';
  if (l && l.stats) {
    l.stats.gpus.forEach((g, i) => {
      const n = l.stats.gpus.length > 1 ? ' ' + (i + 1) : '';
      if (g.busy !== null) meters += meter('GPU' + n, g.busy / 100, `${g.busy}%${g.temp !== null ? ` · ${g.temp} °C` : ''}${g.watts !== null ? ` · ${g.watts} W` : ''}`);
      if (g.used !== null && g.total) meters += meter('GPU memory' + n, g.used / g.total, `${gb(g.used)} of ${gb(g.total)}`);
    });
    if (l.stats.memory && l.stats.memory.total) meters += meter(l.stats.gpus.length && l.stats.gpus.every(g => g.total === null) ? 'Memory, shared with the GPU' : 'Memory', l.stats.memory.used / l.stats.memory.total, `${gb(l.stats.memory.used)} of ${gb(l.stats.memory.total)}`);
  }
  const says = !l ? '' : !m.stats_url ? '<p class="said">No meters yet. The guide shows how to add them.</p>' : l.stats_says ? `<p class="said bad">Meters: ${esc(l.stats_says)}</p>` : !meters ? '<p class="said">This machine has no meters to read.</p>' : '';
  return `<article class="glass machine"><div class="row"><h3 class="grow ell">${esc(m.name)}</h3><span class="pill ${!l ? 'plain' : l.up ? 'ok' : 'bad'}">${!l ? 'Looking' : l.up ? 'On' : 'No answer'}</span></div><p class="dim where ell">${esc(l && l.stats && l.stats.gpus[0] ? l.stats.gpus[0].name : m.url)}</p><div class="tags">${tags.join('')}</div>${meters}${says}${l && l.says ? `<p class="said bad">${esc(l.says)}</p>` : ''}</article>`;
}
const seen = p => S.machines.find(m => m.name === p.machine)?.look;          // nobody looked yet, which is not the same as not there
function draw() {
  const j = S.job, a = S.profiles.find(p => p.name === S.active), empty = !S.profiles.length;
  $('#mode').hidden = !S.demo; $('#main').hidden = false; $('#gear').hidden = !S.here;
  $('#trouble').hidden = !S.trouble; $('#trouble').textContent = S.trouble;
  $('#sum').textContent = empty ? 'Not set up yet' : `${S.machines.filter(m => m.look && m.look.up).length} of ${S.machines.length} machines on, ${S.answered} answer${S.answered === 1 ? '' : 's'}`;
  $('#over').textContent = j ? 'Changing to' : 'Your apps talk to'; $('#big').textContent = j ? j.to : a ? a.name : 'Nothing yet';
  $('#small').textContent = j ? `${j.stopping ? 'Stopping' : STEP[j.step]}, ${time(j.seconds)}. ${j.from && j.step === 'finishing' && j.waiting ? `${j.waiting} answer${j.waiting === 1 ? '' : 's'} still being written.` : 'Questions wait until it is ready.'}` : a ? [a.model, 'on ' + [a.machine, ...a.also].join(' and ')].filter(Boolean).join(' ') : empty ? 'Add your machines in Setup.' : 'Pick a model below.';
  put('#doing', j ? `<span class="spin"></span>${j.step === 'finishing' && j.waiting ? '<button data-id="hurry" data-do="hurry">Don\'t wait</button>' : ''}${j.step === 'going back' ? '' : '<button data-id="stop" data-do="cancel">Stop</button>'}` : '');
  put('#profiles', S.profiles.map(p => { const to = j && j.to === p.name, on = p.active; return `<button data-id="${esc(p.name)}" data-profile="${esc(p.name)}" aria-pressed="${on && !j}"><b>${esc(p.name)}</b><span>${esc([p.model, [p.machine, ...p.also].join(' and ')].filter(Boolean).join(' · '))}</span><span class="pill ${to ? 'warn' : on ? 'live' : p.loaded ? 'ok' : p.ready || !seen(p) ? 'plain' : 'bad'}">${to ? 'Loading' : on ? 'Active' : p.loaded ? 'Loaded' : p.ready || !seen(p) ? 'Switch to it' : 'Not there'}</span></button>`; }).join('') || '<p class="dim">Nothing to switch between yet.</p>');
  put('#machines', S.machines.map(machine).join('') || '<p class="dim">No machines yet.</p>');
  $$('#machines [data-w]').forEach(i => { i.style.width = i.dataset.w + '%'; });
  const row = (k, v, hide) => `<div><dt>${k}</dt><dd><code>${hide ? '••••••••••••' : esc(v)}</code><button data-id="${k}" data-copy="${esc(v)}">Copy</button></dd></div>`;
  put('#facts', row('Address (base URL)', S.url) + row('Model', 'spark') + (S.lan && S.here ? row('Address for other devices', S.lan) + row('API key for other devices', S.lan_key, true) : '') + (S.here && !S.lan ? '<div><dt>API key</dt><dd class="dim"><span>Not needed on this computer. If an app insists, type anything. For other devices, start it with <span class="nb">--lan</span>.</span></dd></div>' : ''));
  if (empty && S.here && !draw.asked) { draw.asked = true; setup(); }
}

// ---- doing ----
document.addEventListener('click', async e => {
  const b = e.target.closest('button');
  if (!b) return;
  if ('close' in b.dataset) return b.closest('dialog').close();
  if (b.dataset.copy) { try { await navigator.clipboard.writeText(b.dataset.copy); toast('Copied'); } catch { toast("The browser didn't allow it. Select the text instead"); } }
  if (b.dataset.do) act(b.dataset.do).catch(oops);
  if (b.dataset.profile && !(S.active === b.dataset.profile && !S.job && S.profiles.find(p => p.name === S.active).loaded)) act('switch', { profile: b.dataset.profile }).catch(oops);
});
$('#gear').onclick = () => setup();

let talk = null;
$('#try').onsubmit = async e => {
  e.preventDefault();
  const q = $('#say').value.trim(), out = $('#answer'), began = performance.now();
  if (!q) return;
  if (talk) talk.abort();
  const mine = talk = new AbortController();
  out.textContent = '…'; $('#by').textContent = '';
  try {
    const r = await fetch('v1/chat/completions', { method: 'POST', signal: mine.signal, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ model: 'spark', stream: true, messages: [{ role: 'user', content: q }] }) });
    if (!r.ok) { const j = await r.json(); throw new Error((j.error && j.error.message) || 'Error ' + r.status); }
    const reader = r.body.getReader(), text = new TextDecoder(); let left = '', said = '', thinking = false;
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      left += text.decode(value, { stream: true });
      const lines = left.split('\n'); left = lines.pop();
      for (const l of lines) {
        if (!l.startsWith('data:') || l.includes('[DONE]')) continue;
        const j = JSON.parse(l.slice(5));
        if (j.error) throw new Error(j.error.message || j.error);
        const d = (j.choices && j.choices[0] && j.choices[0].delta) || {};
        said += d.content || ''; thinking ||= !!(d.reasoning_content || d.reasoning);
        if (mine === talk) out.textContent = said || (thinking ? 'Thinking…' : '…');
      }
    }
    if (mine === talk) { if (!said) out.textContent = 'The answer was empty.'; $('#by').textContent = `${r.headers.get('X-Spark-Model')} on ${r.headers.get('X-Spark-Machine')}, ${((performance.now() - began) / 1000).toFixed(1)} s${S.demo ? ', made up' : ''}`; look(); }
  } catch (x) { if (mine === talk && x.name !== 'AbortError') out.textContent = x.message === 'Failed to fetch' || x.message === 'network error' ? 'The answer was cut off.' : x.message; }
};

(async () => {
  const key = decodeURIComponent(location.hash.slice(1));
  if (key) { history.replaceState(null, '', location.pathname); try { await ask('pair', { key }); } catch (e) { oops(e); } }
  look();
  setInterval(() => { if (!document.hidden) look(); }, 1500);
})();
document.addEventListener('visibilitychange', () => { if (!document.hidden) look(); });
