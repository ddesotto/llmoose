// Scouting report: one model's record, scoring, playbook and standout games in one competition.
import { esc, slug, pct, ci, money, seconds, rankText, record, score, plural, modelHref, gameHref, gamesHref } from '../lib/format.js';
import { pageHead, statTile, segmented, sectionTitle, panel, errorPanel } from '../lib/ui.js';
import { providerLogo } from '../lib/provider.js';
import { ICONS, icon } from '../lib/icons.js';

const LANCE_COLOR = { grande: 'var(--espadas)', chica: 'var(--bastos)', pares: 'var(--oros)', juego: 'var(--copas)' };
// Export action kinds to icon keys, in display order.
const MUS_KINDS = [['mus', 'mus'], ['no_mus', 'nomus']];
const BET_KINDS = [['bet', 'envido'], ['call', 'quiero'], ['pass', 'paso'], ['fold', 'noquiero'], ['raise', 'raise']];
const SIZE_BUCKETS = [['2', 2, 2], ['3', 3, 3], ['4', 4, 4], ['5', 5, 5], ['6–9', 6, 9], ['10–19', 10, 19], ['20–39', 20, 39], ['40', 40, Infinity]];

const num = x => Number.isInteger(x) ? String(x) : x.toFixed(1);
const games = (comp, q) => `${gamesHref(comp)}?${new URLSearchParams(q)}`;
const rateClass = r => r > 0.5 ? 'up' : r < 0.5 ? 'down' : '';

function tiles(row, file, total) {
  const rank = row.rank, tied = Array.isArray(rank) && rank[0] !== rank[1];
  return `<section class="tiles" aria-label="Headline stats">
    ${statTile({ label: 'Rank', value: rankText(rank), sub: `of ${total}${tied ? ', tied' : ''}`, gold: true })}
    ${statTile({ label: 'Win rate', value: pct(row.score), sub: `${ci(row.score_95ci)} · ${record(row.wins, row.losses)}` })}
    ${statTile({ label: '$ / game', value: money(row.cost_per_game_usd), sub: `${money(row.cost_usd)} total` })}
    ${file?.latency?.p50 != null ? statTile({ label: 'Latency', value: seconds(file.latency.p50), sub: `p50 · p90 ${seconds(file.latency.p90)}` }) : ''}
    ${statTile({ label: 'Invalid', value: String(row.invalid_outputs ?? '—'), sub: file ? `${file.forfeits_lost} forfeited` : 'outputs' })}
  </section>`;
}

function tally(file, ctx, results, self) {
  const rows = file.opponents.map(o => {
    const opp = results.models.find(m => m.name === o.opponent) || o.opponent, oslug = slug(o.opponent);
    return `<tr>
      <th scope="row"><a class="player" href="${modelHref(opp)}">${providerLogo(opp, { size: 24 })}${esc(o.opponent)}</a></th>
      <td class="rate ${rateClass(o.win_rate)}">${pct(o.win_rate)} <span class="mute ci">${ci(o.win_rate_95ci)}</span></td>
      <td>${record(o.wins, o.losses)}</td>
      <td><a href="${esc(games(ctx.competition, { a: self, b: oslug }))}">${o.games}<span class="word"> ${o.games === 1 ? 'match' : 'matches'}</span></a></td>
    </tr>`;
  }).join('');
  return `<section class="section">
    ${sectionTitle('Tally', { href: games(ctx.competition, { model: self }), link: 'Matches' })}
    ${panel(`<table><thead><tr><th scope="col">Opponent</th><th scope="col">Win rate</th><th scope="col">Record</th><th scope="col">Matches</th></tr></thead><tbody>${rows}</tbody></table>`, { cls: 'flush scroll' })}
  </section>`;
}

function scoring(file) {
  const s = file.scoring, won = {
    grande: s.grande?.won || 0, chica: s.chica?.won || 0, pares: s.pares?.won || 0,
    juego: (s.juego?.won || 0) + (s.punto?.won || 0),
  };
  const lances = Object.keys(won).filter(k => won[k] > 0), total = lances.reduce((n, k) => n + won[k], 0);
  if (!total) return '';
  const cols = lances.map(k => `minmax(56px, ${won[k]}fr)`).join(' ');
  const tip = k => `${ICONS[k].name}: ${won[k]} points (${pct(won[k] / total)})`;
  const bar = lances.map(k => `<span class="seg" title="${esc(tip(k))}" style="background:${LANCE_COLOR[k]}"></span>`).join('');
  const labels = lances.map(k => `<span class="seg-label">${icon(k, { color: LANCE_COLOR[k] })}<span><span class="name">${esc(ICONS[k].name)}</span><span class="mute">${pct(won[k] / total)}</span></span></span>`).join('');
  return `<section class="section">
    <div class="section-title"><h2>Scoring</h2><span class="mute">${plural(total, 'point')} won</span></div>
    ${panel(`<div class="scoring" style="grid-template-columns:${cols}" role="img" aria-label="${esc(`Points won by lance: ${lances.map(tip).join('; ')}`)}"><div class="bar" aria-hidden="true">${bar}</div><div class="labels" aria-hidden="true">${labels}</div></div>`, { cls: 'scoring-panel' })}
  </section>`;
}

const freq = (key, share, title, cls = '') => `<div class="freq ${cls}" title="${esc(title)}">
  <span class="what">${icon(key, { decorative: true })}${esc(ICONS[key].name)}</span>
  <span class="track" aria-hidden="true"><span style="width:${Math.min(100, share * 100)}%"></span></span>
  <span class="num">${pct(share)}</span>
</div>`;

