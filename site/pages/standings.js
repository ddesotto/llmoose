// Standings: one competition's leaderboard, pairwise gaps, value for money and head to head.
import { esc, pct, ci, money, kilo, seconds, signed, record, modelHref, modelSlug, competitionHref, gamesHref } from '../lib/format.js';
import { rankBadge, ciBar, segmented, panel } from '../lib/ui.js';
import { providerLogo } from '../lib/provider.js';

const has = x => x !== null && x !== undefined && !Number.isNaN(x);
const played = m => m.games ? m.games.scored : (m.wins ?? 0) + (m.losses ?? 0);
// "pilot-v1" -> "Pilot", "v2" -> "V2"
const compTitle = slug => { const base = slug.replace(/-v\d+$/i, '') || slug; return base.charAt(0).toUpperCase() + base.slice(1).replace(/-/g, ' '); };
const player = (m, size = 28) => `<a class="player" href="${modelHref(m)}" title="${esc(m.model || m.name)}"><span class="logo" aria-hidden="true">${providerLogo(m, { size, label: m.model || m.name })}</span>${esc(m.name)}</a>`;

function aaCell(m) {
  const aa = m.aa_index;
  if (!aa || !has(aa.value)) return '<td class="mute">—</td>';
  const flags = (aa.flags || []).join('; ');
  const effort = aa.effort ? ` at ${aa.effort} effort` : '';
  return `<td class="aa"><span title="${esc(`AA index ${aa.value}${effort}`)}">${esc(aa.value)}</span>${flags ? `<span class="flag" role="img" tabindex="0" title="${esc(flags)}" aria-label="${esc(flags)}">!</span>` : ''}</td>`;
}

// Table views: [heading, cell renderer] after the shared Rank and Player columns.
function views(data) {
  const skill = [
    ['Win rate', m => `<td class="wr">${ciBar(m.score, m.score_95ci)}</td>`, 'wide'],
    ['Played', m => `<td>${played(m)}</td>`],
    ['$ / game', m => `<td>${money(m.cost_per_game_usd)}</td>`],
  ];
  if (data.aa_index) skill.push(['AA index', aaCell, '', data.aa_index.note || data.aa_index.source]);
  return {
    Skill: skill,
    Reliability: [
      ['Played', m => `<td>${m.games ? `${m.games.scored} / ${m.games.planned}` : played(m)}</td>`],
      ['Invalid', m => `<td>${m.invalid_outputs ?? '—'}</td>`],
      ['Errors', m => `<td>${m.provider_errors ?? '—'}</td>`],
      ['Excluded', m => `<td>${m.games?.excluded ?? '—'}</td>`],
      ['Forfeits', m => `<td>${pct(m.forfeit_rate)}</td>`],
      ['Latency', m => `<td>${seconds(m.mean_request_seconds)}</td>`],
    ],
    Cost: [
      ['$ / game', m => `<td>${money(m.cost_per_game_usd)}</td>`],
      ['Total', m => `<td>${money(m.cost_usd)}${has(m.cost_coverage) && m.cost_coverage < 1 ? `<span class="flag" role="img" tabindex="0" title="Cost reported for ${pct(m.cost_coverage)} of requests" aria-label="Cost reported for ${pct(m.cost_coverage)} of requests">!</span>` : ''}</td>`],
      ['Tokens in', m => `<td>${kilo(m.tokens?.prompt)}</td>`],
      ['Tokens out', m => `<td>${kilo(m.tokens?.completion)}</td>`],
      ['Requests', m => `<td>${m.requests ?? '—'}</td>`],
    ],
  };
}

function boardTable(models, cols) {
  const head = cols.map(([h, , cls, tip]) => `<th scope="col"${cls ? ` class="${cls}"` : ''}${tip ? ` title="${esc(tip)}"` : ''}>${esc(h)}</th>`).join('');
  return `<table class="board"><thead><tr><th scope="col" class="rank">Rank</th><th scope="col">Player</th>${head}</tr></thead>
    <tbody>${models.map(m => `<tr><td class="rank">${rankBadge(m.rank)}</td><th scope="row">${player(m)}</th>${cols.map(([, cell]) => cell(m)).join('')}</tr>`).join('')}</tbody></table>`;
}

// Nice round step for an axis spanning `span`.
const step = span => [5, 10, 20, 25, 50, 100].find(s => span / s <= 6) || 100;

