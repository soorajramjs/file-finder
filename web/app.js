const $ = s => document.querySelector(s);
const token = $('meta[name=token]').content;
const talk = $('#talk'), box = $('#q'), mat = $('#mat');
let before = null, showing = 0;

async function call(path, body = {}) {
  const r = await fetch('/api/' + path, {method: 'POST', headers: {'X-Token': token}, body: JSON.stringify(body)});
  if (r.status === 403) { location.reload(); throw new Error('Reconnecting…'); }    // the finder was restarted
  if (!r.ok) throw new Error((await r.json()).error);
  return r;
}
const api = async (path, body) => (await call(path, body)).json();

// Everything from a file goes in as plain text, never as HTML.
function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  return e;
}

const FAMILY = {pdf: 'pdf', pptx: 'slides', ppt: 'slides', xlsx: 'sheet', xls: 'sheet', xlsm: 'sheet', csv: 'sheet', tsv: 'sheet', docx: 'word', doc: 'word'};
const RUNS = ['exe', 'msi', 'bat', 'cmd', 'apk', 'js', 'py', 'skill', 'winmd', 'jar', 'ps1', 'vbs'];
const size = b => b > 1e9 ? (b / 1e9).toFixed(1) + ' GB' : b > 1e6 ? (b / 1e6).toFixed(1) + ' MB' : Math.max(1, Math.round(b / 1e3)) + ' KB';

function act(label, path, id, name) {
  const b = el('button', path, label);
  b.type = 'button';
  b.setAttribute('aria-label', `${label}: ${name}`);
  b.onclick = async () => {
    try { await api(path, {id}); } catch (e) { b.replaceWith(el('span', 'gone', e.message)); }
  };
  return b;
}

// The paper itself: a real page, the corner of a sheet, or the opening lines.
function paper(f, terms, find) {
  const p = el('div', 'paper ' + (FAMILY[f.ext] || 'other'));
  p.append(el('span', 'ext', f.ext ? f.ext.toUpperCase() : 'FILE'));
  const body = el('div', 'body');
  p.append(body);
  call('preview', {id: f.id, terms, find}).then(async r => {
    if (r.headers.get('Content-Type').startsWith('image/')) {
      const img = el('img');
      img.alt = '';
      img.onload = () => { if (img.naturalWidth > img.naturalHeight) p.classList.add('wide'); URL.revokeObjectURL(img.src); };
      img.src = URL.createObjectURL(await r.blob());
      return body.replaceChildren(img);
    }
    const d = await r.json();
    if (d.rows) {
      p.classList.add('wide');
      const t = el('table');
      d.rows.forEach(row => { const tr = el('tr'); row.forEach(c => tr.append(el('td', '', c))); t.append(tr); });
      body.replaceChildren(t);
    } else if (d.lines) {
      body.replaceChildren(...d.lines.map(x => el('p', '', x)));
    } else p.classList.add('blank');
  }).catch(() => p.classList.add('blank'));
  return p;
}

function snippet(f) {
  if (!f.snippet && f.status === 'ok') return '';
  if (!f.snippet) return el('p', 'none', f.status === 'locked' ? 'Password protected, so matched by name only.' : 'No readable text inside, so matched by name only.');
  const p = el('p', 'snip');
  f.snippet.split(/(\x01[^\x02]*\x02)/).forEach(t => p.append(t[0] === '\x01' ? el('mark', '', t.slice(1, -1)) : t));
  return p;
}

function card(f, terms, lead) {
  const c = el('article', lead ? 'lead' : 'small');
  const info = el('div', 'info');
  info.append(el(lead ? 'h2' : 'h3', '', f.name), el('p', 'meta', [f.where || 'Downloads', f.date, size(f.size)].join(' · ')), snippet(f));
  const a = el('div', 'acts');
  if (!RUNS.includes(f.ext)) a.append(act('Open', 'open', f.id, f.name));
  a.append(act('Show in folder', 'show', f.id, f.name));
  info.append(a);
  if (f.twins.length) {
    const d = el('details'), ul = el('ul');
    d.append(el('summary', '', [f.copies > 1 && `${f.copies - 1} more with the same text`, f.versions && `${f.versions} other version${f.versions > 1 ? 's' : ''}`].filter(Boolean).join(', ')));
    f.twins.forEach(t => {
      const li = el('li');
      li.append(el('span', '', `${t.name} · ${t.date} · ${size(t.size)}`), act('Show in folder', 'show', t.id, t.name));
      ul.append(li);
    });
    d.append(ul);
    info.append(d);
  }
  c.append(paper(f, terms, lead), info);
  return c;
}

