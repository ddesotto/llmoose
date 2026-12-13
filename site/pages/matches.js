// Matches: every game in a competition from results.games[], filterable by tag, model, pairing and seed.
// Filter state lives in the query string (?tag=close,upset&a=…&b=…&seed=…&sort=…) so views are shareable.
import { esc, gameHref, competitionHref, modelSlug, teamClass, teamTag, plural } from '../lib/format.js';
import { pageHead } from '../lib/ui.js';
import { filterChip, tagChip } from '../lib/chips.js';
import { providerLogo } from '../lib/provider.js';

// Export tag keys -> icon keys.
const TAGS = [['close', 'close'], ['ordago', 'ordago_end'], ['upset', 'upset'], ['blowout', 'blowout'], ['longest', 'longest']];
const ICON = Object.fromEntries(TAGS);
const SORTS = {
  margin: ['Margin, closest first', (a, b) => a.margin - b.margin || b.actions - a.actions],
  moves: ['Moves, most first', (a, b) => b.actions - a.actions || a.margin - b.margin],
  seed: ['Seed', (a, b) => a.seed - b.seed],
};
const FAILED = { forfeit: 'Forfeit', excluded: 'Excluded' };
const MIRROR = '<svg viewBox="0 0 12 12" width="24" height="24" shape-rendering="crispEdges" aria-hidden="true" focusable="false"><path fill="currentColor" d="M8 1h1v1h-1zM8 2h2v1h-2zM1 3h10v1h-10zM8 4h2v1h-2zM8 5h1v1h-1zM3 6h1v1h-1zM2 7h2v1h-2zM1 8h10v1h-10zM2 9h2v1h-2zM3 10h1v1h-1z"/></svg>';

const natural = g => g.result === 'natural';
const label = text => esc(String(text).replace(/_/g, ' '));

function readState(query, slugs) {
  const tags = (query.get('tag') || '').split(',').filter(t => ICON[t]);
  let a = query.get('a') || query.get('model') || '', b = query.get('a') ? query.get('b') || '' : '';
  if (!slugs.has(a)) a = '';
  if (!a || !slugs.has(b) || b === a) b = '';
  const seed = query.get('seed') || '', sort = SORTS[query.get('sort')] ? query.get('sort') : 'margin';
  return { tags, a, b, seed, sort };
}

function writeState(s) {
  const q = new URLSearchParams();
  if (s.tags.length) q.set('tag', s.tags.join(','));
  if (s.a && s.b) { q.set('a', s.a); q.set('b', s.b); } else if (s.a) q.set('model', s.a);
  if (s.seed) q.set('seed', s.seed);
  if (s.sort !== 'margin') q.set('sort', s.sort);
  const text = q.toString().replace(/%2C/g, ',');
  history.replaceState(null, '', `${location.pathname}${text ? `?${text}` : ''}`);
}

function select(name, text, options, value, { disabled = false } = {}) {
  return `<label class="field"><span class="mute">${esc(text)}</span><select name="${name}"${disabled ? ' disabled' : ''}>${options.map(([v, t]) =>
    `<option value="${esc(v)}"${String(v) === String(value) ? ' selected' : ''}>${esc(t)}</option>`).join('')}</select></label>`;
}