function gapPanel(data) {
  const diffs = (data.differences || []).filter(d => has(d.difference));
  if (!diffs.length) return '<p class="mute">No pairs yet.</p>';
  const pts = x => x * 100;
  let lo = Math.min(0, ...diffs.map(d => pts(d.ci ? d.ci[0] : d.difference)));
  let hi = Math.max(0, ...diffs.map(d => pts(d.ci ? d.ci[1] : d.difference)));
  const s = step(hi - lo || 10);
  lo = Math.floor(lo / s) * s; hi = Math.ceil(hi / s) * s;
  if (hi === lo) hi = lo + s;
  const at = x => `${((pts(x) - lo) / (hi - lo)) * 100}%`;
  const zero = (-lo / (hi - lo)) * 100;
  const fmt = x => signed(Math.round(pts(x)));
  const rows = diffs.map(d => {
    const cls = d.separable ? 'clear' : 'close';
    const range = d.ci ? `${fmt(d.ci[0])} to ${fmt(d.ci[1])}` : '';
    return `<div class="gap-row ${cls}">
      <div class="gap-label"><span>${esc(d.model)} vs ${esc(d.other)}</span><span class="gap-num">${fmt(d.difference)}${range ? ` <span class="mute">${range}</span>` : ''}<span class="visually-hidden">${d.separable ? ', interval clear of zero' : ', interval includes zero'}</span></span></div>
      <div class="gap-track" aria-hidden="true"><span class="zero" style="left:${zero}%"></span>${d.ci ? `<span class="band" style="left:${at(d.ci[0])};width:calc(${at(d.ci[1])} - ${at(d.ci[0])})"></span>` : ''}<span class="dot" style="left:${at(d.difference)}"></span></div>
    </div>`;
  }).join('');
  const zeroLabel = zero > 12 && zero < 82 ? `<span style="left:${zero}%" class="mid">0</span>` : '';
  return `<div class="gap-axis mute" aria-hidden="true"><span>${signed(lo)}</span>${zeroLabel}<span class="end">${signed(hi)} pts</span></div>${rows}`;
}

// Win rate (y, 0–100%) against $ per game (x, log), each model's logo tile as its point.
function valueChart(models) {
  const pts = models.filter(m => has(m.cost_per_game_usd) && m.cost_per_game_usd > 0 && has(m.score));
  if (!pts.length) return '<p class="mute value-empty">No cost data.</p>';
  const nice = [];
  for (let e = -5; e <= 3; e++) for (const k of [1, 2, 5]) nice.push(k * 10 ** e);
  const costs = pts.map(m => m.cost_per_game_usd);
  const lo = [...nice].reverse().find(v => v <= Math.min(...costs) * 0.85) ?? nice[0];
  const hi = nice.find(v => v >= Math.max(...costs) * 1.15) ?? nice[nice.length - 1];
  const x = c => ((Math.log(c) - Math.log(lo)) / (Math.log(hi) - Math.log(lo))) * 100;
  const y = v => Math.max(0, Math.min(100, v * 100));
  const usd = v => `$${v < 0.1 ? v.toFixed(v < 0.01 ? 3 : 2) : v.toFixed(2)}`;
  const summary = pts.map(m => `${m.name} ${pct(m.score)} at ${money(m.cost_per_game_usd)}`).join(', ');
  const marks = pts.map(m => {
    const left = x(m.cost_per_game_usd), c = m.score_95ci;
    const whisker = c ? `<span class="whisker" style="left:${left}%;bottom:${y(c[0])}%;height:${y(c[1]) - y(c[0])}%"></span>` : '';
    const label = `${m.name}: ${pct(m.score)} at ${money(m.cost_per_game_usd)} per game`;
    return `${whisker}<a class="point" href="${modelHref(m)}" style="left:${left}%;bottom:${y(m.score)}%" aria-label="${esc(label)}">${providerLogo(m, { size: 28 })}</a>`;
  }).join('');
  return `<div class="value-plot" role="group" aria-label="${esc(`Win rate against cost per game: ${summary}`)}">
    <span class="tick y-top">100%</span><span class="tick y-bottom">0%</span><span class="tick y-mid">50%</span>
    <span class="tick x-left">${usd(lo)}</span><span class="tick x-right">${usd(hi)}</span>
    <span class="grid-mid" aria-hidden="true"></span>${marks}</div>`;
}

