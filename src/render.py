"""Static HTML report: a day calendar with one column per project, plus that day's
week as a table. No LLM, no network.

All day documents are embedded as JSON; a small script draws the selected day.
"""

import json
from pathlib import Path

from parse import MOMENT_GAP

TURN_TEXT_KEPT = 300
SLOTS = 8  # categorical colors; projects beyond get the neutral "other" color
COLOR_MIN_MINUTES = 60  # a project needs this much total time to claim a color

CSS = """
.viz-root{color-scheme:light;
 --bg:#f6f6f4;--surface-1:#fcfcfb;--line:#e6e5e0;--line-strong:#d3d2cc;
 --text-primary:#0b0b0b;--text-secondary:#52514e;--text-muted:#7a7974;
 --s1:#2a78d6;--s2:#eb6834;--s3:#1baf7a;--s4:#eda100;--s5:#e87ba4;--s6:#008300;--s7:#6250d6;--s8:#e34948;--s0:#8a8983;
 --tint:16%;--focus:#2a78d6}
@media (prefers-color-scheme:dark){:root:where(:not([data-theme="light"])) .viz-root{color-scheme:dark;
 --bg:#121211;--surface-1:#1a1a19;--line:#2c2c2a;--line-strong:#3d3d3a;
 --text-primary:#f0efec;--text-secondary:#c3c2b7;--text-muted:#8f8e87;
 --s1:#3987e5;--s2:#d95926;--s3:#199e70;--s4:#c98500;--s5:#d55181;--s6:#0ca30c;--s7:#9085e9;--s8:#e66767;--s0:#77766f;
 --tint:26%;--focus:#3987e5}}
:root[data-theme="dark"] .viz-root{color-scheme:dark;
 --bg:#121211;--surface-1:#1a1a19;--line:#2c2c2a;--line-strong:#3d3d3a;
 --text-primary:#f0efec;--text-secondary:#c3c2b7;--text-muted:#8f8e87;
 --s1:#3987e5;--s2:#d95926;--s3:#199e70;--s4:#c98500;--s5:#d55181;--s6:#0ca30c;--s7:#9085e9;--s8:#e66767;--s0:#77766f;
 --tint:26%;--focus:#3987e5}
*{box-sizing:border-box}
html,body{margin:0}
body.viz-root{background:var(--bg);color:var(--text-primary);font:14px/1.45 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}
main{max-width:1240px;margin:0 auto;padding:24px 16px 64px}
button{font:inherit;color:inherit;background:var(--surface-1);border:1px solid var(--line-strong);border-radius:6px;padding:4px 10px;cursor:pointer}
button:hover:not(:disabled){border-color:var(--text-muted)}
button:disabled{opacity:.4;cursor:default}
button:focus-visible,.block:focus-visible,.turn:focus-visible{outline:2px solid var(--focus);outline-offset:1px}
.nav{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.nav h1{font-size:20px;margin:0 8px 0 4px;font-weight:600}
.nav .total{color:var(--text-secondary)}
.chip{display:flex;align-items:center;gap:6px;color:var(--text-secondary)}
.sw{width:10px;height:10px;border-radius:3px;background:var(--c);flex:none}
.cal-box{position:relative;margin-top:16px}
.cal-wrap{height:672px;overflow:auto;background:var(--surface-1);border:1px solid var(--line);border-radius:10px;overscroll-behavior:contain}
.cal{display:grid;min-width:100%}
.corner{position:sticky;left:0;top:0;z-index:4;background:var(--surface-1);border-bottom:1px solid var(--line-strong)}
.dhead{position:sticky;top:0;z-index:3;background:var(--surface-1);padding:8px 8px 6px;border-left:1px solid var(--line);border-bottom:1px solid var(--line-strong)}
.dhead .d{font-weight:600;display:flex;align-items:center;gap:6px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.dhead .t{color:var(--text-muted);font-size:12px;font-variant-numeric:tabular-nums;white-space:nowrap}
.dhead .t b{color:var(--text-primary);font-weight:600}
.hours{position:sticky;left:0;z-index:2;background:var(--surface-1)}
.hours div{position:absolute;right:8px;font-size:11px;color:var(--text-muted);font-variant-numeric:tabular-nums}
.col{--bw:42%;position:relative;border-left:1px solid var(--line);background-image:linear-gradient(var(--line) 1px,transparent 1px);background-size:100% var(--ph)}
.foot{position:sticky;bottom:0;z-index:3;height:0}
.foot.corner{left:0;z-index:4;border:0}
.ind{position:absolute;left:50%;transform:translateX(-50%);z-index:5;font-size:11px;padding:1px 8px;border-radius:999px;white-space:nowrap;
 background:var(--surface-1);border:1px solid var(--line-strong);color:var(--text-secondary);box-shadow:0 1px 4px rgb(0 0 0 / .12)}
.ind.up{top:calc(100% + 6px)}
.ind.down{bottom:6px}
.more{position:absolute;top:50%;transform:translateY(-50%);z-index:6;font-size:12px;border-radius:999px;padding:4px 10px;
 box-shadow:0 2px 8px rgb(0 0 0 / .15);color:var(--text-secondary)}
.more.l{left:60px}
.more.r{right:10px}
[hidden]{display:none!important}
.block{z-index:1;position:absolute;left:4px;width:var(--bw);border-radius:4px;overflow:hidden;cursor:pointer;
 background:color-mix(in srgb,var(--c) var(--tint),var(--surface-1));border-left:3px solid var(--c);
 box-shadow:0 0 0 1px var(--surface-1);padding:1px 4px;font-size:11px;line-height:1.25;color:var(--text-primary)}
.block:hover,.block.sel{background:color-mix(in srgb,var(--c) calc(var(--tint) + 18%),var(--surface-1))}
.blabel{position:absolute;left:6px;font-size:11px;color:var(--text-secondary);white-space:nowrap;pointer-events:none}
.blabel b,.block .m b{color:var(--text-primary)}
.turn{position:absolute;z-index:1;left:calc(var(--bw) + 8px);right:4px;border-radius:3px;cursor:pointer;background:color-mix(in srgb,var(--c) 70%,var(--surface-1));
 box-shadow:0 0 0 1px var(--surface-1)}
.turn:hover,.turn.sel{background:var(--c)}
#tip .st{font-weight:600;margin-top:4px}
#tip .q{color:var(--text-secondary);margin-top:2px}
#detail ul.turns li.cur{background:color-mix(in srgb,var(--focus) 10%,transparent);border-radius:4px}
.block .m{color:var(--text-secondary);white-space:nowrap}
.dhead.none{color:var(--text-muted);font-weight:400}
.col .none{position:sticky;top:45%;text-align:center;color:var(--text-muted)}
#tip{position:fixed;pointer-events:none;z-index:10;background:var(--surface-1);border:1px solid var(--line-strong);border-radius:8px;
 padding:8px 10px;box-shadow:0 4px 16px rgb(0 0 0 / .15);max-width:320px;font-size:12px;display:none}
#tip .h{display:flex;align-items:center;gap:6px;font-weight:600}
#tip ul{margin:4px 0 0;padding-left:16px;color:var(--text-secondary)}
h2{font-size:15px;margin:28px 0 8px}
table{border-collapse:collapse;width:100%;background:var(--surface-1);border:1px solid var(--line);border-radius:10px;overflow:hidden}
th,td{padding:6px 10px;text-align:right;border-bottom:1px solid var(--line);font-variant-numeric:tabular-nums;white-space:nowrap}
th:first-child,td:first-child{text-align:left}
th{font-weight:600;color:var(--text-secondary);font-size:12px}
.z{color:var(--text-muted)}
th.cur,td.cur{background:color-mix(in srgb,var(--focus) 8%,transparent)}
button.lnk{border:0;background:none;padding:0;color:inherit;font-weight:600;cursor:pointer}
button.lnk:hover{text-decoration:underline}
tfoot td{font-weight:600;border-bottom:0}
.tbl-wrap{overflow-x:auto}
#detail{margin-top:16px;background:var(--surface-1);border:1px solid var(--line);border-radius:10px;padding:14px 16px;display:none}
#detail .h{display:flex;align-items:center;gap:8px;font-weight:600;font-size:15px}
#detail .sess{border-top:1px solid var(--line);margin-top:10px;padding-top:10px}
#detail .st{font-weight:600}
#detail .meta{color:var(--text-muted);font-size:12px}
#detail ul{margin:6px 0 0;padding-left:18px}
#detail li{margin:2px 0;overflow-wrap:anywhere}
.tm{color:var(--text-muted);font-variant-numeric:tabular-nums;font-size:12px}
code{font-family:ui-monospace,Menlo,monospace;font-size:12px;color:var(--text-secondary)}
.kbd{color:var(--text-muted);font-size:12px;margin-left:auto}
"""