export async function render(ctx) {
  const comp = ctx.competition, results = await ctx.data.loadResults(comp);
  const games = results.games || [], models = results.models || [];
  const bySlug = new Map(models.map(m => [modelSlug(m), m]));
  for (const g of games) for (const n of g.names) if (!bySlug.has(modelSlug(n))) bySlug.set(modelSlug(n), { name: n });
  const nameOf = s => bySlug.get(s)?.name || s;
  const seeds = [...new Set(games.map(g => g.seed))].sort((x, y) => x - y);
  const counts = Object.fromEntries(TAGS.map(([t]) => [t, games.filter(g => natural(g) && (g.tags || []).includes(t)).length]));
  const state = readState(ctx.query, new Set(bySlug.keys()));
  if (!seeds.map(String).includes(state.seed)) state.seed = '';

  ctx.setTitle(`Matches · ${comp}`);
  ctx.app.innerHTML = `<div class="page matches">
    ${pageHead({ crumbs: [[comp, competitionHref(comp)], ['matches']], title: plural(games.length, 'match', 'matches') })}
    <div class="match-chips" role="group" aria-label="Filter by tag"></div>
    <div class="panel match-filters"></div>
    <div class="panel flush match-list"><table>
      <caption class="visually-hidden">Matches</caption>
      <thead><tr><th scope="col">Seed</th><th scope="col">N/S</th><th scope="col">E/W</th><th scope="col">Score</th><th scope="col">Margin</th><th scope="col">Hands</th><th scope="col">Moves</th><th scope="col">Tags</th><th scope="col"><span class="visually-hidden">Links</span></th></tr></thead>
      <tbody></tbody>
    </table></div>
  </div>`;
  const root = ctx.app.querySelector('.matches');
  const chipsEl = root.querySelector('.match-chips'), filtersEl = root.querySelector('.match-filters'), body = root.querySelector('tbody');

  const team = (g, side) => {
    const m = bySlug.get(modelSlug(g.names[side])) || g.names[side];
    return `<span class="team ${teamClass(side)}-text${g.winner === side ? ' won' : ''}">${providerLogo(m, { size: 22 })}<span class="name">${esc(g.names[side])}</span></span>`;
  };
  const scoreCell = g => g.scores.map((s, i) => `<span class="${g.winner === i ? `${teamClass(i)}-text won` : 'mute'}">${esc(s)}</span>`).join('<span class="mute"> : </span>');
  const tagsCell = g => natural(g)
    ? `<span class="tag-chips">${(g.tags || []).filter(t => ICON[t]).map(t => tagChip(ICON[t], { label: false })).join('')}</span>`
    : `<span class="failed">${esc(FAILED[g.result] || 'No result')}${g.failure_kind ? `<span class="mute"> · ${label(g.failure_kind)}</span>` : ''}</span>`;

  function row(g) {
    const href = gameHref(comp, g.id), names = `${g.names[0]} vs ${g.names[1]}`;
    const mirror = g.mirror ? `<a class="mirror" href="${gameHref(comp, g.mirror)}" title="Mirror game: same deal, seats swapped" aria-label="Mirror game, seed ${esc(g.seed)}: ${esc(g.names[1])} vs ${esc(g.names[0])}">${MIRROR}</a>` : '';
    return `<tr data-href="${href}"${natural(g) ? '' : ' class="is-failed"'}>
      <td class="c-seed"><span class="mute m-label">Seed </span>${esc(g.seed)}</td>
      <td class="c-ns">${team(g, 0)}</td>
      <td class="c-ew">${team(g, 1)}</td>
      <td class="c-score"><span class="visually-hidden">${teamTag(0)} </span>${scoreCell(g)}<span class="visually-hidden"> ${teamTag(1)}</span></td>
      <td class="c-margin"><span class="m-label mute">Margin </span>${esc(g.margin ?? '—')}</td>
      <td class="c-hands"><span class="m-label mute">Hands </span>${esc(g.hand_count ?? '—')}</td>
      <td class="c-moves"><span class="m-label mute">Moves </span>${esc(g.actions ?? '—')}</td>
      <td class="c-tags">${tagsCell(g)}</td>
      <td class="c-go"><span class="go">${mirror}<a class="watch" href="${href}" aria-label="Watch seed ${esc(g.seed)}: ${esc(names)}">Watch</a></span></td>
    </tr>`;
  }

  function draw() {
    const pick = state.a, opp = state.b, seed = state.seed;
    const shown = games.filter(g => {
      const slugs = g.names.map(modelSlug);
      if (pick && !slugs.includes(pick)) return false;
      if (opp && !slugs.includes(opp)) return false;
      if (seed && String(g.seed) !== seed) return false;
      return state.tags.every(t => natural(g) && (g.tags || []).includes(t));
    }).sort((x, y) => (natural(y) - natural(x)) || SORTS[state.sort][1](x, y) || x.id.localeCompare(y.id));

    const who = pick ? (opp ? `${nameOf(pick)} vs ${nameOf(opp)}` : nameOf(pick)) : '';
    chipsEl.innerHTML = TAGS.map(([t, key]) => filterChip(key, { pressed: state.tags.includes(t), count: counts[t] }).replace('data-tag', `data-filter="${t}" data-tag`)).join('')
      + (who ? `<button type="button" class="filter-chip who" data-clear aria-label="Remove filter: ${esc(who)}" title="Remove filter">${esc(who)}<span class="x" aria-hidden="true">×</span></button>` : '');
    chipsEl.querySelectorAll('[data-filter]').forEach(b => { if (!counts[b.dataset.filter] && !state.tags.includes(b.dataset.filter)) b.disabled = true; });

    const opponents = pick ? [...bySlug.keys()].filter(s => s !== pick && games.some(g => { const s2 = g.names.map(modelSlug); return s2.includes(pick) && s2.includes(s); })) : [];
    const any = [['', 'Any']];
    filtersEl.innerHTML = select('a', 'Model', any.concat([...bySlug.keys()].map(s => [s, nameOf(s)])), pick)
      + select('b', 'Opponent', any.concat(opponents.map(s => [s, nameOf(s)])), opp, { disabled: !pick })
      + select('seed', 'Seed', [['', 'All']].concat(seeds.map(s => [s, s])), seed)
      + select('sort', 'Sort by', Object.entries(SORTS).map(([k, [t]]) => [k, t]), state.sort)
      + `<span class="count mute" role="status">${shown.length} of ${games.length}</span>`;

    body.innerHTML = shown.length ? shown.map(row).join('') : `<tr class="empty"><td colspan="9" class="mute">No matches.</td></tr>`;
  }

  chipsEl.addEventListener('click', e => {
    const chip = e.target.closest('button');
    if (!chip) return;
    if (chip.hasAttribute('data-clear')) { state.a = state.b = ''; }
    else {
      const t = chip.dataset.filter;
      state.tags = state.tags.includes(t) ? state.tags.filter(x => x !== t) : TAGS.map(([k]) => k).filter(k => k === t || state.tags.includes(k));
    }
    const focus = chip.dataset.filter;
    writeState(state); draw();
    (focus ? chipsEl.querySelector(`[data-filter="${focus}"]`) : chipsEl.querySelector('[data-filter]:not(:disabled)'))?.focus();
  });
  filtersEl.addEventListener('change', e => {
    const { name, value } = e.target;
    state[name] = value;
    if (name === 'a' && (!value || value === state.b)) state.b = '';
    writeState(state); draw();
    filtersEl.querySelector(`select[name="${name}"]`)?.focus();
  });
  // Whole-row click for pointers; the Watch link is the keyboard target.
  body.addEventListener('click', e => {
    const tr = e.target.closest('tr[data-href]');
    if (!tr || e.target.closest('a') || getSelection().toString()) return;
    if (e.metaKey || e.ctrlKey) window.open(tr.dataset.href); else location.href = tr.dataset.href;
  });

  writeState(state);
  draw();
}
