'use strict';
// Setup: a list of machines, and of the models on them. Nothing changes until Save.
let M = [], P = [];
async function setup() {
  M = S.machines.map(m => ({ was: m.name, name: m.name, url: m.url, kind: m.kind, stats: m.stats_url, models: m.look ? m.look.models : [] }));
  P = S.profiles.map(p => ({ was: p.name, name: p.name, machine: p.machine, model: p.model, also: p.also, on: true, commands: p.commands }));
  $('#wrong').textContent = ''; $('#url').value = '';
  $('#where').textContent = S.demo ? 'The demo keeps nothing: changes are gone when you stop it.' : `Saved in ${S.file}. Start commands, keys, meters of other machines and models spread over two machines go in that file too: see the guide.`;
  lists(); $('#setup').showModal();
  if (!M.length) {
    $('#wrong').textContent = 'Looking for engines on this computer…';
    try { for (const f of await act('find')) add(f, true); $('#wrong').textContent = M.length ? '' : 'No engine answers on this computer. Enter an address below.'; } catch (e) { $('#wrong').textContent = e.message; }
  }
}
function add(f, here) {
  if (M.some(m => m.url === f.url)) return;
  const base = here ? 'This computer' : new URL(f.url).hostname; let name = base, n = 2;
  while (M.some(m => m.name === name)) name = `${base} ${n++}`;
  M.push({ name, url: f.url, kind: f.kind, stats: here || ['localhost', '127.0.0.1'].includes(new URL(f.url).hostname) ? 'here' : '', models: f.models });
  lists();
}
function lists() {
  $('#ms').innerHTML = M.map((m, i) => `<li><input data-m="${i}" value="${esc(m.name)}" maxlength="60" aria-label="Name of the machine at ${esc(m.url)}"><span class="grow ell dim">${esc(m.url)}, ${m.kind === 'ollama' ? 'Ollama' : 'OpenAI style'}</span><button type="button" data-drop="${i}" aria-label="Remove ${esc(m.name)}">Remove</button></li>`).join('');
  for (const m of M) for (const x of m.models) if (!P.some(p => p.machine === m.name && p.model.replace(/:latest$/, '') === x.replace(/:latest$/, ''))) P.push({ name: '', model: x, machine: m.name, also: [], on: !m.was && P.filter(p => p.on).length < 6 && !/embed|rerank|^bge/i.test(x) });
  $('#ps').innerHTML = P.map((p, i) => `<li><div class="grow"><input data-p="${i}" value="${esc(p.name)}" maxlength="60" placeholder="${esc(p.model || 'Name')}" aria-label="Your name for ${esc(p.model || p.name)}"><small class="ell">${esc([p.model, [p.machine, ...p.also].join(' and '), p.commands ? 'has a start command' : ''].filter(Boolean).join(' · '))}</small></div><button type="button" class="toggle" role="switch" aria-checked="${p.on}" data-on="${i}" aria-label="Use ${esc(p.model || p.name)}"></button></li>`).join('') || '<p class="dim">Add a machine first.</p>';
}
$('#setup').addEventListener('input', e => {
  const d = e.target.dataset;
  if (d.m) { const m = M[d.m], old = m.name; m.name = e.target.value; for (const p of P) { if (p.machine === old) p.machine = m.name; p.also = p.also.map(a => a === old ? m.name : a); } }
  if (d.p) { P[d.p].name = e.target.value; if (!P[d.p].on) { P[d.p].on = true; $(`[data-on="${d.p}"]`).setAttribute('aria-checked', 'true'); } }
});
$('#setup').addEventListener('click', e => {
  const b = e.target.closest('button'); if (!b) return;
  if (b.dataset.drop) { const [m] = M.splice(b.dataset.drop, 1); P = P.filter(p => p.machine !== m.name && !p.also.includes(m.name)); lists(); }
  if (b.dataset.on) { P[b.dataset.on].on = !P[b.dataset.on].on; b.setAttribute('aria-checked', P[b.dataset.on].on); }
});
$('#addm').onsubmit = async e => {
  e.preventDefault(); const url = $('#url').value.trim(); if (!url) return;
  $('#wrong').textContent = 'Looking…';
  try { for (const f of await act('find', { url: /^https?:\/\//.test(url) ? url : 'http://' + url })) add(f); $('#wrong').textContent = ''; $('#url').value = ''; } catch (x) { $('#wrong').textContent = x.status ? x.message : "Spark Switch isn't answering"; }
};
$('#save').onclick = async () => {
  try {
    await act('setup', { machines: M.map(({ was, name, url, kind, stats }) => ({ was, name, url, kind, stats })), profiles: P.filter(p => p.on).map(({ was, name, machine, model, also }) => ({ was, name: name.trim() || model, machine, model, also })) });
    $('#setup').close(); toast(S.active ? 'Saved' : 'Saved. Now pick a model');
  } catch (x) { $('#wrong').textContent = x.status ? x.message : "Spark Switch isn't answering"; }
};