JS = r"""
const DATA = JSON.parse(document.getElementById('data').textContent);
const PPH = 40;                       // pixels per hour
const COL_MIN = 140, HOURS_W = 52;    // equal project columns share the width, never under COL_MIN
let geo = [];                         // per project: [{top, h}] of each block
const DAY = new Map(DATA.days.map(d => [d.date, d]));
const DAYS = DATA.days.map(d => d.date).sort();
const $ = s => document.querySelector(s);
const pad = n => String(n).padStart(2, '0');
const iso = d => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const parse = s => { const [y, m, d] = s.split('-').map(Number); return new Date(y, m - 1, d); };
const addDays = (d, n) => { const r = new Date(d); r.setDate(r.getDate() + n); return r; };
const monday = d => addDays(d, -((d.getDay() + 6) % 7));
const hm = s => { const d = new Date(s); return `${pad(d.getHours())}:${pad(d.getMinutes())}`; };
// Hours since the displayed day's midnight, clamped to the grid: an end clipped to the
// next midnight is 24, not 0.
const hours = s => Math.min(24, Math.max(0, (new Date(s) - day) / 3600000));
const dur = m => { if (m > 0 && m < 1) return '< 1 min'; m = Math.round(m); return m >= 60 ? `${Math.floor(m / 60)} h ${pad(m % 60)}` : `${m} min`; };
const color = name => `var(--s${DATA.colors[name] || 0})`;
const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]));
const fmtDay = new Intl.DateTimeFormat('fr-FR', {weekday: 'short', day: 'numeric'});
const fmtLong = new Intl.DateTimeFormat('fr-FR', {day: 'numeric', month: 'short', year: 'numeric'});
const msgCount = sessions => sessions.reduce((n, s) => n + s.turns.length, 0);
const plural = (n, w) => `${n} ${w}${n > 1 ? 's' : ''}`;
const floorMin = t => Math.floor(new Date(t) / 60000);
const minutes = (a, b) => (new Date(b) - new Date(a)) / 60000;

const first = parse(DAYS[0] || iso(new Date()));
const last = parse(iso(new Date()));
let day = last;
try { const saved = sessionStorage.getItem('day'); if (saved) day = parse(saved); } catch (e) {}
const fmtFull = new Intl.DateTimeFormat('fr-FR', {weekday: 'long', day: 'numeric', month: 'long', year: 'numeric'});

function render() {
  try { sessionStorage.setItem('day', iso(day)); } catch (e) {}
  const doc = DAY.get(iso(day));
  const projects = (doc?.projects || []).filter(p => (p.blocks || []).length)
    .sort((a, b) => b.active_min - a.active_min);

  const label = fmtFull.format(day);
  $('#title').textContent = label[0].toUpperCase() + label.slice(1);
  $('#total').textContent = doc?.active_min ? `${dur(doc.active_min)} total · ${dur(doc.turn_min)} réel · ${plural(projects.reduce((n, p) => n + msgCount(p.sessions), 0), 'message')}` : '';
  $('#prev').disabled = day <= first;
  $('#next').disabled = day >= last;
  $('#today').disabled = +day === +last;

  // Fixed geometry: 00h-24h, fixed column width; the frame scrolls, indicators show what is hidden.
  const cal = $('#cal');
  cal.style.gridTemplateColumns = `${HOURS_W}px repeat(${Math.max(projects.length, 1)}, minmax(${COL_MIN}px, 1fr))`;
  cal.style.gridTemplateRows = `auto ${24 * PPH}px 0`;
  let html = '<div class="corner"></div>' + projects.map((p, pi) =>
    `<div class="dhead"><div class="d"><span class="sw" style="--c:${color(p.name)}"></span>${esc(p.name)}</div>
     <div class="t"><b>${dur(p.active_min)}</b> total · <b>${dur(p.turn_min)}</b> réel</div>
     <div class="t">${plural(msgCount(p.sessions), 'message')}</div>
     <button class="ind up" data-col="${pi}" hidden></button></div>`).join('');
  html += '<div class="hours">' + [...Array(25)].map((_, i) =>
    `<div style="top:${i * PPH}px;transform:translateY(${i === 0 ? '0' : i === 24 ? '-100%' : '-50%'})">${pad(i % 24)}h</div>`).join('') + '</div>';
  geo = projects.map(p => p.blocks.map(b => ({top: hours(b.start) * PPH, h: Math.max((hours(b.end) - hours(b.start)) * PPH, 5)})));
  projects.forEach((p, pi) => {
    html += `<div class="col" style="--ph:${PPH}px">`;
    // Left: work blocks (turns merged with the 20 min rule). Header = span · time inside turns.
    p.blocks.forEach((b, bi) => {
      const {top, h} = geo[pi][bi];
      const m = minutes(b.start, b.end);
      const head = `<b>${dur(m)}</b> · ${dur(b.turn_min)}`;
      const roomAbove = bi === 0 || top - (geo[pi][bi - 1].top + geo[pi][bi - 1].h) >= 15;
      if (h < 16 && roomAbove) html += `<div class="blabel" style="top:${top - 14}px">${head}</div>`;
      html += `<div class="block" tabindex="0" data-k="${pi}|${bi}"
        aria-label="${esc(p.name)} ${hm(b.start)}–${hm(b.end)}, ${dur(m)}, dont ${dur(b.turn_min)} réel"
        style="--c:${color(p.name)};top:${top}px;height:${h}px">${h >= 16 ? `<div class="m">${head}</div>` : ''}</div>`;
    });
    // Right: the real moments (my message → Claude's last action); a turn starting at most
    // moment_gap_min after the previous one ended (compared at the minute) joins it.
    const items = p.sessions.flatMap((sess, si) => sess.turns.map((t, ti) => ({start: t.start, end: t.end, si, ti})))
      .sort((x, y) => new Date(x.start) - new Date(y.start));
    const moments = [];
    for (const it of items) {
      const cur = moments.at(-1);
      if (cur && floorMin(it.start) - floorMin(cur.end) <= DATA.moment_gap_min) { cur.items.push(it); if (new Date(it.end) > new Date(cur.end)) cur.end = it.end; }
      else moments.push({start: it.start, end: it.end, items: [it]});
    }
    momentsOf[pi] = moments;
    moments.forEach((m, mi) => {
      const top = hours(m.start) * PPH, h = Math.max((hours(m.end) - hours(m.start)) * PPH, 4);
      html += `<div class="turn" tabindex="0" data-m="${pi}|${mi}"
        aria-label="${esc(p.name)} ${hm(m.start)}–${hm(m.end)}, ${dur(minutes(m.start, m.end))}"
        style="--c:${color(p.name)};top:${top}px;height:${h}px"></div>`;
    });
    html += '</div>';
  });
  html += '<div class="foot corner"></div>' + projects.map((_, pi) =>
    `<div class="foot"><button class="ind down" data-col="${pi}" hidden></button></div>`).join('');
  if (!projects.length)  // empty day: same grid, one blank column
    html = html.replace('<div class="hours">', '<div class="dhead none"><div class="d">&nbsp;</div><div class="t">&nbsp;</div></div><div class="hours">')
      .replace('<div class="foot corner"></div>', `<div class="col" style="--ph:${PPH}px"><div class="none">Aucune activité ce jour-là</div></div><div class="foot corner"></div><div class="foot"></div>`);
  cal.innerHTML = html;
  const firstTop = Math.min(...geo.flat().map(g => g.top));
  $('#wrap').scrollTo({top: Math.max(0, (isFinite(firstTop) ? firstTop : 8 * PPH) - PPH / 2), left: 0});
  updateIndicators();
  current = projects;
  renderWeek();
  $('#detail').style.display = 'none';
}

// Table view: hours per project for each day of the selected day's week.
function renderWeek() {
  const days = [...Array(7)].map((_, i) => addDays(monday(day), i));
  const docs = days.map(d => DAY.get(iso(d)));
  const totals = new Map();
  for (const doc of docs) for (const p of doc?.projects || [])
    if (p.active_min > 0) totals.set(p.name, (totals.get(p.name) || 0) + p.active_min);
  const order = [...totals.keys()].sort((a, b) => totals.get(b) - totals.get(a));
  const weekTotal = docs.reduce((s, d) => s + (d?.active_min || 0), 0);
  const sel = i => iso(days[i]) === iso(day) ? ' class="cur"' : '';
  $('#weekTitle').textContent = `Semaine du ${fmtLong.format(days[0])} au ${fmtLong.format(days[6])}`;
  const head = '<tr><th>Projet</th>' + days.map((d, i) => `<th${sel(i)}><button class="lnk" data-day="${iso(d)}">${fmtDay.format(d)}</button></th>`).join('') + '<th>Semaine</th></tr>';
  const rows = order.map(n => '<tr><td><span class="chip"><span class="sw" style="--c:' + color(n) + '"></span>' + esc(n) + '</span></td>' +
    docs.map((doc, i) => { const p = doc?.projects.find(p => p.name === n); return p?.active_min ? `<td${sel(i)}>${dur(p.active_min)}</td>` : `<td${sel(i)}><span class="z">—</span></td>`; }).join('') +
    `<td><b>${dur(totals.get(n))}</b></td></tr>`).join('');
  const foot = '<tr><td>Total (sans double compte)</td>' + docs.map((d, i) => d?.active_min ? `<td${sel(i)}>${dur(d.active_min)}</td>` : `<td${sel(i)}><span class="z">—</span></td>`).join('') +
    `<td>${weekTotal ? dur(weekTotal) : '—'}</td></tr>`;
  $('#table').innerHTML = `<thead>${head}</thead><tbody>${rows}</tbody><tfoot>${foot}</tfoot>`;
}

// Count blocks above/below the visible window per column, and columns off to the sides.
function updateIndicators() {
  const wrap = $('#wrap');
  const headH = document.querySelector('.dhead')?.offsetHeight || 0;
  const top = wrap.scrollTop, bottom = top + wrap.clientHeight - headH;
  document.querySelectorAll('.ind').forEach(btn => {
    const col = geo[+btn.dataset.col], up = btn.classList.contains('up');
    const n = col.filter(g => up ? g.top + g.h < top + 2 : g.top > bottom - 2).length;
    btn.hidden = !n;
    btn.textContent = up ? `▲ ${n} plus tôt` : `▼ ${n} plus tard`;
  });
  const left = wrap.scrollLeft, right = left + wrap.clientWidth - HOURS_W, colW = colWidth();
  const offL = geo.filter((_, i) => i * colW < left - 2).length;
  const offR = geo.filter((_, i) => (i + 1) * colW > right + 2).length;
  $('#moreL').hidden = !offL; $('#moreL').textContent = `← ${offL} projet${offL > 1 ? 's' : ''}`;
  $('#moreR').hidden = !offR; $('#moreR').textContent = `${offR} projet${offR > 1 ? 's' : ''} →`;
}

const colWidth = () => ($('#cal').scrollWidth - HOURS_W) / Math.max(geo.length, 1);

function jump(btn) {
  const wrap = $('#wrap');
  const headH = document.querySelector('.dhead')?.offsetHeight || 0;
  const col = geo[+btn.dataset.col];
  if (btn.classList.contains('up')) {
    const hidden = col.filter(g => g.top + g.h < wrap.scrollTop + 2);
    wrap.scrollTo({top: Math.max(0, hidden.at(-1).top - PPH / 2), behavior: 'smooth'});
  } else {
    const hidden = col.filter(g => g.top > wrap.scrollTop + wrap.clientHeight - headH - 2);
    wrap.scrollTo({top: hidden[0].top + hidden[0].h - (wrap.clientHeight - headH) + PPH / 2, behavior: 'smooth'});
  }
}

let current = [], momentsOf = [];
function lookup(el) {
  if (el.dataset.m) {  // one moment: overlapping turns merged
    const [pi, mi] = el.dataset.m.split('|').map(Number);
    const p = current[pi], m = momentsOf[pi][mi];
    const turns = m.items.map(it => ({...p.sessions[it.si].turns[it.ti], sess: p.sessions[it.si]}));
    return {p, moment: m, turns, sessions: [...new Set(turns.map(t => t.sess))]};
  }
  const [pi, bi] = el.dataset.k.split('|').map(Number);
  const p = current[pi], b = p.blocks[bi];
  return {p, b, sessions: b.sessions.map(id => p.sessions.find(s => s.id === id)).filter(Boolean)};
}

const title = s => s.title || (s.turns[0] ? s.turns[0].text.slice(0, 80) : s.id.slice(0, 8));
const short = (t, n) => { t = t.replace(/\s+/g, ' ').trim(); return t.length > n ? t.slice(0, n - 1) + '…' : t; };

function showTip(el, x, y) {
  const {p, b, moment, turns, sessions} = lookup(el);
  const tip = $('#tip');
  const head = `<div class="h"><span class="sw" style="--c:${color(p.name)}"></span>${esc(p.name)}</div>`;
  tip.innerHTML = moment
    ? head + `<div class="tm">${hm(moment.start)} → ${hm(moment.end)} · ${dur(minutes(moment.start, moment.end))}${turns.length > 1 ? ` · ${turns.length} échanges` : ''}</div>` +
      turns.slice(0, 4).map(t => `<div class="st">${esc(title(t.sess))} <span class="tm">${hm(t.start)} → ${hm(t.end)}</span></div><div class="q">${esc(short(t.text, turns.length > 1 ? 110 : 220))}</div>`).join('') +
      (turns.length > 4 ? `<div class="tm">+${turns.length - 4}</div>` : '')
    : head + `<div class="tm">${hm(b.start)}–${hm(b.end)} · ${dur(minutes(b.start, b.end))} total · ${dur(b.turn_min)} réel</div>
        <ul>${sessions.slice(0, 6).map(s => `<li>${esc(title(s))}</li>`).join('')}${sessions.length > 6 ? `<li>+${sessions.length - 6}</li>` : ''}</ul>`;
  tip.style.display = 'block';
  const r = tip.getBoundingClientRect();
  tip.style.left = Math.min(x + 14, innerWidth - r.width - 8) + 'px';
  tip.style.top = Math.min(y + 14, innerHeight - r.height - 8) + 'px';
}

function showDetail(el) {
  document.querySelectorAll('.sel').forEach(e => e.classList.remove('sel'));
  el.classList.add('sel');
  const {p, b, moment, turns, sessions} = lookup(el);
  const span = b || moment;
  const inSpan = t => new Date(t.start) >= new Date(span.start) && new Date(t.start) <= new Date(span.end);
  const isCur = t => moment && turns.some(x => x.start === t.start && x.sess.turns.includes(t));
  const d = $('#detail');
  d.innerHTML = `<div class="h"><span class="sw" style="--c:${color(p.name)}"></span>${esc(p.name)}
      <span class="tm">${hm(span.start)}–${hm(span.end)} · ${b ? `${dur(minutes(b.start, b.end))} total · ${dur(b.turn_min)} réel` : dur(minutes(moment.start, moment.end))}</span></div>` +
    sessions.map(s => `<div class="sess"><div class="st">${esc(title(s))}</div>
      <div class="meta">${s.turns.length} message${s.turns.length > 1 ? 's' : ''} dans la journée · ${dur(s.active_min)} total · ${dur(s.turn_min)} réel${s.branch ? ` · <code>${esc(s.branch)}</code>` : ''}</div>
      <ul class="turns">${s.turns.filter(inSpan).map(t => `<li${isCur(t) ? ' class="cur"' : ''}><span class="tm">${hm(t.start)} → ${hm(t.end)} · ${dur(minutes(t.start, t.end))}</span> ${esc(short(t.text, 300))}</li>`).join('')}</ul>
      ${s.commits.length ? `<ul>${s.commits.map(c => `<li><code>${esc(c.sha || '·······')}</code> ${esc(c.message)}</li>`).join('')}</ul>` : ''}
    </div>`).join('');
  d.style.display = 'block';
  d.scrollIntoView({behavior: 'smooth', block: 'nearest'});
}

const cal = $('#cal');
cal.addEventListener('mousemove', e => { const b = e.target.closest('.block,.turn'); b ? showTip(b, e.clientX, e.clientY) : ($('#tip').style.display = 'none'); });
cal.addEventListener('mouseleave', () => $('#tip').style.display = 'none');
cal.addEventListener('click', e => { const i = e.target.closest('.ind'); if (i) return jump(i); const b = e.target.closest('.block,.turn'); if (b) showDetail(b); });
$('#wrap').addEventListener('scroll', () => { updateIndicators(); $('#tip').style.display = 'none'; }, {passive: true});
$('#moreL').onclick = () => $('#wrap').scrollBy({left: -colWidth() * 2, behavior: 'smooth'});
$('#moreR').onclick = () => $('#wrap').scrollBy({left: colWidth() * 2, behavior: 'smooth'});
addEventListener('resize', updateIndicators);
cal.addEventListener('keydown', e => { const b = e.target.closest('.block,.turn'); if (b && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); showDetail(b); } });
const go = n => { const d = addDays(day, n); if (d >= first && d <= last) { day = d; render(); } };
$('#prev').onclick = () => go(-1);
$('#next').onclick = () => go(1);
$('#today').onclick = () => { day = last; render(); };
$('#table').addEventListener('click', e => { const b = e.target.closest('[data-day]'); if (b) { day = parse(b.dataset.day); render(); } });
addEventListener('keydown', e => {
  if (e.target.closest('input,textarea')) return;
  const step = e.shiftKey ? 7 : 1;
  if (e.key === 'ArrowLeft') go(-step);
  if (e.key === 'ArrowRight') go(step);
});
render();
"""