function lay(cards, terms, title, total = cards.length, more = null) {
  mat.replaceChildren();
  if (title) mat.append(el('h2', 'title', title));
  if (!cards.length) return mat.append(el('p', 'bare', 'Nothing on the mat. Try another word you remember, or drop the file type or date.'));
  if (!title) mat.append(card(cards[0], terms, true));
  const rest = el('div', 'rest');
  cards.slice(title ? 0 : 1).forEach(f => rest.append(card(f, terms, false)));
  mat.append(rest);
  if (total > cards.length && more) {
    let shown = cards.length;
    const foot = el('div', 'more'), count = el('p', '', `Showing ${shown} of ${total}, best match first`), b = el('button', '', 'Show more');
    b.type = 'button';
    b.onclick = async () => {
      b.disabled = true;
      try {
        const next = (await more(shown + 12)).slice(shown);
        next.forEach(f => rest.append(card(f, terms, false)));
        shown += next.length;
        count.textContent = `Showing ${shown} of ${total}, best match first`;
        if (shown >= total || !next.length) b.remove();
      } catch (e) { count.textContent = e.message; }
      b.disabled = false;
    };
    foot.append(count, b);
    mat.append(foot);
  }
  mat.scrollTop = 0;
}

async function ask(text) {
  const mine = ++showing;
  $('.hint')?.remove();
  const turn = el('button', 'turn');
  turn.type = 'button';
  turn.append(el('span', 'you', text));
  const say = el('span', 'say', 'Looking…');
  turn.append(say);
  talk.append(turn);
  talk.scrollTop = talk.scrollHeight;
  const pick = () => { talk.querySelectorAll('.turn').forEach(t => t.toggleAttribute('data-on', t === turn)); };
  pick();
  try {
    const asked = before;
    const r = await api('ask', {text, before: asked});
    const more = async limit => (await api('ask', {text, before: asked, limit})).results;
    say.textContent = r.say;
    const c = r.context, useful = c.terms.length || c.exts || c.span;
    if (useful) before = c;
    const show = () => { pick(); if (useful) { before = c; lay(r.results, r.marks || c.terms, null, r.total, more); } };
    turn.onclick = () => { showing++; show(); };      // an earlier question brings its papers back
    if (mine === showing) show();
    $('#narrow').hidden = !before;
  } catch (e) {
    say.textContent = e instanceof TypeError ? 'The finder has stopped. Start it again with “Find my files.bat”.' : e.message;
  }
  talk.scrollTop = talk.scrollHeight;
}

async function start() {
  const mine = ++showing;
  before = null;
  $('#narrow').hidden = true;
  talk.replaceChildren();
  const h = el('div', 'hint');
  h.append(el('p', '', 'Tell me a topic, a name inside the file, its type, or roughly when you got it.'));
  ['rent agreement', 'slides from last month', 'spreadsheets from this week'].forEach(t => {
    const b = el('button', '', t);
    b.type = 'button';
    b.onclick = () => ask(t);
    h.append(b);
  });
  talk.append(h);
  box.focus();
  const r = await api('recent').catch(() => []);
  if (mine === showing && r.length) lay(r, [], 'Newest in Downloads');
}

$('#form').onsubmit = e => {
  e.preventDefault();
  const t = box.value.trim();
  if (t) { box.value = ''; ask(t); }
};
$('#narrow').onclick = e => { if (e.target.tagName === 'BUTTON') ask(e.target.textContent); };
$('#fresh').onclick = start;
$('#again').onclick = async () => { await api('refresh').catch(() => {}); setTimeout(status, 300); };

async function status() {
  try {
    const s = await api('status');
    $('#status').textContent = s.busy || (s.ready ? `${s.files.toLocaleString('en-IN')} files, ready` : 'Warming up…');
  } catch { $('#status').textContent = 'Stopped'; }
}
start();
status();
setInterval(status, 4000);