function sizes(bets) {
  const counts = Object.entries(bets.counts || {}).map(([a, n]) => [Number(a), n]);
  const buckets = SIZE_BUCKETS.map(([label, lo, hi]) => [label, counts.filter(([a]) => a >= lo && a <= hi).reduce((s, [, n]) => s + n, 0)]);
  const max = Math.max(...buckets.map(b => b[1]));
  const desc = buckets.map(([l, n]) => `${l}: ${n}`).join(', ');
  return `<figure class="sizes" role="img" aria-label="${esc(`Envido sizes: ${desc}`)}">
    <figcaption class="label small">${icon('envido', { size: 18, decorative: true })}Envido size</figcaption>
    <div class="cols" style="grid-template-columns:repeat(${buckets.length}, minmax(0, 1fr))" aria-hidden="true">
      ${buckets.map(([l, n]) => `<span class="col" title="${esc(`${l}: ${n}`)}"><span style="height:${max ? (n / max) * 100 : 0}%"></span></span>`).join('')}
      ${buckets.map(([l]) => `<span class="tick">${esc(l)}</span>`).join('')}
    </div>
  </figure>`;
}

function playbook(file) {
  const c = file.playbook.counts, votes = (c.mus || 0) + (c.no_mus || 0), betting = file.playbook.betting_decisions, bets = file.bet_sizes;
  const of = (n, d, what) => `${n} of ${d} ${what}`;
  const mus = votes ? MUS_KINDS.map(([k, ic]) => freq(ic, c[k] / votes, of(c[k], votes, 'mus calls'), 'mus')).join('') : '';
  const rows = betting ? [...BET_KINDS].sort((a, b) => (c[b[0]] || 0) - (c[a[0]] || 0))
    .map(([k, ic]) => freq(ic, (c[k] || 0) / betting, of(c[k] || 0, betting, 'betting decisions'))).join('')
    + freq('ordago', (c.ordago || 0) / betting, of(c.ordago || 0, betting, 'betting decisions'), 'ordago') : '';
  const stats = bets?.n ? `<span class="stats"><span>Median <b>${num(bets.median)}</b></span><span>Mean <b>${num(bets.mean)}</b></span></span>` : '';
  return `<section class="section">
    ${sectionTitle('Playbook')}
    ${panel(`${mus}${betting ? `<div class="bet-head"><span class="label">Betting decisions (${betting})</span>${stats}</div>${rows}` : ''}${bets?.n ? sizes(bets) : ''}`, { cls: 'playbook-panel' })}
  </section>`;
}

const HIGHLIGHTS = [
  ['comeback', 'Comeback', h => `Came back from ${h.deficit} down`],
  ['best_hand', 'Best hand', h => `Won ${h.points} in one hand`],
  ['worst_loss', 'Worst loss', h => `Lost by ${h.margin}`],
];

function highlights(file, ctx, results) {
  const cards = HIGHLIGHTS.filter(([k]) => file.highlights?.[k]).map(([k, badge, title]) => {
    const h = file.highlights[k], opp = results.models.find(m => m.name === h.opponent) || h.opponent;
    return `<a class="hl-card" href="${esc(gameHref(ctx.competition, h.game, h.frame))}" aria-label="${esc(`${badge}: ${title(h)} vs ${h.opponent}, final ${score(h.final)}. Watch`)}">
      <span class="hl-top"><span class="tag-chip dark hl-badge">${esc(badge)}</span><span class="hl-score" title="Final score">${score(h.final)}</span></span>
      <span class="hl-title">${esc(title(h))}</span>
      <span class="hl-foot"><span class="hl-who">vs ${providerLogo(opp, { size: 22 })}${esc(h.opponent)}</span><span class="hl-watch">Watch →</span></span>
    </a>`;
  });
  return cards.length ? `<section class="section">${sectionTitle('Highlights')}<div class="hl-grid">${cards.join('')}</div></section>` : '';
}

export async function render(ctx) {
  const self = ctx.params.model, entries = (await ctx.data.loadModelEntries(self)).filter(e => e.row);
  if (!entries.length) { ctx.setTitle('Model not found'); ctx.app.innerHTML = errorPanel('No such model.', self); return; }
  const entry = entries.find(e => e.competition === ctx.query.get('c')) || entries[0];
  const { competition, row, results } = entry;
  ctx.competition = competition;
  const file = await ctx.data.loadModelFile(competition, self);
  ctx.setTitle(row.name);
  // The shell scoped the nav to the latest competition; point it at the one shown.
  const enc = encodeURIComponent(competition);
  document.querySelector('[data-nav="standings"]')?.setAttribute('href', `/c/${enc}/`);
  document.querySelector('[data-nav="matches"]')?.setAttribute('href', `/c/${enc}/games/`);
  document.querySelector('[data-footer="results"]')?.setAttribute('href', ctx.data.resultsHref(competition));

  const switcher = entries.length > 1
    ? segmented(entries.map(e => ({ label: e.competition, href: `?c=${encodeURIComponent(e.competition)}`, current: e === entry })), { label: 'Competition' }) : '';
  ctx.app.innerHTML = `<div class="page model">
    ${pageHead({ crumbs: [['Roster', '/models/'], [row.name]], title: `${providerLogo(row, { size: 56 })}<span>${esc(row.name)}</span>`, size: 'xl', aside: switcher })}
    ${tiles(row, file, results.models.length)}
    ${file ? `<div class="split">
      <div class="col">${tally(file, ctx, results, self)}${scoring(file)}</div>
      <div class="col">${playbook(file)}</div>
    </div>
    ${highlights(file, ctx, results)}` : ''}
  </div>`;
}
