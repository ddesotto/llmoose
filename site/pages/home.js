// Home: hero with the moose table, a standings preview and the highlight matches.
import { esc, pct, ci, money, rankText, modelHref, competitionHref, gamesHref, gameHref, score } from '../lib/format.js';
import { moose } from '../lib/moose.js';
import { providerLogo } from '../lib/provider.js';
import { rankBadge, ciBar } from '../lib/ui.js';
import { tagChip } from '../lib/chips.js';

// Export tag keys -> icon keys.
const TAG_ICON = { close: 'close', ordago: 'ordago_end', upset: 'upset', blowout: 'blowout', longest: 'longest' };
const TILT = [-1.5, 1, -0.5];

const card = (cls = '') => `<span class="card-back${cls}"></span>`;
const fan = dir => `<span class="fan ${dir}">${card().repeat(4)}</span>`;
const seat = (letter, name, team) =>
  `<span class="seat-body">${moose({ variant: 'mark', scale: 3 })}<span class="jersey ${team}" title="${name} · ${team === 'ns' ? 'N/S' : 'E/W'}">${letter}</span></span>`;

function scene() {
  return `<div class="hero-art" role="img" aria-label="Four moose playing Mus: North and South (blue) against East and West (red)">
    <div class="scene" aria-hidden="true">
      <span class="table"></span>
      <span class="pot"><span class="deck">${card(' d1')}${card(' d2')}${card(' d3')}</span>
        <span class="chips"><span class="chip-px gold"></span><span class="chip-px act"></span></span>
        <span class="chips low"><span class="chip-px gold"></span></span></span>
      <span class="seat north">${seat('N', 'North', 'ns')}${fan('down')}</span>
      <span class="seat south">${fan('up')}${seat('S', 'South', 'ns')}</span>
      <span class="seat west">${seat('W', 'West', 'ew')}${fan('right')}</span>
      <span class="seat east">${fan('left')}${seat('E', 'East', 'ew')}</span>
    </div>
  </div>`;
}

function standings(results, comp) {
  const rows = results.models.map(m => {
    const label = `${m.name}, rank ${rankText(m.rank)}, win rate ${pct(m.score)} (95% interval ${ci(m.score_95ci)}), ${money(m.cost_per_game_usd)} per game`;
    return `<li><a class="row" href="${modelHref(m)}" aria-label="${esc(label)}">
      <span class="rank">${rankBadge(m.rank)}</span>
      <span class="player">${providerLogo(m)}<span class="name">${esc(m.name)}</span></span>
      <span class="rate">${ciBar(m.score, m.score_95ci, { text: false })}</span>
      <span class="cost">${money(m.cost_per_game_usd)}</span></a></li>`;
  }).join('');
  return `<section class="section" aria-labelledby="home-standings">
    <div class="section-title"><h2 id="home-standings">Standings</h2><a href="${competitionHref(comp)}">Full table →</a></div>
    <div class="panel flush standings-preview">
      <div class="row head" aria-hidden="true"><span>Rank</span><span>Player</span><span class="rate">Win rate</span><span class="cost">$ / game</span></div>
      <ol>${rows}</ol>
    </div>
  </section>`;
}

function highlights(picks, comp) {
  if (!picks.length) return '';
  const cards = picks.map(({ tag, game: g }, i) => `<a class="hl-card" href="${gameHref(comp, g.id)}" style="--tilt:${TILT[i % TILT.length]}deg">
      <span class="hl-tag">${tagChip(TAG_ICON[tag], { dark: true })}</span>
      <span class="hl-score">${esc(score(g.scores))}</span>
      <span class="hl-teams"><span class="ns">${esc(g.names[0])}</span> vs <span class="ew">${esc(g.names[1])}</span></span>
    </a>`).join('');
  return `<section class="section" aria-labelledby="home-highlights">
    <div class="section-title"><h2 id="home-highlights">Highlights</h2><a href="${gamesHref(comp)}">All matches →</a></div>
    <div class="hl-grid">${cards}</div>
  </section>`;
}

export async function render(ctx) {
  ctx.setTitle('');
  const comp = ctx.manifest.latest, results = await ctx.data.loadResults(comp);
  const byId = new Map(results.games.map(g => [g.id, g]));
  const picks = (results.highlights || [])
    .map(h => ({ tag: h.tag, game: byId.get(h.game) }))
    .filter(h => h.game && TAG_ICON[h.tag]);
  const watch = picks.length ? gameHref(comp, picks[0].game.id) : gamesHref(comp);
  ctx.app.innerHTML = `<div class="page home">
    <section class="hero">
      <div class="hero-copy">
        <h1 class="h1-hero">Can LLMs “Mus”?</h1>
        <p class="dim">4 Players, 2 Teams, No Communication: testing LLMs on one of Spain's most classic card games.</p>
        <p class="cta"><a class="btn act" href="${competitionHref(comp)}">See the standings</a><a class="btn secondary" href="${watch}">Watch a match</a></p>
      </div>
      ${scene()}
    </section>
    ${standings(results, comp)}
    ${highlights(picks, comp)}
  </div>`;
}