def slim(doc: dict) -> dict:
    """Only what the page shows, to keep the embedded payload small."""
    if doc.get("schema", 0) < 4:  # older layout without turns: shown as an empty day
        return {"date": doc["date"], "active_min": 0, "turn_min": 0, "projects": []}
    projects = []
    for p in doc["projects"]:
        human = [s for s in p["sessions"] if not s.get("automated")]
        if not human:
            continue
        projects.append(
            {
                "name": p["name"],
                "active_min": p["active_min"],
                "turn_min": p["turn_min"],
                "blocks": p["blocks"],
                "sessions": [
                    {
                        "id": s["id"],
                        "title": s["title"],
                        "branch": s["branch"],
                        "start": s["start"],
                        "end": s["end"],
                        "active_min": s["active_min"],
                        "turn_min": s["turn_min"],
                        "turns": [{**t, "text": t["text"][:TURN_TEXT_KEPT]} for t in s["turns"]],
                        "commits": s["commits"],
                    }
                    for s in human
                ],
            }
        )
    return {"date": doc["date"], "active_min": doc["active_min"], "turn_min": doc["turn_min"], "projects": projects}


def disambiguate(docs: list[dict]) -> None:
    """Projects are told apart by their root; when two roots share a folder name,
    prefix it with the parent folder (dev/api vs work/api). Mutates the docs."""
    roots: dict[str, set[str]] = {}
    for doc in docs:
        for p in doc["projects"]:
            roots.setdefault(p["name"], set()).add(p.get("root", p["name"]))
    for doc in docs:
        for p in doc["projects"]:
            if len(roots[p["name"]]) > 1:
                root = Path(p.get("root", p["name"]))
                p["name"] = f"{root.parent.name}/{root.name}"