function h2h(data, comp) {
  const models = data.models;
  const cell = (a, b) => (data.matrix || []).find(x => x.model === a.name && x.opponent === b.name);
  const head = models.map(m => `<th scope="col">${player(m, 22)}</th>`).join('');
  const rows = models.map(a => `<tr><th scope="row">${player(a, 22)}</th>${models.map(b => {
    if (a.name === b.name) return '<td class="self mute">—</td>';
    const x = cell(a, b);
    if (!x || !x.games) return '<td class="self mute">—</td>';
    const wr = has(x.win_rate) ? x.win_rate : x.wins / x.games;
    const t = Math.min(1, Math.abs(wr - 0.5) * 2), side = wr > 0.5 ? 'ns' : wr < 0.5 ? 'ew' : 'even';
    const href = `${gamesHref(comp)}?a=${encodeURIComponent(modelSlug(a))}&b=${encodeURIComponent(modelSlug(b))}`;
    const label = `${a.name} against ${b.name}: ${pct(wr)}, ${record(x.wins, x.losses)}. Show matches`;
    return `<td class="cell ${side}" style="--t:${Math.round(35 + 65 * t)}%"><a href="${href}" aria-label="${esc(label)}">${pct(wr)}<span class="rec">${record(x.wins, x.losses)}</span></a></td>`;
  }).join('')}</tr>`).join('');
  return `<table class="h2h" style="--n:${models.length + 1}"><thead><tr><td class="corner"></td>${head}</tr></thead><tbody>${rows}</tbody></table>`;
}

export async function render(ctx) {
  const comp = ctx.competition, data = await ctx.data.loadResults(comp);
  ctx.setTitle(`Standings · ${comp}`);
  const models = data.models || [];
  const switcher = ctx.manifest.competitions.length > 1
    ? segmented(ctx.manifest.competitions.map(x => ({ label: x.slug, href: competitionHref(x.slug), current: x.slug === comp })), { label: 'Competition' }) : '';
  const banner = (data.banners || []).filter(Boolean);
  const chip = banner.length ? `<span class="status-chip" title="${esc(banner.join(' · '))}">${esc(banner[0].split(/\s+—\s+/)[0])}<span class="visually-hidden"> ${esc(banner.join(' · '))}</span></span>` : '';
  const tabs = views(data), names = Object.keys(tabs);

  ctx.app.innerHTML = `<div class="page standings">
    <div class="page-head">
      <div class="page-title"><div class="crumbs">Standings</div><h1 class="h1-l">${esc(compTitle(comp))}${chip}</h1></div>
      ${switcher ? `<div class="page-aside">${switcher}</div>` : ''}
    </div>
    <section class="board-section" aria-label="Leaderboard">
      <div class="tabs" role="tablist" aria-label="Leaderboard view">${names.map((n, i) => `<button type="button" role="tab" id="tab-${n}" aria-controls="board" aria-selected="${i === 0}" tabindex="${i === 0 ? 0 : -1}">${n}</button>`).join('')}</div>
      ${panel(boardTable(models, tabs[names[0]]), { cls: 'flush scroll', attrs: 'id="board" role="tabpanel" aria-labelledby="tab-Skill"' })}
    </section>
    <div class="duo">
      <section class="section"><h2>Gap</h2>${panel(gapPanel(data), { cls: 'gap' })}</section>
      <section class="section"><h2>Value</h2>${panel(valueChart(models), { cls: 'value' })}</section>
    </div>
    <section class="section"><h2>H2H</h2>${panel(h2h(data, comp), { cls: 'flush scroll' })}</section>
  </div>`;

  const list = ctx.app.querySelector('.tabs'), board = ctx.app.querySelector('#board');
  const select = btn => {
    list.querySelectorAll('[role=tab]').forEach(b => { const on = b === btn; b.setAttribute('aria-selected', on); b.tabIndex = on ? 0 : -1; });
    board.setAttribute('aria-labelledby', btn.id);
    board.innerHTML = boardTable(models, tabs[btn.textContent]);
  };
  list.addEventListener('click', e => { const b = e.target.closest('[role=tab]'); if (b) select(b); });
  list.addEventListener('keydown', e => {
    const all = [...list.querySelectorAll('[role=tab]')], i = all.indexOf(document.activeElement);
    const j = { ArrowRight: i + 1, ArrowLeft: i - 1, Home: 0, End: all.length - 1 }[e.key];
    if (j === undefined || i < 0) return;
    e.preventDefault();
    const b = all[(j + all.length) % all.length]; b.focus(); select(b);
  });
}