def assign_colors(docs: list[dict], colors: dict[str, int]) -> dict[str, int]:
    """Keep existing project→slot choices; give free slots to the busiest new projects."""
    colors = {name: slot for name, slot in colors.items() if 1 <= slot <= SLOTS}
    totals: dict[str, float] = {}
    for doc in docs:
        for p in doc["projects"]:
            totals[p["name"]] = totals.get(p["name"], 0) + p["active_min"]
    free = [slot for slot in range(1, SLOTS + 1) if slot not in colors.values()]
    for name in sorted(totals, key=lambda n: -totals[n]):
        if name not in colors and free and totals[name] >= COLOR_MIN_MINUTES:
            colors[name] = free.pop(0)
    return colors


def render_page(docs: list[dict], colors: dict[str, int]) -> str:
    payload = json.dumps(
        {"days": [slim(d) for d in docs], "colors": colors, "moment_gap_min": MOMENT_GAP.total_seconds() / 60},
        ensure_ascii=False,
        separators=(",", ":"),
    ).replace("<", "\\u003c")  # no "</script>" or "<!--" can reach the HTML parser
    return f"""<!doctype html><html lang="fr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Work session recap</title><style>{CSS}</style></head>
<body class="viz-root"><main>
<div class="nav"><button id="prev" aria-label="Jour précédent">◀</button><button id="next" aria-label="Jour suivant">▶</button>
<button id="today">Aujourd'hui</button><h1 id="title"></h1><span class="total" id="total"></span>
<span class="kbd">← → jour · ⇧ ← → semaine</span></div>
<div class="cal-box" id="box"><div class="cal-wrap" id="wrap"><div class="cal" id="cal"></div></div>
<button class="more l" id="moreL" hidden></button><button class="more r" id="moreR" hidden></button></div>
<div id="detail"></div>
<h2 id="weekTitle"></h2><div class="tbl-wrap"><table id="table"></table></div>
</main><div id="tip" role="tooltip"></div>
<script type="application/json" id="data">{payload}</script>
<script>{JS}</script></body></html>"""
